"""Lever 5 (branch oracle-cost, Dec 7): a narrower base-2 exponential, spending the bias headroom.

Input: a base-2 step-4 directory (base2_exp, optionally with loader_fold on top). There every
exponential is
    p = w(f),  f = y mod 2^40 in chunks (26,14), (13,13), (0,13),  three lookups, two floor
    products, two adds.
Narrowed: drop the low d bits of f (truncate), split the remaining 40 - d bits into hi (q1 bits) and
mid (q2 bits):
    a = f >> (d + q2),  b = (f >> d) mod 2^q2,
    A[a] = round(2^40 2^(a 2^(d + q2 - 40))),  B[b] = round(2^40 (2^(b 2^(d - 40)) - 1)),
    p = A + floor(A B / 2^40),   stock = shift(p, k) as before.
Removed per exponential: the low chunk's bits node, its lookup, the second floor product and its
add.
Error (proved, mpmath 60 digits): with ft = f with its low d bits cleared and E(x) = 2^40 2^(x /
2^40) >= 2^40,
    |p - E(f)| / E(f) <= max_(a,b) |p(a,b) - E(ft)| / 2^40 + (2^((2^d - 1) / 2^40) - 1),
and |p - E(ft)| <= eA (1 + Bmax / 2^40) + Amax_exact eB / 2^40 + 1 (table roundings eA, eB measured
exactly
over the tables, the floor < 1); the sum is alpha. A sampled comparison on edge and random f checks
it.
Lookup leaves pass check_lookup. The bias certificate (lever_bias) is run on the result before it is
used.
Run: python -m research.oracle_cost.narrow_exp <base2_step4_dir> <out_dir> <cap> <d> <q1> <q2>
"""

import hashlib
import json
import random
import shutil
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np
from mpmath import mp, mpf

from research.claim_debts_20261022.c11 import iterate_compile as C  # noqa: N812
from research.limitation_program_20261001.checkpoint_circuit import _native_cost
from research.oracle_cost.alias_leaf import LOWERING, build_select_swap_lookup
from research.oracle_cost.check_alias_leaf import check_lookup
from research.oracle_cost.step2_integrate import C11_OUT, window_m
from research.oracle_cost.step3_splice import spec_key, validators

W, FB = 72, 40
F = 1 << FB


def tables(d, q1, q2):
    mp.dps = 60
    two = mpf(2)
    A = [F * two ** (mpf(a) * two ** (d + q2 - FB)) for a in range(1 << q1)]
    B = [F * (two ** (mpf(b) * two ** (d - FB)) - 1) for b in range(1 << q2)]
    return A, B


def evaluate(f, tA, tB, d, q2):
    a, b = f >> (d + q2), (f >> d) & ((1 << q2) - 1)
    t = tA[a]
    return t + ((t * tB[b]) >> FB)


def error_bound(A, B, tA, tB, d):
    mp.dps = 60
    eA = max(abs(x - y) for x, y in zip(A, tA))
    eB = max(abs(x - y) for x, y in zip(B, tB))
    bmax, amax = max(tB) / mpf(F), max(A)
    table_part = (eA * (1 + bmax) + amax * eB / F + 1) / F
    trunc = mpf(2) ** (mpf((1 << d) - 1) / F) - 1
    alpha = (table_part + trunc) * (1 + mpf(10) ** -20)
    return dict(
        alpha_upper=float(alpha),
        alpha_upper_text=mp.nstr(alpha, 30),
        truncation=float(trunc),
        table_and_floor=float(table_part),
        eA=float(eA),
        eB=float(eB),
    )


def sampled(tA, tB, d, q2, n=200000, seed=17):
    mp.dps = 40
    rnd = random.Random(seed)
    pts = [0, 1, F - 1, (1 << d) - 1, 1 << d, F >> 1, (1 << (d + q2)) - 1] + [
        rnd.randrange(F) for _ in range(n)
    ]
    worst = mpf(0)
    for f in pts:
        want = F * mpf(2) ** (mpf(f) / F)
        worst = max(worst, abs((evaluate(f, tA, tB, d, q2) - want) / want))
    return dict(points=len(pts), max_relative_error=float(worst))


def lookup_leaf(name, rows_v, q, s, leaves_dir):
    rows = [[v] for v in rows_v]
    bits = max(rows_v).bit_length()
    rep = check_lookup(rows, q, s, (bits,), 300)
    gates, qubits, args, outs, _ = build_select_swap_lookup(rows, q, s, (bits,))
    assert hashlib.sha256(gates.tobytes()).hexdigest() == rep["gate_sha256"]
    params = dict(table=name, bits=q)
    key = spec_key(
        dict(op="lookup", width=W, fraction_bits=FB, params=params, table=rows, lowering=LOWERING)
    )
    np.save(leaves_dir / f"{key}.npy", gates)
    cost = _native_cost(gates, qubits, False)
    entry = dict(
        key=key,
        op="lookup",
        params=params,
        args=[x.tolist() for x in args],
        outs=[o.tolist() for o in outs],
        resources=dict(cost, qubits=int(qubits)),
        gate_file=f"{key}.npy",
        sha256=hashlib.sha256((leaves_dir / f"{key}.npy").read_bytes()).hexdigest(),
        table_bits=len(rows) * W,
        oracle_cost_lowering=LOWERING,
        oracle_cost_check=dict(rep, s_bits=s, data_bits=bits),
    )
    (leaves_dir / f"{key}.json").write_text(json.dumps(entry))
    return dict(
        key=key,
        rows=rows,
        ccx=int(cost["ccx"]),
        qubits=int(qubits),
        toffoli_depth=rep["toffoli_depth"],
    )


def main(step_dir, out, cap, d, q1, q2):
    sys.set_int_max_str_digits(0)
    cap, d, q1, q2 = int(cap), int(d), int(q1), int(q2)
    assert d + q1 + q2 == FB
    step_dir, out = Path(step_dir).resolve(), Path(out).resolve()
    out.mkdir(parents=True, exist_ok=False)
    target = json.loads((step_dir / "target.json").read_text())
    source = json.loads((step_dir / "source.json").read_text())
    mapping = json.loads((step_dir / "replacements.json").read_text())
    prev = json.loads((step_dir / "step4_splice.json").read_text())
    assert "constants" in prev.get("proofs", {}), "needs a base-2 (lever 1) directory"
    nodes = target["nodes"]
    calls = iter(source["forward_calls"])
    call_of = {i: dict(next(calls)) for i, n in enumerate(nodes) if n["op"] != "input"}
    producer = {v: i for i, n in enumerate(nodes) for v in n["out"]}
    consumers = defaultdict(list)
    for i, n in enumerate(nodes):
        for a in n["args"]:
            consumers[a].append(i)

    A, B = tables(d, q1, q2)
    tA, tB = [int(mp.nint(x)) for x in A], [int(mp.nint(x)) for x in B]
    err = error_bound(A, B, tA, tB, d)
    samp = sampled(tA, tB, d, q2)
    assert samp["max_relative_error"] <= err["alpha_upper"], (samp, err)
    print(json.dumps(dict(error=err, sampled=samp)), flush=True)

    # locate each exponential: shift(add2(add1, mul2(add1, lk_lo)), k); add1 = add(lk_hi,
    # mul1(lk_hi, lk_mid))
    exps = []
    for i, n in enumerate(nodes):
        if n["op"] != "shift":
            continue
        add2 = producer[n["args"][0]]
        assert nodes[add2]["op"] == "add"
        ops = {nodes[producer[a]]["op"]: producer[a] for a in nodes[add2]["args"]}
        add1, mul2 = ops["add"], ops["mul"]
        assert set(nodes[mul2]["args"]) >= {nodes[add1]["out"][0]}
        (lk_lo,) = [
            producer[a] for a in nodes[mul2]["args"] if nodes[producer[a]]["op"] == "lookup"
        ]
        assert nodes[lk_lo]["params"]["table"] == "exp_lo"
        bits_lo = producer[nodes[lk_lo]["args"][0]]
        ops1 = {nodes[producer[a]]["op"]: producer[a] for a in nodes[add1]["args"]}
        lk_hi, mul1 = ops1["lookup"], ops1["mul"]
        (lk_mid,) = [producer[a] for a in nodes[mul1]["args"] if producer[a] != lk_hi]
        assert (
            nodes[lk_hi]["params"]["table"] == "exp_hi"
            and nodes[lk_mid]["params"]["table"] == "exp_mid"
        )
        b_hi, b_mid = producer[nodes[lk_hi]["args"][0]], producer[nodes[lk_mid]["args"][0]]
        for j in (add2, mul2, lk_lo, bits_lo):
            assert len(consumers[nodes[j]["out"][0]]) == (
                1 if j != add2 else len(consumers[nodes[add2]["out"][0]])
            )
        exps.append(
            dict(
                shift=i,
                add1=add1,
                add2=add2,
                mul2=mul2,
                lk_lo=lk_lo,
                bits_lo=bits_lo,
                b_hi=b_hi,
                b_mid=b_mid,
                lk_hi=lk_hi,
                lk_mid=lk_mid,
            )
        )
    assert len(exps) == 416

    shutil.copytree(step_dir / "leaves", out / "leaves")
    leaves_dir = out / "leaves"
    s_hi, s_mid = min(4, q1 - 1), min(4, q2 - 1)
    lk = dict(
        exp_hi=lookup_leaf("exp_hi", tA, q1, s_hi, leaves_dir),
        exp_mid=lookup_leaf("exp_mid", tB, q2, s_mid, leaves_dir),
    )
    from research.controlled_source_completion.primitives import Library

    lib = Library(leaves_dir, W, FB, {})
    bp_hi, bp_mid = (
        dict(shift=d + q2, width=q1, signed=False),
        dict(shift=d, width=q2, signed=False),
    )
    key_hi = lib.get(dict(op="bits", args=[], params=bp_hi, out=[]))[0]
    key_mid = lib.get(dict(op="bits", args=[], params=bp_mid, out=[]))[0]

    removed = set()
    for e in exps:
        removed |= {e["add2"], e["mul2"], e["lk_lo"], e["bits_lo"]}
    p_new = {nodes[e["add2"]]["out"][0]: nodes[e["add1"]]["out"][0] for e in exps}
    b_hi = {e["b_hi"] for e in exps}
    b_mid = {e["b_mid"] for e in exps}
    lk_hi = {e["lk_hi"] for e in exps}
    lk_mid = {e["lk_mid"] for e in exps}
    new_nodes, new_calls = [], []
    for i, n in enumerate(nodes):
        if i in removed:
            continue
        n = dict(n, params=dict(n["params"]), args=[p_new.get(a, a) for a in n["args"]])
        call = dict(call_of[i]) if n["op"] != "input" else None
        if call is not None:
            call["args"] = [p_new.get(a, a) for a in call["args"]]
        if i in b_hi:
            n["params"], call["leaf"] = dict(bp_hi), key_hi
        if i in b_mid:
            n["params"], call["leaf"] = dict(bp_mid), key_mid
        if i in lk_hi:
            n["params"], call["leaf"] = dict(table="exp_hi", bits=q1), lk["exp_hi"]["key"]
        if i in lk_mid:
            n["params"], call["leaf"] = dict(table="exp_mid", bits=q2), lk["exp_mid"]["key"]
        new_nodes.append(n)
        if call is not None:
            new_calls.append(call)
    ren = {}
    for n in new_nodes:
        for v in n["out"]:
            ren[v] = len(ren)
    for n in new_nodes:
        n["args"], n["out"] = [ren[x] for x in n["args"]], [ren[x] for x in n["out"]]
    for c in new_calls:
        c["args"], c["out"] = [ren[x] for x in c["args"]], [ren[x] for x in c["out"]]
        c["argument_copy_cx"] = 2 * W * len(c["args"])
    seen = set()
    for n in new_nodes:
        assert all(x in seen for x in n["args"]), "use before definition"
        seen.update(n["out"])
    inputs = [n for n in new_nodes if n["op"] == "input"]
    proofs = dict(
        prev["proofs"],
        error=err,
        sampled=samp,
        narrow_exp=dict(d=d, q1=q1, q2=q2, s_hi=s_hi, s_mid=s_mid),
        lookup_leaves={
            k: {x: v[x] for x in ("key", "ccx", "qubits", "toffoli_depth")} for k, v in lk.items()
        },
    )
    meta = dict(
        lever=5,
        method=f"narrow base-2 exp: drop {d} low bits, two lookups ({q1}, {q2} bits), one product",
        proofs=proofs,
        levers=[x for x in prev.get("levers", [prev.get("lever")]) if x] + [5],
    )
    tabs = {k: v for k, v in target["tables"].items() if k != "exp_lo"}
    tabs.update(exp_hi=lk["exp_hi"]["rows"], exp_mid=lk["exp_mid"]["rows"])
    new_target = dict(
        target,
        nodes=new_nodes,
        inputs=[n["out"][0] for n in inputs],
        outputs={k: ren[v] for k, v in target["outputs"].items()},
        tables=tabs,
        oracle_cost_lever5=dict(meta, removed_nodes=len(removed)),
    )
    rand = sum(n["params"]["bits"] for n in inputs)
    new_source = dict(
        source,
        values=len(ren),
        inputs=inputs,
        outputs=new_target["outputs"],
        forward_calls=new_calls,
        library=str(leaves_dir),
        library_workspace_relative=str(leaves_dir),
        library_keys=sorted({c["leaf"] for c in new_calls}),
        resources=dict(source["resources"], random_hadamards=rand),
    )
    (out / "target.json").write_text(json.dumps(new_target))
    (out / "source.json").write_text(json.dumps(new_source))
    (out / "replacements.json").write_text(json.dumps(mapping, indent=1))
    with validators(mapping, leaves_dir) as V7:
        schedule = V7.make_compact_schedule(new_target, new_source, cap)
    (out / "schedule_capped.json").write_text(json.dumps(schedule))
    from research.oracle_cost.step2_reflection import make_tree_reflection

    C.make_reflection = make_tree_reflection
    fin, _, tof = C.financial(new_source, new_target, schedule)
    u2 = json.loads((C11_OUT / "u2_selector_gates.json").read_text())
    it, _ = C.compose(fin, np.asarray(u2["gates"], dtype=np.int32), u2["qubits"], rand + 53)
    supply = 4 * it["ccx"] / 1e5
    res = dict(
        schema="oracle-cost-lever5-narrow-exp-v1",
        cap=cap,
        random_bits=rand,
        batches=len(schedule["groups"]),
        schedule_resources=schedule["resources"],
        financial=fin,
        iterate=it,
        window_m_depth_only=window_m(it["toffoli_depth"]),
        supply_depth=supply,
        window_m=window_m(max(it["toffoli_depth"], supply)),
        leaf_toffoli_depth=tof,
        base=str(step_dir),
        **meta,
    )
    (out / "step4_splice.json").write_text(json.dumps(res, indent=1, sort_keys=True, default=int))
    print(
        json.dumps(
            dict(
                alpha=err["alpha_upper"],
                removed=len(removed),
                fin_tof=fin["toffoli_depth"],
                it_tof=it["toffoli_depth"],
                it_ccx=it["ccx"],
                supply=supply,
                window_m=res["window_m"],
            ),
            indent=1,
            default=int,
        )
    )


if __name__ == "__main__":
    main(*sys.argv[1:])
