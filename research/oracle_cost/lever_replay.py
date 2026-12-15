"""Full replay of a lever build (Dec 7 levers: base-2 exp, unlookup, loader fold, narrowed exp) on
random inputs.

Same executor and checks as step6_replay (execute_compact_parallel with the MBU-aware gate loop;
outputs equal to
the graph evaluation; every input and workspace bit restored; clean private workspace after every
batch), plus:
  * exponential words: every word p feeding a shift node equals the direct table formula on the
    base-2 log y that
    the chunk bits read: t = T_first[chunk_0(y)], then t = t + ((t * T_i[chunk_i(y)]) >> 40) for the
    other chunks
    in order of decreasing shift (tables from target.json; a chunk with no table node reads the
    chunk itself);
  * with an unlookup directory (lever 2): in the inverse pass every lookup call is run as its
    unlookup leaf. Before
    it runs, the replay checks that the output register holds exactly T[address mod 2^q] (the
    precondition of the
    leaf's exhaustive lane proof); MX (kind 8) then resets each output bit, CZC (kind 9) is a phase
    and does
    nothing on a basis state, and every MBU must find t = a AND b. The phase cancellation itself is
    proved per
    leaf over all addresses by unlookup.lane_proof, not here.
Run: python -m research.oracle_cost.lever_replay <step6_dir> <n_inputs> <out.json> [first_seed]
[unlookup_dir]
"""

import json
import random
import sys
import time
from pathlib import Path

import numpy as np
from numba import njit

from research.controlled_source_completion import compact_parallel_v7 as V7  # noqa: N812
from research.oracle_cost.csum_ext import evaluate  # csum-aware; ir.py stays pinned
from research.oracle_cost import step4_narrow as S4  # noqa: N812
from research.oracle_cost.step4_narrow import narrow_validators
from research.oracle_cost.step5_assign import validate_either
from research.oracle_cost.step6_mbu import MBU
from research.oracle_cost.step6_replay import _run

MASK = (1 << 72) - 1
FB = 40
MX, CZC = (
    8,
    9,
)  # unlookup gate kinds: X-basis measure and reset; classically conditioned CZ (unlookup.py)


@njit(cache=True)
def _run_unlookup(gates, state, mapping):
    for j in range(gates.shape[0]):
        kind = gates[j, 0]
        a = mapping[gates[j, 1]]
        if kind == 1:
            state[a] ^= 1
        elif kind == 2:
            state[mapping[gates[j, 2]]] ^= state[a]
        elif kind == 3:
            state[mapping[gates[j, 3]]] ^= state[a] & state[mapping[gates[j, 2]]]
        elif kind == MBU:
            t = mapping[gates[j, 3]]
            if state[t] != (state[a] & state[mapping[gates[j, 2]]]):
                return j
            state[t] = 0
        elif kind == MX:
            state[a] = 0
        elif kind == CZC:
            pass
        else:
            return -2 - j
    return -1


def exp_pairs(target):
    """(p, y, chunks) per exponential: chunks = [(shift, width, table or None)] by decreasing
    shift."""
    nodes = target["nodes"]
    producer = {v: i for i, nd in enumerate(nodes) for v in nd["out"]}
    consumers = {}
    for i, nd in enumerate(nodes):
        for a in nd["args"]:
            consumers.setdefault(a, []).append(i)
    out = []
    for nd in nodes:
        if nd["op"] != "shift":
            continue
        p = nd["args"][0]
        stack, seen, chunks, y = [producer[p]], set(), {}, set()
        while stack:
            j = stack.pop()
            if j in seen:
                continue
            seen.add(j)
            q = nodes[j]
            if (
                q["op"] == "bits"
                and not q["params"].get("signed", False)
                and q["params"]["shift"] < FB
            ):
                tab = None
                for c in consumers.get(q["out"][0], []):
                    if nodes[c]["op"] == "lookup":
                        tab = nodes[c]["params"]["table"]
                chunks[(q["params"]["shift"], q["params"]["width"])] = tab
                y.add(q["args"][0])
                continue
            stack.extend(producer[x] for x in q["args"])
        assert len(y) == 1 and chunks, (nd, chunks, y)
        out.append((p, y.pop(), sorted(((s, w, t) for (s, w), t in chunks.items()), reverse=True)))
    return out


def direct(yv, chunks, tables):
    f = yv & ((1 << FB) - 1)
    t = None
    for s, w, tab in chunks:
        c = (f >> s) & ((1 << w) - 1)
        v = tables[tab][c][0] if tab else c
        t = v if t is None else t + ((t * v) >> FB)
    return t


def make_runner(source, schedule, unlookup_dir, target):
    """mapped_gates for the executor: forward pass as step6_replay; inverse lookups as unlookup
    leaves."""
    calls = source["forward_calls"]
    n_calls = len(calls)
    rev = [i for g in reversed(schedule["groups"]) for i in g["call_indices"]]
    ul = {}
    if unlookup_dir is not None:
        for f in Path(unlookup_dir).glob("*.json"):
            e = json.loads(f.read_text())
            ul[e["key"]] = (e, np.load(Path(unlookup_dir) / f"{e['key']}.npy"))
    tables = target["tables"]
    stats = dict(forward=0, inverse=0, unlookup=0)

    def run(gates, state, mapping, inverse):
        if inverse:
            raise AssertionError("a leaf with measured uncompute is never run backwards")
        k = stats["forward"] + stats["inverse"]
        if k < n_calls:
            stats["forward"] += 1
            call = None
        else:
            call = calls[rev[k - n_calls]]
            stats["inverse"] += 1
        if call is not None and call["leaf"] in ul:
            e, g = ul[call["leaf"]]
            q = e["params"]["bits"]
            addr = sum(int(state[mapping[w]]) << t for t, w in enumerate(e["args"][0][:q]))
            row = tables[e["params"]["table"]][addr]
            for c, reg in enumerate(e["outs"]):
                got = sum(int(state[mapping[w]]) << j for j, w in enumerate(reg))
                if got != int(row[c]):
                    raise AssertionError(f"unlookup precondition: output column {c} != T[{addr}]")
            bad = _run_unlookup(g, state, mapping)
            stats["unlookup"] += 1
        else:
            bad = _run(gates, state, mapping)
        if bad != -1:
            raise AssertionError(
                f"gate {bad if bad >= 0 else -2 - bad}: MBU found t != a AND b, or an unknown kind"
            )

    return run, stats


def main(step_dir, n, out, first=0, unlookup_dir=None):
    sys.set_int_max_str_digits(0)
    step_dir = Path(step_dir).resolve()
    target = json.loads((step_dir / "target.json").read_text())
    source = json.loads((step_dir / "source.json").read_text())
    schedule = json.loads((step_dir / "schedule_capped.json").read_text())
    mapping = json.loads((step_dir / "replacements.json").read_text())
    S4.validate_narrow = validate_either
    pairs = exp_pairs(target)
    assert len(pairs) == 416, len(pairs)
    nodes = target["nodes"]
    rows_out = []
    for seed in range(int(first), int(first) + int(n)):
        rnd = random.Random(2000 + seed)
        inputs = {
            nd["params"]["name"]: rnd.getrandbits(nd["params"]["bits"])
            for nd in nodes
            if nd["op"] == "input"
        }
        _, vals = evaluate(target, inputs, trace=True)
        direct_ok = all(
            vals[p] == direct(vals[y], ch, target["tables"]) & MASK for p, y, ch in pairs
        )
        ref = {name: vals[v] & MASK for name, v in target["outputs"].items()}
        run, stats = make_runner(source, schedule, unlookup_dir, target)
        V7.mapped_gates = run
        t0 = time.time()
        with narrow_validators(mapping, step_dir / "leaves") as V:
            V.mapped_gates = run
            got = V.execute_compact_parallel(target, source, schedule, inputs)
        row = dict(
            seed=seed,
            exp_words_match_direct=bool(direct_ok),
            circuit_equals_graph=got["values"] == ref,
            restored=got["all_input_and_workspace_bits_restored"],
            calls=stats,
            seconds=round(time.time() - t0, 1),
        )
        rows_out.append(row)
        print(json.dumps(row), flush=True)
        if not (row["exp_words_match_direct"] and row["circuit_equals_graph"] and row["restored"]):
            break
    ok = len(rows_out) == int(n) and all(
        x["exp_words_match_direct"] and x["circuit_equals_graph"] and x["restored"]
        for x in rows_out
    )
    Path(out).write_text(
        json.dumps(
            dict(step_dir=str(step_dir), unlookup=str(unlookup_dir), rows=rows_out, all_ok=ok),
            indent=1,
        )
        + "\n"
    )


if __name__ == "__main__":
    main(*sys.argv[1:])
