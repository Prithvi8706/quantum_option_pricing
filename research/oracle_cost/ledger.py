"""Oracle cost ledger (step 1 of the cheaper-oracle plan, branch oracle-cost).

Analysis only. Reads the compiled B8x52 min-depth source that the C11 iterate compile used
(A10_coefficient_run001) and splits its measured T count, Toffoli count and Toffoli (reaction) depth
over the seven stages of the floor model:

    normals (Box-Muller loader), correlation (GBM increments), prefix (log-price prefix sums),
    clip (spot guard), exp (Estrin exponentials), tail (baskets, barrier, average, payoff, select)

Stage boundaries are recorded while rebuilding the financial graph with the accepted builder, then
mapped to the optimized target with the A01 structural fingerprints (baseline.fingerprints). A node
reachable from two stages goes to "shared". Every number comes from an archived artifact:

  * per-leaf T, CCX: the leaf JSON resources in A10 .../leaves/<key>.json
  * per-leaf Toffoli depth: C11 iterate_compile.json "leaf_toffoli_depth" (re-derived here from the
    leaf gate arrays and asserted equal)
  * batches: schedule_capped.json "groups" (the memory-capped batches the C11 depth uses)

Totals are asserted equal to the compiled C11 financial recount before anything is written.
Depth by stage is reported two ways and never summed across stages as if serial:
  batch_owner: each capped batch's Toffoli depth (max over its calls) charged to the stage of the
  call
               that sets that max, times 2 for forward + inverse. Sums to the compiled financial
               depth.
  critical_path: one dependency-only longest path (unlimited batching), charged stage by stage.

Run: python -I research/oracle_cost/ledger.py <out_dir>
"""

import hashlib
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

A10 = ROOT / "results/limitation_program_20261001/A10_coefficient_run001/B8x52/min-depth"
C11 = ROOT / "results/claim_debts_20261022/c11/run001/iterate_compile.json"
A01 = ROOT / "results/limitation_program_20261001/A01_run014/B8x52_min-depth_trial_ledger.json"
STAGES = ("normals", "correlation", "prefix", "clip", "exp", "tail", "shared")


def load(p):
    return json.loads(Path(p).read_text(encoding="utf-8"))


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def leaf_toffoli_depth(gates, qubits):
    # Same convention as c11.iterate_compile.toffoli_depth: CX/SWAP-like kinds 2,5 merge levels,
    # kind 3 (CCX) adds one layer; everything else free.
    lev = [0] * qubits
    for kind, a, b, c in gates[:, :4].tolist():
        if kind == 2 or kind == 5:
            m = max(lev[a], lev[b])
            lev[a] = m
            lev[b] = m
        elif kind == 3:
            m = max(lev[a], lev[b], lev[c]) + 1
            lev[a] = m
            lev[b] = m
            lev[c] = m
    return max(lev) if qubits else 0


def boundaries(target):
    from research.advantage_frontier_20260923 import barrier_oracle_depth as builder
    from research.controlled_source_completion import ir
    from research.controlled_source_completion.optimize import optimize
    from research.limitation_program_20261001.baseline import fingerprints

    rec = dict(normals=[], exp_in=[], exp_out=[], clip=[])
    orig_normals, orig_exp, orig_clip = builder.normals_graph, builder.exp_estrin, ir.Graph.clip

    def normals(g, count, q):
        roots = orig_normals(g, count, q)
        rec["normals"].extend(roots)
        return roots

    def exp(g, x):
        out = orig_exp(g, x)
        rec["exp_in"].append(x)
        rec["exp_out"].append(out)
        return out

    def clip(self, x, lo, hi):
        out = orig_clip(self, x, lo, hi)
        rec["clip"].append((x, out))
        return out

    builder.normals_graph, builder.exp_estrin, ir.Graph.clip = normals, exp, clip
    try:
        original = json.loads(json.dumps(builder.build(8, 52).as_dict()))
    finally:
        builder.normals_graph, builder.exp_estrin, ir.Graph.clip = orig_normals, orig_exp, orig_clip
    rebuilt = optimize(original)
    same = rebuilt == target
    before, after = fingerprints(original), fingerprints(target)
    reverse = {tok: v for v, tok in after.items()}
    assert len(reverse) == len(after)
    m = lambda vs: [reverse[before[v]] for v in vs]  # noqa: E731
    exp_in = set(rec["exp_in"])
    clip_pairs = [(x, o) for x, o in rec["clip"] if o in exp_in]
    out = dict(
        normals=m(rec["normals"]),
        exp_in=m(rec["exp_in"]),
        exp_out=m(rec["exp_out"]),
        clip_in=m([x for x, _ in clip_pairs]),
        clip_out=m([o for _, o in clip_pairs]),
    )
    assert (
        len(out["normals"]) == 52 * 9
        and len(out["exp_out"]) == 8 * 52
        and len(out["clip_in"]) == 8 * 52
    )
    return out, same


def increments(target, normals):
    """The 416 GBM log increments, found exactly as A01 baseline.graph_boundaries finds them."""
    import math
    from research.advantage_frontier_20260923 import barrier_oracle_depth as B  # noqa: N812

    f, w = target["fraction_bits"], target["width"]
    dt = B.T / 52
    common_c = round(B.SIGMA * math.sqrt(dt * B.CORR) * 2**f)
    idio_c = round(B.SIGMA * math.sqrt(dt * (1 - B.CORR)) * 2**f)
    drift = round((B.RATE - 0.5 * B.SIGMA**2) * dt * 2**f)
    producers = {v: n for n in target["nodes"] for v in n["out"]}
    normal_set, out = set(normals), []
    for n in target["nodes"]:
        if n["op"] != "add":
            continue
        noise, fixed = sorted((producers[v] for v in n["args"]), key=lambda x: x["op"])
        if (
            noise["op"] != "add"
            or fixed["op"] != "const"
            or fixed["params"]["value"] != drift % (1 << w)
        ):
            continue
        ops = [producers[v] for v in noise["args"]]
        if not all(o["op"] == "cmul" and o["args"][0] in normal_set for o in ops):
            continue
        if sorted(o["params"]["c"] for o in ops) != sorted((common_c, idio_c)):
            continue
        out.append(n["out"][0])
    assert len(out) == 8 * 52
    return out


def classify(target, b):
    producers = {v: i for i, n in enumerate(target["nodes"]) for v in n["out"]}
    inputs = {i for i, n in enumerate(target["nodes"]) if n["op"] == "input"}

    def closure(roots, stop=()):
        stop, seen, stack = set(stop), set(), list(roots)
        while stack:
            v = stack.pop()
            if v in stop:
                continue
            i = producers[v]
            if i in seen or i in inputs:
                continue
            seen.add(i)
            stack.extend(target["nodes"][i]["args"])
        return seen

    inc = increments(target, b["normals"])
    sets = {
        "normals": closure(b["normals"]),
        "correlation": closure(inc, b["normals"]),
        "prefix": closure(b["clip_in"], inc),
        "clip": closure(b["clip_out"], b["clip_in"]),
        "exp": closure(b["exp_out"], b["exp_in"]),
        "tail": closure(target["outputs"].values(), b["exp_out"]),
    }
    labels, shared = {}, []
    for i, n in enumerate(target["nodes"]):
        if i in inputs:
            labels[i] = "uniform"
            continue
        mem = [s for s in STAGES[:-1] if i in sets[s]]
        assert mem, ("unattributed", i, n)
        labels[i] = mem[0] if len(mem) == 1 else "shared"
        if len(mem) > 1:
            shared.append(dict(node=i, op=n["op"], memberships=mem))
    return labels, shared


def floor_stages():
    """Floor-model T per stage for the same B8x52 call (plan110 W0 floor_model, Box-Muller loader,
    72-bit)."""
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "fm", ROOT / "research/plan110_w0/ws_floor/floor_model.py"
    )
    fm = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fm)
    na, nt = fm.CASES["B8x52"]
    n_norm, n, p = nt * (na + 1), 72, 40
    prefix, post, exps, tail, _ = fm.path_stage_options(na, nt, n, p, False)
    want = {"b_cos": 10, "b_g": 6, "deg_cos": 3, "deg_g": 6}
    li = next(li for lp, li in fm.loader_options("box_muller", p) if lp == want)
    inst = -(-n_norm // li["normals"])
    loader = fm.stage(
        "loader", li["depth"], inst, li["ands"], li["peak"], li["words"], li["normals"], li["rot_t"]
    )
    stages = [loader] + prefix["hillis_steele_cs"] + post + exps["ln2_rr_b10"]
    r = fm.evaluate(stages, tail, n, 10**7, n_norm * fm.UNIFORM_BITS, set())
    rows = {
        s["name"]: dict(ands_call=2 * s["inst"] * s["ands"], fwd_depth=s["depth"]) for s in stages
    }
    rows["barrier_and_payoff"] = dict(
        ands_call=2 * (tail["alive"][1] + tail["average"][1] + 2 * n), fwd_depth=None
    )
    return rows, dict(call_ands=2 * r["forward_ands"], call_depth=2 * r["forward"])


def main(out):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=False)
    target, source, capped, c11 = (
        load(A10 / "target.json"),
        load(A10 / "source.json"),
        load(A10 / "schedule_capped.json"),
        load(C11),
    )
    a01 = load(A01)
    b, same = boundaries(target)
    labels, shared = classify(target, b)
    nodes = [i for i, n in enumerate(target["nodes"]) if n["op"] != "input"]
    assert len(nodes) == len(source["forward_calls"])
    leaf = {}
    for key in source["library_keys"]:
        meta = load(A10 / "leaves" / f"{key}.json")
        gates = np.load(A10 / "leaves" / meta["gate_file"])
        assert sha(A10 / "leaves" / meta["gate_file"]) == meta["sha256"]
        tof = leaf_toffoli_depth(gates, meta["resources"]["qubits"])
        assert tof == c11["leaf_toffoli_depth"][key], (key, tof, c11["leaf_toffoli_depth"][key])
        leaf[key] = dict(
            op=meta["op"], ccx=meta["resources"]["ccx"], t=meta["resources"]["t_count"], tof=tof
        )

    stage_of_call = []
    by = {s: Counter() for s in STAGES}
    by_op = defaultdict(Counter)
    for ci, (ni, call) in enumerate(zip(nodes, source["forward_calls"])):
        node = target["nodes"][ni]
        assert node["args"] == call["args"] and node["out"] == call["out"]
        s = labels[ni]
        stage_of_call.append(s)
        L = leaf[call["leaf"]]
        for k, v in (("calls", 1), ("ccx", 2 * L["ccx"]), ("t_count", 2 * L["t"])):
            by[s][k] += v
        by_op[(s, node["op"])]["t_count"] += 2 * L["t"]
        by_op[(s, node["op"])]["calls"] += 1
    tot_t = sum(by[s]["t_count"] for s in STAGES)
    tot_ccx = sum(by[s]["ccx"] for s in STAGES)
    assert tot_t == c11["financial_recount"]["t_count"] == source["resources"]["t_count"]
    assert tot_ccx == c11["financial_recount"]["ccx"]

    # Batch-owner Toffoli depth over the capped batches (both directions).
    depth_owner = Counter()
    for g in capped["groups"]:
        calls = g["call_indices"]
        top = max(calls, key=lambda i: (leaf[source["forward_calls"][i]["leaf"]]["tof"], -i))
        depth_owner[stage_of_call[top]] += 2 * leaf[source["forward_calls"][top]["leaf"]]["tof"]
    assert sum(depth_owner.values()) == c11["financial_recount"]["toffoli_depth"]

    # One dependency-only critical path (unlimited batching), forward only, then x2.
    producer_call = {}
    for ci, call in enumerate(source["forward_calls"]):
        for v in call["out"]:
            producer_call[v] = ci
    finish, pred = [0] * len(nodes), [None] * len(nodes)
    for ci, call in enumerate(source["forward_calls"]):
        best, arg = 0, None
        for a in call["args"]:
            pc = producer_call.get(a)
            if pc is not None and finish[pc] > best:
                best, arg = finish[pc], pc
        finish[ci] = best + leaf[call["leaf"]]["tof"]
        pred[ci] = arg
    end = max(range(len(nodes)), key=lambda i: finish[i])
    cp = Counter()
    i = end
    while i is not None:
        cp[stage_of_call[i]] += 2 * leaf[source["forward_calls"][i]["leaf"]]["tof"]
        i = pred[i]
    cp_total = 2 * finish[end]

    # A01 cross-check: its three categories must equal our stage sums.
    a01c = a01["category_costs"]
    check = {
        "scalar_normals": (by["normals"]["t_count"], a01c["scalar_normals"]["t_count"]),
        "correlation": (by["correlation"]["t_count"], a01c["correlation"]["t_count"]),
        "path_payoff": (
            sum(by[s]["t_count"] for s in ("prefix", "clip", "exp", "tail")),
            a01c["path_payoff"]["t_count"],
        ),
    }
    floor, floor_tot = floor_stages()
    fmap = {
        "normals": ["loader"],
        "correlation": ["increments"],
        "prefix": ["date_prefix", "carry"],
        "clip": ["clip"],
        "exp": [k for k in floor if k.startswith("exp") or k == "exponential"],
        "tail": ["barrier_and_payoff"],
    }
    res = dict(
        schema="oracle-cost-ledger-v1",
        case="B8x52",
        inputs={
            str(p.relative_to(ROOT)): sha(p)
            for p in (
                A10 / "target.json",
                A10 / "source.json",
                A10 / "schedule_capped.json",
                C11,
                A01,
            )
        },
        builder_rebuild_equals_target=same,
        stages={
            s: dict(
                by[s], batch_owner_toffoli_depth=depth_owner[s], critical_path_toffoli_depth=cp[s]
            )
            for s in STAGES
        },
        by_stage_and_op={f"{s}/{op}": dict(v) for (s, op), v in sorted(by_op.items())},
        totals=dict(
            t_count=tot_t,
            ccx=tot_ccx,
            toffoli_depth_batched=sum(depth_owner.values()),
            toffoli_depth_dependency_only=cp_total,
        ),
        iterate=dict(
            t_count=c11["u2_iterate"]["t_count"],
            ccx=c11["u2_iterate"]["ccx"],
            toffoli_depth=c11["u2_iterate"]["toffoli_depth"],
            reflection_toffoli_depth=c11["u2_parts"]["reflection_toffoli_depth"],
            selector_toffoli_depth_each=c11["u2_parts"]["selector_toffoli_depth"],
        ),
        a01_crosscheck={k: dict(ours=a, a01=b_, equal=a == b_) for k, (a, b_) in check.items()},
        floor=dict(stages=floor, totals=floor_tot, mapping=fmap),
        shared_nodes=len(shared),
        shared_examples=shared[:20],
    )
    (out / "ledger.json").write_text(json.dumps(res, indent=1, sort_keys=True) + "\n")
    print(
        json.dumps(
            dict(
                stages=res["stages"],
                totals=res["totals"],
                a01=res["a01_crosscheck"],
                same=same,
                floor_tot=floor_tot,
                floor=floor,
                shared=len(shared),
            ),
            indent=1,
        )
    )


if __name__ == "__main__":
    main(sys.argv[1])
