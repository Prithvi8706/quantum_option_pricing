"""Batch copies overlapped with the neighbouring batch (branch oracle-cost, Dec 7, cut 3 of "the
last known cuts").

copy_redesign.price charges every batch its argument fan-out in series: before its leaves, k - 1
copies of each
variable that k > 1 calls of the batch read (multi 1 layer, tree ceil(log2 k)), and the same again
to erase them
after. This script reprices the same schedules (same batches, same leaves, same selector and
reflection) with one
change: a batch's fan-out may run during the previous batch of the same pass, and its erase during
the next one,
when that is wire-safe:
  * the copied variables are neither produced nor read by the neighbouring batch (so their wires are
    idle there:
    the copy CX only reads the variable and writes fresh wires; a neighbour that reads the variable
    may flip its
    bits in place, e.g. the prefix comparator's sign bits, so a read is a conflict);
  * the copy layers hidden in one batch fit inside that batch's leaf depth under the model (all
    hidden copy layers
    of one window are summed: they run one after another, so no two of them need the same wire in
    one layer);
  * qubits: the copy registers then live during the neighbour too. Charged as every reader register
    of every copied
    variable, sum_v k_v widths[v] (an upper bound: k_v - 1 of them are copies), on top of that
    window's batch
    scratch; the peak must stay under the step's qubit cap.
Inverse pass: batches run in reverse order with their inverse depths; the same rule with neighbours
swapped.
Constants: a variable produced by a const node needs no fan-out at all. Each reader's argument
register can be set
to the literal with X gates (and cleared with X gates after), and X takes no time in any model (as
in v4 and
copy_charged). So with consts=1 a batch's k counts only non-constant variables. On this circuit the
clip bounds are
read by 416 comparators and 416 selects each, so their k was 416 (tree: 9 layers each way per
batch).
Reported: serial (copy_redesign's price, as a check), consts only, overlap only, both.
Nothing else moves, so the free and v4 prices are unchanged by construction (no fan-out is charged
there).
This is a pricing change only, not a rebuilt gate list: the replay does not see it. It needs review
like the rest.
Run: python -m research.oracle_cost.batch_overlap <copy_redesign_dir> <out.json>
"""

import json
import sys
from collections import Counter
from pathlib import Path

from research.oracle_cost.copy_charged import MODES, fanout_layers
from research.oracle_cost.unlookup import m_step7


def group_sets(source, schedule, consts=frozenset()):
    calls = source["forward_calls"]
    out = []
    for g in schedule["groups"]:
        cnt = Counter(v for i in g["call_indices"] for v in calls[i]["args"])
        assert max(cnt.values(), default=0) == g["copy_rounds"]
        copied = {v: k for v, k in cnt.items() if k > 1 and v not in consts}
        out.append(
            dict(
                copied=copied,
                touched={v for i in g["call_indices"] for v in calls[i]["args"] + calls[i]["out"]},
                leaves=[calls[i]["leaf"] for i in g["call_indices"]],
                k=max(copied.values(), default=1),
                scratch=g["private_scratch_qubits"],
            )
        )
    return out


def one_pass(gs, depth, mode, widths, base_qubits, cap, overlap=True):
    """gs in execution order; depth[k] the leaf depth in this pass. Returns (layers, hidden, peak
    qubits)."""
    n = len(gs)
    L = [max(depth[k][mode] for k in g["leaves"]) for g in gs]
    x = [fanout_layers(g["k"], mode) // 2 for g in gs]
    used = [0] * n
    extra_q = [0] * n
    hidden = 0
    total = sum(L)
    for i, g in enumerate(gs):
        cq = sum(k * widths[v] for v, k in g["copied"].items())
        for nb, what in ((i - 1, "out"), (i + 1, "erase")):
            if not x[i]:
                continue
            ok = (
                overlap
                and 0 <= nb < n
                and not (set(g["copied"]) & gs[nb]["touched"])
                and used[nb] + x[i] <= L[nb]
                and base_qubits + gs[nb]["scratch"] + extra_q[nb] + cq <= cap
            )
            if ok:
                used[nb] += x[i]
                extra_q[nb] += cq
                hidden += x[i]
            else:
                total += x[i]
    peak = max(base_qubits + g["scratch"] + e for g, e in zip(gs, extra_q))
    return total, hidden, peak


def main(cr_dir, out):
    cr_dir = Path(cr_dir).resolve()
    res = json.loads((cr_dir / "copy_redesign.json").read_text())
    leaves = res["leaves"]
    fwd = {k: v["depth"] for k, v in leaves.items()}
    inv = {k: v.get("unlookup_depth", v["depth"]) for k, v in leaves.items()}
    report = {}
    for name in sorted(set(res["best_schedule_per_model"].values())):
        d = cr_dir / f"step_{name}"
        source = json.loads((d / "source.json").read_text())
        sch = json.loads((d / "schedule_capped.json").read_text())
        target = json.loads((d / "target.json").read_text())
        consts = frozenset(nd["out"][0] for nd in target["nodes"] if nd["op"] == "const")
        widths = sch["widths"]
        logical = sch["resources"]["logical_qubits"]
        cap = res["cap"]
        old = res["schedules"][name]["by_model"]
        rep = {}
        for variant, cs, ov in (
            ("serial", frozenset(), False),
            ("consts", consts, False),
            ("overlap", frozenset(), True),
            ("both", consts, True),
        ):
            gs = group_sets(source, sch, cs)
            base = logical - max(g["scratch"] for g in gs)
            rep[variant] = {}
            for m in MODES:
                f_l, f_h, f_pk = one_pass(gs, fwd, m, widths, base, cap, ov)
                i_l, i_h, i_pk = one_pass(gs[::-1], inv, m, widths, base, cap, ov)
                fin = f_l + i_l
                o = old[m]
                if variant == "serial":
                    assert fin == o["financial"], (name, m, fin, o["financial"])
                it = fin + 2 * o["selector"] + 1 + o["reflection"]
                d_eff = max(it, o["supply_depth"])
                rep[variant][m] = dict(
                    financial=fin,
                    hidden_copy_layers=f_h + i_h,
                    iterate=it,
                    d_eff=d_eff,
                    m_step7=m_step7(d_eff),
                    peak_qubits=max(f_pk, i_pk),
                )
        rep["serial_copy_layers"] = {m: old[m]["batch_fanout_layers"] for m in MODES}
        rep["logical_qubits_serial"], rep["cap"] = logical, cap
        report[name] = rep
        print(
            json.dumps(
                {
                    name: {
                        v: {
                            m: (round(rep[v][m]["m_step7"], 3), rep[v][m]["iterate"])
                            for m in ("multi", "tree")
                        }
                        for v in ("serial", "consts", "overlap", "both")
                    }
                }
            ),
            flush=True,
        )
    Path(out).write_text(
        json.dumps(
            dict(
                schema="oracle-cost-batch-overlap-v1", copy_redesign=str(cr_dir), schedules=report
            ),
            indent=1,
            sort_keys=True,
        )
        + "\n"
    )


if __name__ == "__main__":
    main(*sys.argv[1:])
