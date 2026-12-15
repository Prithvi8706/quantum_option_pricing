"""Lever 1 (branch oracle-cost): base-2 exponential, with 1/ln2 folded into the log-price constants.

Before (step 4 idea 4): every stock is exp(x / 2^40) of a natural-log word x, computed as
    k = floor(x * INV_LN2 / 2^80),  r = x - k * LN2,  p = 2^40 exp(r / 2^40) from three chunks,
    stock = shift(p, k),
which costs per exponential a 72-bit cmul by 2^40/ln2, a cmul by ln2, a sub and the r + 1 add.
After: the whole log-price chain carries y = x / ln2 (a base-2 log). The constants that build it are
rescaled once:
    common and idiosyncratic coefficients, the drift, the initial log spot and the two clip bounds
    (c' = round(c_exact * 2^40 / ln2), from the exact model values, ties checked),
so y is a sum of the same normals times the new constants. Then, exactly,
    2^(y / 2^40) = 2^k * 2^(f / 2^40),   k = floor(y / 2^40) (the old bits(.,40) node, now on y),  f
    = y mod 2^40,
    f = a 2^26 + b 2^13 + c,   2^(f/2^40) 2^40 = A[a] (1 + B[b]/2^40) (1 + C[c]/2^40),
    A[a] = 2^40 2^(a 2^-14),  B[b] = 2^40 (2^(b 2^-27) - 1),  C[c] = 2^40 (2^(c 2^-40) - 1).
The circuit uses the rounded tables T1, E2, E3 (E3 is no longer the identity, so the low chunk gets
its own 13-bit
lookup) and the same two floor products v = T1 + floor(T1 E2 / 2^40), w = v + floor(v E3 / 2^40), p
= w,
stock = shift(p, k). Removed per exponential: cmul 1/ln2, bits(-40), cmul ln2, sub, add(r + 1).
Added per exponential: one 13-bit lookup.

Proofs written to the result (exact or with stated mpmath margins):
  * constants: mpmath at 80 digits, each new literal at least 1e-20 ulp from a rounding tie; the
    model values are
    checked inside the archived exact enclosures (A02 bridge raw_log_prefix_envelopes); the new
    literal errors in
    the natural-log domain |ln2 c' / 2^40 - c_exact| are written out (for the bias certificate);
  * the log chain: every node fed by a rescaled constant reaches only add, the clip (lt/select) and
    the old
    cmul 1/ln2 sites, so nothing else changes meaning;
  * error: worst-case |w - 2^40 2^(f/2^40)| over all f in [0, 2^40), from the table rounding errors
    and the two
    floors, divided by the smallest exact value 2^40, gives the relative stock error alpha (there is
    no range
    reduction error any more: y = k 2^40 + f exactly);
  * sampled comparison against mpmath on edge and random f; every lookup leaf passes check_lookup;
  * each new Wallace constant multiplier is checked exact against the library's default leaf for the
    same
    constant and against the reference map (dirty outputs, clean scratch, literal inverse).
Run: python -m research.oracle_cost.base2_exp <step4_lookup_dir> <out_dir> <cap>
"""

import hashlib
import json
import random
import shutil
import sys
from collections import defaultdict
from fractions import Fraction
from pathlib import Path

import numpy as np
from mpmath import mp, mpf, log, sqrt, nint

from research.claim_debts_20261022.c11 import iterate_compile as C  # noqa: N812
from research.controlled_source_completion.primitives import Library, array_gates
from research.limitation_program_20261001.checkpoint_circuit import _native_cost
from research.oracle_cost import lowdepth_leaves as LD  # noqa: N812
from research.oracle_cost.alias_leaf import LOWERING, build_select_swap_lookup
from research.oracle_cost.check_alias_leaf import check_lookup
from research.oracle_cost.check_lowdepth import run as run_leaf, EDGE, MASK
from research.oracle_cost.step2_integrate import C11_OUT, window_m
from research.oracle_cost.step3_splice import spec_key, validators
from research.oracle_cost.step4_lookup_exp import INV_LN2
from research.oracle_cost.step4_exp_splice import LN2

ROOT = Path(__file__).resolve().parents[2]
PREFIX = (
    ROOT
    / "results/limitation_program_20261001/A02_BM_native_financial_bridge_run002/raw_log_prefix_"
    "envelopes.json"
)
W, FB = 72, 40
F = 1 << FB
TOP = 1 << W
CHUNKS = (
    ("exp_hi", 14, 26, 4),
    ("exp_mid", 13, 13, 4),
    ("exp_lo", 13, 0, 4),
)  # name, bits, shift, s_bits
OLD = dict(
    common=28930064714,
    idio=35431948387,
    drift=-317166816,
    initial=5063438167381,
    clip_lo=-12193974156573,
    clip_hi=9145480617430,
)


def signed(v):
    return v - TOP if v >> (W - 1) else v


def model_values():
    """Exact model values (mpmath, 80 digits) of the log-chain constants, in units of 1 (not
    2^-40)."""
    mp.dps = 80
    return dict(
        common=mpf("0.3") * sqrt(mpf("0.4") / 52),
        idio=mpf("0.3") * sqrt(mpf("0.6") / 52),
        drift=mpf(-3) / 10400,
        initial=log(100),
    )


def new_constants():
    mp.dps = 80
    ln2 = log(2)
    exact = model_values()
    enc = json.loads(PREFIX.read_text())["cases"]["B8x52"]
    sys.set_int_max_str_digits(0)

    def inside(v, pair):
        lo, hi = (Fraction(*p) for p in pair)
        return mpf(lo.numerator) / lo.denominator <= v <= mpf(hi.numerator) / hi.denominator

    assert inside(exact["common"], enc["exact_common_coefficient_enclosure"]), "common coefficient"
    assert inside(exact["idio"], enc["exact_idio_coefficient_enclosure"]), "idio coefficient"
    assert Fraction(*enc["exact_drift"]) == Fraction(-3, 10400), "drift"
    rep, new = {}, {}
    for name, v in exact.items():
        old_lit = int(nint(v * F))
        assert old_lit == OLD[name], (
            name,
            old_lit,
            OLD[name],
        )  # the archived literal is round(v 2^40)
        scaled = v * F / ln2
        lit = int(nint(scaled))
        tie = abs(abs(scaled - lit) - mpf("0.5"))
        assert tie > mpf(10) ** -20, f"{name}: too close to a rounding tie"
        err_log = abs(ln2 * lit / F - v)  # natural-log domain literal error
        new[name] = lit
        rep[name] = dict(
            old=OLD[name],
            new=lit,
            log_domain_error_upper=float(err_log * (1 + mpf(10) ** -20)),
            log_domain_error_upper_text=mp.nstr(err_log * (1 + mpf(10) ** -20), 30),
        )
    # clip bounds: the old literals are round(-16 ln2 2^40) and round(12 ln2 2^40) (checked); base 2
    # makes them exact
    for name, mult in (("clip_lo", -16), ("clip_hi", 12)):
        assert int(nint(mult * ln2 * F)) == OLD[name], name
        new[name] = mult * F
        rep[name] = dict(old=OLD[name], new=new[name], base2_value=mult)
    return new, rep


def exact_tables():
    mp.dps = 60
    two = mpf(2)
    A = [F * two ** (mpf(a) / (1 << 14)) for a in range(1 << 14)]
    B = [F * (two ** (mpf(b) / (1 << 27)) - 1) for b in range(1 << 13)]
    Cc = [F * (two ** (mpf(c) / F) - 1) for c in range(1 << 13)]
    return dict(exp_hi=A, exp_mid=B, exp_lo=Cc)


def rounded(exact):
    out, rep = {}, {}
    for name, vals in exact.items():
        ints = [int(nint(v)) for v in vals]
        err = max(abs(v - i) for v, i in zip(vals, ints))
        tie = min(abs(abs(v - i) - mpf(0.5)) for v, i in zip(vals, ints))
        assert tie > mpf(10) ** -30, "a table value is too close to a rounding tie"
        assert min(ints) >= 0
        out[name] = ints
        rep[name] = dict(
            entries=len(ints),
            max_value=max(ints),
            max_value_bits=max(ints).bit_length(),
            max_rounding_error=float(err),
        )
    return out, rep


def evaluate_w(f, tab):
    a, b, c = f >> 26, (f >> 13) & 8191, f & 8191
    t1, e2, e3 = tab["exp_hi"][a], tab["exp_mid"][b], tab["exp_lo"][c]
    v = t1 + ((t1 * e2) >> 40)
    return v + ((v * e3) >> 40)


def error_bound(exact, tab):
    """Worst case over all f in [0, 2^40): |w - 2^40 2^(f/2^40)| / 2^40 (the exact value is >=
    2^40)."""
    mp.dps = 60
    eps = {k: max(abs(v - i) for v, i in zip(exact[k], tab[k])) for k in exact}
    e2m = max(tab["exp_mid"]) / mpf(F)
    e3m = max(tab["exp_lo"]) / mpf(F)
    a_top, t1_top = max(exact["exp_hi"]), max(tab["exp_hi"])
    b_top = max(exact["exp_mid"]) / mpf(F)
    # v = T1 + floor(T1 E2/F) vs V* = A (1 + B/F): |T1 - A| (1 + E2/F) + A |E2 - B| / F + 1 (floor)
    dv = eps["exp_hi"] * (1 + e2m) + a_top * eps["exp_mid"] / F + 1
    v_top = t1_top * (1 + e2m)
    v_star_top = a_top * (1 + b_top)
    # w = v + floor(v E3/F) vs W* = V* (1 + C/F): |v - V*| (1 + E3/F) + V* |E3 - C| / F + 1 (floor)
    dw = dv * (1 + e3m) + v_star_top * eps["exp_lo"] / F + 1
    alpha = dw / F * (1 + mpf(10) ** -20)
    return dict(
        abs_error_ulp_upper=float(dw),
        alpha_upper=float(alpha),
        alpha_upper_text=mp.nstr(alpha, 30),
        v_top=float(v_top),
        table_rounding={k: float(v) for k, v in eps.items()},
    )


def sampled(tab, n=200000, seed=7):
    mp.dps = 40
    rnd = random.Random(seed)
    pts = [0, 1, F - 1, F - 2, (1 << 26) - 1, 1 << 26, (1 << 13) - 1, 1 << 13, F >> 1] + [
        rnd.randrange(F) for _ in range(n)
    ]
    worst = mpf(0)
    for f in pts:
        want = F * mpf(2) ** (mpf(f) / F)
        worst = max(worst, abs((evaluate_w(f, tab) - want) / want))
    return dict(points=len(pts), max_relative_error=float(worst))


def build_lookup_leaves(tab, leaves_dir):
    out = {}
    for name, q, _, s in CHUNKS:
        rows = [[v] for v in tab[name]]
        bits = max(tab[name]).bit_length()
        rep = check_lookup(rows, q, s, (bits,), 300)
        gates, qubits, args, outs, _ = build_select_swap_lookup(rows, q, s, (bits,))
        assert hashlib.sha256(gates.tobytes()).hexdigest() == rep["gate_sha256"]
        params = dict(table=name, bits=q)
        spec = dict(
            op="lookup", width=W, fraction_bits=FB, params=params, table=rows, lowering=LOWERING
        )
        key = spec_key(spec)
        np.save(leaves_dir / f"{key}.npy", gates)
        cost = _native_cost(gates, qubits, False)
        entry = dict(
            key=key,
            op="lookup",
            params=params,
            args=[a.tolist() for a in args],
            outs=[o.tolist() for o in outs],
            resources=dict(cost, qubits=int(qubits)),
            gate_file=f"{key}.npy",
            sha256=hashlib.sha256((leaves_dir / f"{key}.npy").read_bytes()).hexdigest(),
            table_bits=len(rows) * W,
            oracle_cost_lowering=LOWERING,
            oracle_cost_check=dict(rep, s_bits=s, data_bits=bits),
        )
        (leaves_dir / f"{key}.json").write_text(json.dumps(entry))
        out[name] = dict(key=key, rows=rows, check=rep, ccx=int(cost["ccx"]), qubits=int(qubits))
    return out


def wallace_cmul(lib, leaves_dir, c, n=300, seed=11):
    """Library default cmul leaf for c (the validator's entry) plus the checked Wallace lowering of
    the same map."""
    base_key, base = lib.get(dict(op="cmul", args=[], params=dict(c=c), out=[]))
    base_gates = np.load(leaves_dir / base["gate_file"])
    p, args, outs = LD.build_wallace_constant_multiplier(W, FB, c)
    gates = array_gates(p)
    args, outs = [list(map(int, a)) for a in args], [list(map(int, o)) for o in outs]
    assert [len(a) for a in args] == [len(a) for a in base["args"]] and len(outs[0]) == len(
        base["outs"][0]
    )
    r = random.Random(seed)
    rows = (
        [[e] for e in EDGE]
        + [[r.getrandbits(W)] for _ in range(n)]
        + [[int(r.uniform(-8, 8) * 2**40) & MASK] for _ in range(n // 4)]
    )
    for i, words in enumerate(rows):
        init = [0, MASK, r.getrandbits(W)][i % 3]
        new, dirty, back = run_leaf(gates, p.qubits, args, outs, words, init)
        old, old_dirty, old_back = run_leaf(
            base_gates, base["resources"]["qubits"], base["args"], base["outs"], words, init
        )
        want = init ^ ((signed(words[0]) * c >> FB) & MASK)
        assert new == old, ("differs from library leaf", c, words)
        assert new[1] == want and new[0] == words, ("differs from reference", c, words)
        assert not dirty and back and not old_dirty and old_back
    spec = dict(
        op="cmul",
        params=dict(c=c),
        oracle_cost_lowering=LD.LOWERING,
        oracle_cost_label=f"cmul-wallace-{c}",
        replaces=base_key,
    )
    key = hashlib.sha256(
        json.dumps(spec, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()[:20]
    np.save(leaves_dir / f"{key}.npy", gates)
    cost = _native_cost(gates, p.qubits, False)
    entry = dict(
        base,
        key=key,
        spec=spec,
        resources=dict(
            base["resources"],
            qubits=p.qubits,
            **{k: v for k, v in cost.items() if k in base["resources"]},
        ),
        gate_file=f"{key}.npy",
        sha256=hashlib.sha256((leaves_dir / f"{key}.npy").read_bytes()).hexdigest(),
        args=args,
        outs=outs,
    )
    (leaves_dir / f"{key}.json").write_text(json.dumps(entry))
    check = dict(
        ok=True,
        cases=len(rows),
        qubits=p.qubits,
        ccx=int((gates[:, 0] == 3).sum()),
        base_ccx=int(base["resources"]["ccx"]),
        gate_sha256=hashlib.sha256(gates.tobytes()).hexdigest(),
    )
    return key, base_key, check


def main(step_dir, out, cap):
    sys.set_int_max_str_digits(0)
    cap = int(cap)
    step_dir, out = Path(step_dir).resolve(), Path(out).resolve()
    out.mkdir(parents=True, exist_ok=False)
    target = json.loads((step_dir / "target.json").read_text())
    source = json.loads((step_dir / "source.json").read_text())
    mapping = json.loads((step_dir / "replacements.json").read_text())
    nodes = target["nodes"]
    calls = iter(source["forward_calls"])
    call_of = {i: dict(next(calls)) for i, n in enumerate(nodes) if n["op"] != "input"}
    consumers = defaultdict(set)
    for i, n in enumerate(nodes):
        for a in n["args"]:
            consumers[a].add(i)

    newc, crep = new_constants()
    exact = exact_tables()
    tab, table_rep = rounded(exact)
    err = error_bound(exact, tab)
    samp = sampled(tab)
    assert samp["max_relative_error"] <= err["alpha_upper"], (samp, err)
    print(json.dumps(dict(constants=crep, error=err, sampled=samp), indent=1), flush=True)

    # --- locate the 416 exponentials (step 4 idea 4 layout)
    exps = []
    for i, n in enumerate(nodes):
        if n["op"] != "cmul" or n["params"]["c"] != INV_LN2:
            continue
        x = n["args"][0]
        (b0,) = consumers[n["out"][0]]
        assert nodes[b0]["op"] == "bits" and nodes[b0]["params"] == dict(
            shift=40, width=72, signed=True
        )
        k = nodes[b0]["out"][0]
        b1 = [j for j in consumers[k] if nodes[j]["op"] == "bits"]
        sh = [j for j in consumers[k] if nodes[j]["op"] == "shift"]
        assert len(b1) == 1 and len(sh) == 1 and len(consumers[k]) == 2
        (cm2,) = consumers[nodes[b1[0]]["out"][0]]
        assert nodes[cm2]["op"] == "cmul" and nodes[cm2]["params"]["c"] == LN2
        (sub,) = consumers[nodes[cm2]["out"][0]]
        assert nodes[sub]["op"] == "sub" and nodes[sub]["args"] == [x, nodes[cm2]["out"][0]]
        (rp,) = consumers[nodes[sub]["out"][0]]
        assert nodes[rp]["op"] == "add"
        chunk = {}
        for j in consumers[nodes[rp]["out"][0]]:
            assert nodes[j]["op"] == "bits", nodes[j]
            chunk[(nodes[j]["params"]["shift"], nodes[j]["params"]["width"])] = j
        assert set(chunk) == {(26, 14), (13, 13), (0, 13)}
        lo = chunk[(0, 13)]
        lo_uses = sorted(consumers[nodes[lo]["out"][0]])
        assert len(lo_uses) == 1 and nodes[lo_uses[0]]["op"] == "mul"
        exps.append(
            dict(
                x=x,
                inv=i,
                b0=b0,
                b1=b1[0],
                cm2=cm2,
                sub=sub,
                rp=rp,
                chunk=chunk,
                lo=lo,
                lo_mul=lo_uses[0],
            )
        )
    assert len(exps) == 416

    # --- the rescaled constants and coefficients, and the log chain they feed
    const_nodes = {}
    for i, n in enumerate(nodes):
        if n["op"] != "const":
            continue
        sv = signed(n["params"]["value"] % TOP)
        for name in ("drift", "initial", "clip_lo", "clip_hi"):
            if sv == OLD[name]:
                const_nodes.setdefault(name, []).append(i)
    assert {k: len(v) for k, v in const_nodes.items()} == dict(
        drift=1, initial=1, clip_lo=1, clip_hi=1
    ), const_nodes
    cmul_nodes = {
        name: [
            i for i, n in enumerate(nodes) if n["op"] == "cmul" and n["params"]["c"] == OLD[name]
        ]
        for name in ("common", "idio")
    }
    assert len(cmul_nodes["common"]) == 52 and len(cmul_nodes["idio"]) == 416
    inv_set = {e["inv"] for e in exps} | {
        e["sub"] for e in exps
    }  # the exps read x only through these
    chain, stack = (
        set(),
        [i for v in list(const_nodes.values()) + list(cmul_nodes.values()) for i in v],
    )
    while stack:
        i = stack.pop()
        if i in chain:
            continue
        chain.add(i)
        for v in nodes[i]["out"]:
            for c in consumers[v]:
                if c not in inv_set:
                    stack.append(c)
    chain_ops = defaultdict(int)
    for i in chain:
        chain_ops[nodes[i]["op"]] += 1
    assert set(chain_ops) <= {"const", "cmul", "add", "lt", "select"}, dict(chain_ops)
    print("log chain", dict(chain_ops), flush=True)

    # --- leaves
    shutil.copytree(step_dir / "leaves", out / "leaves")
    leaves_dir = out / "leaves"
    lib = Library(leaves_dir, W, FB, {})
    lookups = build_lookup_leaves(tab, leaves_dir)
    cm_key, cm_check = {}, {}
    for name in ("common", "idio"):
        key, base_key, chk = wallace_cmul(lib, leaves_dir, newc[name])
        mapping[key] = base_key
        cm_key[name], cm_check[name] = key, chk
    bits_key = {}
    for name, q, shift, _ in CHUNKS:
        bp = dict(shift=shift, width=q, signed=False)
        bits_key[name] = (bp, lib.get(dict(op="bits", args=[], params=bp, out=[]))[0])

    # --- rewrite
    removed = set()
    for e in exps:
        removed |= {e["inv"], e["b1"], e["cm2"], e["sub"], e["rp"]}
    new_nodes, new_calls = [], []

    def put(node, call):
        new_nodes.append(node)
        if node["op"] != "input":
            new_calls.append(call)

    by_b0 = {e["b0"]: e for e in exps}
    by_chunk = {j: (e, s) for e in exps for s, j in e["chunk"].items()}
    lo_word = {}
    for i, n in enumerate(nodes):
        if i in removed:
            continue
        n = dict(n, params=dict(n["params"]))
        call = dict(call_of[i]) if n["op"] != "input" else None
        if n["op"] == "const":
            for name, idx in const_nodes.items():
                if i in idx:
                    v = newc[name]
                    n["params"]["value"] = v % TOP if n["params"]["value"] >= 0 else v
                    call["leaf"] = lib.get(dict(op="const", args=[], params=n["params"], out=[]))[0]
        if n["op"] == "cmul":
            for name, idx in cmul_nodes.items():
                if i in idx:
                    n["params"]["c"] = newc[name]
                    call["leaf"] = cm_key[name]
        if i in by_b0:  # k = bits(y, 40) directly on the base-2 log
            e = by_b0[i]
            n["args"] = [e["x"]]
            call["args"] = [e["x"]]
        if i in by_chunk:
            e, (shift, width) = by_chunk[i]
            name = {26: "exp_hi", 13: "exp_mid", 0: "exp_lo"}[shift]
            bp, bkey = bits_key[name]
            assert n["params"] == bp, (n["params"], bp)
            n["args"], call["args"] = [e["x"]], [e["x"]]
            if name == "exp_lo":  # the low chunk now needs its own table
                addr = n["out"][0]
                fresh = ("l1", "lo", i)
                n["out"], call["out"] = [("l1", "addr", i)], [("l1", "addr", i)]
                put(n, call)
                node = dict(
                    op="lookup",
                    args=[("l1", "addr", i)],
                    params=dict(table="exp_lo", bits=13),
                    out=[fresh],
                )
                put(node, dict(leaf=lookups["exp_lo"]["key"], args=list(node["args"]), out=[fresh]))
                lo_word[addr] = fresh
                continue
        if n["op"] == "lookup" and n["params"].get("table") in ("exp_hi", "exp_mid"):
            call["leaf"] = lookups[n["params"]["table"]]["key"]
        if any(a in lo_word for a in n["args"]):
            n["args"] = [lo_word.get(a, a) for a in n["args"]]
            call["args"] = list(n["args"])
        put(n, call)
    assert len(lo_word) == 416
    # SSA renumbering
    ren = {}
    for n in new_nodes:
        for v in n["out"]:
            key = tuple(v) if isinstance(v, (list, tuple)) else v
            assert key not in ren
            ren[key] = len(ren)
    r_ = lambda v: ren[tuple(v) if isinstance(v, (list, tuple)) else v]  # noqa: E731
    for n in new_nodes:
        n["args"], n["out"] = [r_(a) for a in n["args"]], [r_(v) for v in n["out"]]
    for c in new_calls:
        c["args"], c["out"] = [r_(a) for a in c["args"]], [r_(v) for v in c["out"]]
        c["argument_copy_cx"] = 2 * W * len(c["args"])
    seen = set()
    for n in new_nodes:
        assert all(a in seen for a in n["args"]), "use before definition"
        seen.update(n["out"])
    inputs = [n for n in new_nodes if n["op"] == "input"]
    removed_ops = defaultdict(int)
    for i in removed:
        removed_ops[nodes[i]["op"]] += 1
    proofs = dict(
        constants=crep,
        log_chain_ops=dict(chain_ops),
        tables=table_rep,
        error=err,
        sampled=samp,
        lookup_leaves={
            k: dict(
                key=v["key"],
                ccx=v["ccx"],
                qubits=v["qubits"],
                toffoli_depth=v["check"]["toffoli_depth"],
            )
            for k, v in lookups.items()
        },
        wallace_cmul=cm_check,
    )
    meta = dict(
        lever=1,
        method="base-2 exponential, 1/ln2 folded into the log-price constants",
        proofs=proofs,
    )
    new_target = dict(
        target,
        nodes=new_nodes,
        inputs=[n["out"][0] for n in inputs],
        outputs={k: r_(v) for k, v in target["outputs"].items()},
        tables=dict(target["tables"], **{k: v["rows"] for k, v in lookups.items()}),
        oracle_cost_lever1=dict(meta, removed_ops=removed_ops),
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
        schema="oracle-cost-lever1-base2-v1",
        cap=cap,
        removed_ops=removed_ops,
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
                cap=cap,
                removed=removed_ops,
                fin_tof=fin["toffoli_depth"],
                it_tof=it["toffoli_depth"],
                it_ccx=it["ccx"],
                supply=supply,
                qubits=schedule["resources"]["logical_qubits"],
                batches=len(schedule["groups"]),
                window_m=res["window_m"],
            ),
            indent=1,
            default=int,
        )
    )


if __name__ == "__main__":
    main(*sys.argv[1:])
