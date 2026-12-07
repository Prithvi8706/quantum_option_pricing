"""Stage ledger at step 7 (analysis only). Splits the step-7 iterate's Toffoli (CCX) count, supply
depth and
batched Toffoli depth over the six floor-model stages, using the step 6 assembly (which step 7
reuses unchanged).
Stage boundaries are found structurally in the spliced step-5 target:
  normals     = closure of the 468 loader outputs (args of the correlation cmuls)
  correlation = increments back to the normals (add(add(cmul,cmul), drift const)), 416 of them
  prefix      = clip inputs back to the increments
  clip        = the two lt/select pairs per (asset, date)
  exp         = from the clip outputs to the 416 shift outputs
  tail        = from the shift outputs to the payoff
Totals are asserted equal to step6_assemble.json before anything is written.
Run: python3 research/oracle_cost/ledger_step7.py <s6_asm_dir> <s6_mbu_dir> <step7_window.json>
<out.json> <repo_root>
"""

import json
import sys
from collections import defaultdict
from pathlib import Path
import numpy as np

sys.path.insert(0, sys.argv[5] if len(sys.argv) > 5 else ".")
from research.oracle_cost import step6_mbu as M  # noqa: E402, N812

STAGES = ("normals", "correlation", "prefix", "clip", "exp", "tail")


def main(asm, mbu, s7path, outp):
    asm, mbu = Path(asm), Path(mbu)
    A = json.loads((asm / "step6_assemble.json").read_text())
    target = json.loads((asm / "target.json").read_text())
    source = json.loads((asm / "source.json").read_text())
    sched = json.loads((asm / "schedule_capped.json").read_text())
    leaves = mbu / "leaves"
    meta = {k: json.loads((leaves / f"{k}.json").read_text()) for k in source["library_keys"]}
    d6 = {
        k: int(M.depth(np.load(leaves / e["gate_file"]).tolist(), e["resources"]["qubits"]))
        for k, e in meta.items()
    }
    ccx = {k: int(e["resources"]["ccx"]) for k, e in meta.items()}

    nodes = target["nodes"]
    prod = {v: i for i, n in enumerate(nodes) for v in n["out"]}
    inputs = {i for i, n in enumerate(nodes) if n["op"] == "input"}
    op = lambda v: nodes[prod[v]]  # noqa: E731

    # increments: add(add(cmul, cmul), const)
    inc, normals = [], set()
    for n in nodes:
        if n["op"] != "add" or len(n["args"]) != 2:
            continue
        a, b = sorted((op(v) for v in n["args"]), key=lambda x: x["op"])
        if a["op"] != "add" or b["op"] != "const":
            continue
        cm = [op(v) for v in a["args"]]
        if len(cm) == 2 and all(c["op"] == "cmul" for c in cm):
            inc.append(n["out"][0])
            normals.update(c["args"][0] for c in cm)
    exp_in = [
        n["args"][0] for n in nodes if n["op"] == "cmul" and n["params"].get("c") == 1586259972792
    ]
    exp_out = [n["out"][0] for n in nodes if n["op"] == "shift"]
    clip_in = []
    for v in exp_in:
        s2 = op(v)
        assert s2["op"] == "select"
        s1 = op(s2["args"][1])
        assert s1["op"] == "select"
        clip_in.append(s1["args"][2])
    counts = dict(
        increments=len(inc),
        normals=len(normals),
        exp_in=len(exp_in),
        exp_out=len(exp_out),
        clip_in=len(clip_in),
    )
    assert counts == dict(increments=416, normals=468, exp_in=416, exp_out=416, clip_in=416), counts

    def closure(roots, stop=()):
        stop, seen, stack = set(stop), set(), list(roots)
        while stack:
            v = stack.pop()
            if v in stop:
                continue
            i = prod[v]
            if i in seen or i in inputs:
                continue
            seen.add(i)
            stack.extend(nodes[i]["args"])
        return seen

    sets = dict(
        normals=closure(normals),
        correlation=closure(inc, normals),
        prefix=closure(clip_in, inc),
        clip=closure(exp_in, clip_in),
        exp=closure(exp_out, exp_in),
        tail=closure(target["outputs"].values(), exp_out),
    )
    label, shared = {}, []
    for i in range(len(nodes)):
        if i in inputs:
            continue
        mem = [s for s in STAGES if i in sets[s]]
        assert mem, ("unattributed", i, nodes[i]["op"])
        label[i] = mem[0] if len(mem) == 1 else "shared"
        if len(mem) > 1:
            shared.append(dict(node=i, op=nodes[i]["op"], stages=mem))

    calls = source["forward_calls"]
    call_stage = []
    for c in calls:
        st = {label[prod[v]] for v in c["out"]}
        assert len(st) == 1, st
        call_stage.append(st.pop())

    by = {s: defaultdict(int) for s in STAGES + ("shared",)}
    for c, s in zip(calls, call_stage):
        by[s]["calls"] += 1
        by[s]["ccx"] += 2 * ccx[c["leaf"]]
        by[s]["ops_" + nodes[prod[c["out"][0]]]["op"]] += 2 * ccx[c["leaf"]]
    fin_depth = 0
    for g in sched["groups"]:
        idx = max(g["call_indices"], key=lambda i: d6[calls[i]["leaf"]])
        d = 2 * d6[calls[idx]["leaf"]]
        by[call_stage[idx]]["batch_owner_toffoli_depth"] += d
        fin_depth += d
    fin_ccx = sum(by[s]["ccx"] for s in by)
    assert (fin_ccx, fin_depth) == (A["financial"]["ccx"], A["financial"]["toffoli_depth"]), (
        fin_ccx,
        fin_depth,
    )

    # dependency-only forward critical path, charged by stage
    best, back = {}, {}
    for ci, c in enumerate(calls):
        pre = [best.get(prod[v], (0, None)) for v in c["args"] if prod[v] not in inputs]
        b0 = max(pre, key=lambda x: x[0]) if pre else (0, None)
        best[prod[c["out"][0]]] = (b0[0] + d6[c["leaf"]], ci)
        back[ci] = b0[1]
    end = max(best.values(), key=lambda x: x[0])
    cp_total, ci = end[0], end[1]
    while ci is not None:
        by[call_stage[ci]]["critical_path_forward"] += d6[calls[ci]["leaf"]]
        ci = back[ci]
    assert cp_total == A["critical_path_forward"], (cp_total, A["critical_path_forward"])

    S7 = json.loads(Path(s7path).read_text())
    it = A["iterate"]
    sel = (
        2 * A["selector"]["stats"]["ccx_mbu"]
    )  # selector Toffolis kept after MBU, computed then uncomputed
    ref = A["reflection"]["stats"]["ccx"] - A["reflection"]["stats"]["ccx_mbu"]
    assert fin_ccx + sel + ref == it["ccx"], (fin_ccx, sel, ref, it["ccx"])
    supply = 4 * it["ccx"] / 1e5
    assert abs(supply - S7["D_eff"]) < 1e-9 and S7["D_eff"] == max(it["toffoli_depth"], supply)
    rows = {}
    for s in STAGES + ("shared",):
        r = dict(by[s])
        r["share_of_iterate_ccx"] = r.get("ccx", 0) / it["ccx"]
        r["supply_layers"] = 4 * r.get("ccx", 0) / 1e5
        rows[s] = r
    rows["selector_x2"] = dict(
        ccx=sel,
        supply_layers=4 * sel / 1e5,
        toffoli_depth=2 * A["selector"]["depth_mbu"],
        share_of_iterate_ccx=sel / it["ccx"],
    )
    rows["reflection"] = dict(
        ccx=ref,
        supply_layers=4 * ref / 1e5,
        toffoli_depth=A["reflection"]["depth_mbu"] + 1,
        share_of_iterate_ccx=ref / it["ccx"],
    )
    TC, N = 8.886479314695709, S7["N"]
    total_layers = N * S7["D_eff"] + S7["overhead"]["new"]
    res = dict(
        schema="oracle-cost-ledger-step7-v1",
        counts=counts,
        shared=shared,
        stages=rows,
        iterate=dict(
            ccx=it["ccx"],
            toffoli_depth=it["toffoli_depth"],
            supply_depth=supply,
            D_eff=S7["D_eff"],
            binding="supply" if supply > it["toffoli_depth"] else "toffoli_depth",
            gap_supply_over_depth=supply / it["toffoli_depth"],
        ),
        critical_path_forward=cp_total,
        financial=dict(ccx=fin_ccx, toffoli_depth=fin_depth),
        window_overhead_layers=S7["overhead"]["new"],
        overhead_share_of_layers=S7["overhead"]["new"] / total_layers,
        M=S7["M"],
        M_check=10 * total_layers * 1e-7 / TC,
    )
    Path(outp).write_text(json.dumps(res, indent=1, sort_keys=True, default=int) + "\n")
    print(
        json.dumps(
            {
                k: res[k]
                for k in (
                    "iterate",
                    "critical_path_forward",
                    "M",
                    "M_check",
                    "overhead_share_of_layers",
                )
            },
            indent=1,
        )
    )
    for s, r in rows.items():
        print(
            f"{s:12s} ccx {r.get('ccx', 0):>11,d} {100 * r['share_of_iterate_ccx']:6.2f}%  supply "
            f"{r['supply_layers']:7.2f}  "
            f"batchdepth {r.get('batch_owner_toffoli_depth', r.get('toffoli_depth', 0)):>5}  "
            f"cp_fwd {r.get('critical_path_forward', 0):>4}  calls {r.get('calls', 0)}"
        )


if __name__ == "__main__":
    main(*sys.argv[1:5])
