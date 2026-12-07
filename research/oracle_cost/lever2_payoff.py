"""Lever 2 (analysis only): the step-7 iterate with payoff-only calls made free, barrier kept.
Fixed schedule: dropped calls leave their batch; a batch's depth is its slowest remaining call.
The last block is an estimate only (not built): the Asian average summing the barrier's 52 date
sums.
Run: python3 research/oracle_cost/lever2_payoff.py <s6_asm_dir> <s6_mbu_dir> <step7_window.json>
<repo_root> <out.json>"""

import json
import sys
from pathlib import Path
import numpy as np

sys.path.insert(0, sys.argv[4])
from research.oracle_cost import step6_mbu as Mm  # noqa: N812

asm, mbu, s7 = Path(sys.argv[1]), Path(sys.argv[2]), json.loads(Path(sys.argv[3]).read_text())
A = json.loads((asm / "step6_assemble.json").read_text())
t = json.loads((asm / "target.json").read_text())
src = json.loads((asm / "source.json").read_text())
sched = json.loads((asm / "schedule_capped.json").read_text())
nodes = t["nodes"]
prod = {v: i for i, n in enumerate(nodes) for v in n["out"]}
inputs = {i for i, n in enumerate(nodes) if n["op"] == "input"}
meta = {k: json.loads((mbu / "leaves" / f"{k}.json").read_text()) for k in src["library_keys"]}
d6 = {
    k: int(Mm.depth(np.load(mbu / "leaves" / e["gate_file"]).tolist(), e["resources"]["qubits"]))
    for k, e in meta.items()
}
cc = {k: int(e["resources"]["ccx"]) for k, e in meta.items()}
calls = src["forward_calls"]
shift_out = {n["out"][0] for n in nodes if n["op"] == "shift"}


def closure(roots, stop):
    seen, st = set(), list(roots)
    while st:
        v = st.pop()
        if v in stop:
            continue
        i = prod[v]
        if i in seen or i in inputs:
            continue
        seen.add(i)
        st.extend(nodes[i]["args"])
    return seen


out = list(t["outputs"].values())[0]
tail = closure([out], shift_out)
final = prod[out]
assert nodes[final]["op"] == "select"
gate = prod[nodes[final]["args"][0]]
assert nodes[gate]["op"] == "lt"  # survival test feeding the final select
barrier = closure([nodes[final]["args"][0]], shift_out)
payoff_only = tail - barrier
assert final in payoff_only
TC, N, OH = 8.886479314695709, s7["N"], s7["overhead"]["new"]
it = A["iterate"]
fin = A["financial"]


def measure(drop):
    fccx = sum(2 * cc[c["leaf"]] for c in calls if prod[c["out"][0]] not in drop)
    fdep = 0
    for g in sched["groups"]:
        ds = [
            d6[calls[i]["leaf"]] for i in g["call_indices"] if prod[calls[i]["out"][0]] not in drop
        ]
        fdep += 2 * max(ds) if ds else 0
    ccx = it["ccx"] - fin["ccx"] + fccx
    dep = it["toffoli_depth"] - fin["toffoli_depth"] + fdep
    sup = 4 * ccx / 1e5
    D = max(dep, sup)
    return dict(
        ccx=ccx,
        toffoli_depth=dep,
        supply=sup,
        D_eff=D,
        binding="supply" if sup > dep else "depth",
        M=10 * (N * D + OH) * 1e-7 / TC,
    )


from collections import Counter  # noqa: E402

res = dict(
    baseline=measure(set()),
    payoff_free_barrier_kept=measure(payoff_only),
    whole_tail_free=measure(tail),
    payoff_only_ops=dict(
        Counter(nodes[i]["op"] for i in payoff_only if any(prod[c["out"][0]] == i for c in calls))
    ),
    barrier_ops=dict(
        Counter(nodes[i]["op"] for i in barrier if any(prod[c["out"][0]] == i for c in calls))
    ),
)
assert abs(res["baseline"]["M"] - s7["M"]) < 1e-9, res["baseline"]["M"]
print(json.dumps(res, indent=1))
Path(sys.argv[5]).write_text(json.dumps(res, indent=1))
# side check: the Asian average re-adds all 416 exponentials; the barrier already has the 52 date
# sums.
avg_adds = [i for i in payoff_only if nodes[i]["op"] == "add"]
lvl = {}


def level(i):
    if i in lvl:
        return lvl[i]
    a = [prod[v] for v in nodes[i]["args"]]
    lv = 1 + max((level(j) for j in a if j in set(avg_adds)), default=0)
    lvl[i] = lv
    return lv


for i in avg_adds:
    level(i)
print("average add levels", dict(Counter(lvl.values())))
basket_sums = [nodes[i]["args"][0] for i in barrier if nodes[i]["op"] == "cmul"]


# leaves of each date sum vs leaves of level-3 average nodes
def leafset(v):
    s, st = set(), [v]
    while st:
        x = st.pop()
        if x in shift_out:
            s.add(x)
            continue
        st.extend(nodes[prod[x]]["args"])
    return frozenset(s)


B = {leafset(v) for v in basket_sums}
L3 = {leafset(nodes[i]["out"][0]) for i in avg_adds if lvl[i] == 3}
print("date sums", len(B), "avg level-3 nodes", len(L3), "identical exp sets", len(B & L3))
keep_top = {i for i in avg_adds if lvl[i] > 3}
low = set(avg_adds) - keep_top
res["average_reuses_date_sums_estimate"] = measure(low)
print(
    len(low),
    "dropped,",
    len(keep_top),
    "kept",
    json.dumps(res["average_reuses_date_sums_estimate"]),
)
Path(sys.argv[5]).write_text(json.dumps(res, indent=1))
