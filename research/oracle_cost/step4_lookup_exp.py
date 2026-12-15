"""Step 4 idea 4 (branch oracle-cost): bit-decomposed exponential from three small table lookups.

The reduced remainder r = x - k * LN2 (raw f40 word) is shifted to r' = r + 1 and split into 14 + 13
+ 13 bits,
r' = a * 2^26 + b * 2^13 + c. Then exp(r / 2^40) = exp(r' / 2^40 - 2^-40) is, exactly,
    A[a] * (1 + B[b] / 2^40) * (1 + C[c] / 2^40) / 2^40,
    A[a] = 2^40 exp(a 2^-14 - 2^-40),  B[b] = 2^40 (exp(b 2^-27) - 1),  C[c] = 2^40 (exp(c 2^-40) -
    1).
The circuit uses the tables rounded to nearest integers T1, E2, E3 and two floor products:
    v = T1 + floor(T1 * E2 / 2^40);  w = v + floor(v * E3 / 2^40);  p = w.
Every table entry is nonnegative, so the lookups need no sign handling. The rounded low table is the
identity,
round(C[c]) = c (checked exactly), so E3 is the low 13 bits of r' and costs no lookup.

Proofs written to the result (all exact or with stated mpmath margins):
  * range: for each of the 416 exponentials, the x interval from interval_bounds.bound_graph and the
    exact floor
    classes of k = floor(x * C / 2^80) give the exact r hull; r' must lie in [0, 2^40) (tables cover
    all of it);
  * error: a worst-case bound on |w - 2^40 exp(r / 2^40)| from the largest table rounding errors and
    the two
    floors, divided by the smallest exact value, gives the relative stock error alpha of this
    exponential stage;
  * a sampled comparison against mpmath exp on edge and random r;
  * each lookup leaf passes check_lookup (decoder, load and swap network exhaustive; end-to-end
    sampled).
Run: python -m research.oracle_cost.step4_lookup_exp <step3_dir> <out_dir> <cap>
"""

import hashlib
import json
import random
import sys

import numpy as np
from mpmath import mp, mpf, exp, nint

from research.limitation_program_20261001.checkpoint_circuit import _native_cost
from research.oracle_cost.csum_ext import bound_graph  # csum-aware; interval_bounds.py stays pinned
from research.oracle_cost.alias_leaf import LOWERING, build_select_swap_lookup
from research.oracle_cost.check_alias_leaf import check_lookup
from research.oracle_cost.step3_splice import spec_key
from research.oracle_cost.step4_exp_splice import KEYS as KEYS2
from research.oracle_cost.step4_exp_splice import LN2, splice

INV_LN2 = 1586259972792
CHUNKS = (
    ("exp_hi", 14, 26, 4),
    ("exp_mid", 13, 13, 4),
)  # looked-up chunks: name, bits, shift, s_bits
LO_BITS = (
    13  # C[c] rounds to c itself (checked), so the low chunk needs no lookup: e3 = bits(r', 0, 13)
)
KEYS = dict(add=KEYS2["add"], mul_72_40="3520265b073f6b788bf4", mul_72_24="e663637cc248176416ab")
F = 1 << 40


def exact_tables():
    mp.dps = 60
    A = [F * exp(mpf(a) / (1 << 14) - mpf(1) / F) for a in range(1 << 14)]
    B = [F * (exp(mpf(b) / (1 << 27)) - 1) for b in range(1 << 13)]
    Cc = [F * (exp(mpf(c) / F) - 1) for c in range(1 << 13)]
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


def evaluate_w(rp, tab):
    a, b, c = rp >> 26, (rp >> 13) & 8191, rp & 8191
    t1, e2, e3 = tab["exp_hi"][a], tab["exp_mid"][b], tab["exp_lo"][c]
    v = t1 + ((t1 * e2) >> 40)
    return v + ((v * e3) >> 40)


def r_hull(target):
    """Exact hull of r over every exponential, from the x interval and the floor classes of k."""
    nodes = target["nodes"]
    producer = {v: i for i, n in enumerate(nodes) for v in n["out"]}
    bounds, _ = bound_graph(target)
    lo_all, hi_all, per = None, None, []

    def node(v, op):
        n = nodes[producer[v]]
        assert n["op"] == op, (op, n)
        return n

    for n in nodes:
        if not (
            n["op"] == "sub"
            and nodes[producer[n["args"][1]]]["op"] == "cmul"
            and nodes[producer[n["args"][1]]]["params"]["c"] == LN2
        ):
            continue
        x = n["args"][0]
        m = node(n["args"][1], "cmul")
        b1 = node(m["args"][0], "bits")
        assert b1["params"] == dict(shift=-40, width=72, signed=False)
        b0 = node(b1["args"][0], "bits")
        assert b0["params"] == dict(shift=40, width=72, signed=True)
        cm = node(b0["args"][0], "cmul")
        assert cm["params"]["c"] == INV_LN2 and cm["args"][0] == x
        xlo, xhi = bounds[x]
        k_of = lambda v: (v * INV_LN2) >> 80  # noqa: E731
        rlo, rhi = None, None
        for k in range(k_of(xlo), k_of(xhi) + 1):
            a = max(xlo, -((-k << 80) // INV_LN2))
            b = min(xhi, -((-(k + 1) << 80) // INV_LN2) - 1)
            if a > b:
                continue
            assert k_of(a) == k == k_of(b)
            assert a == xlo or k_of(a - 1) == k - 1
            assert b == xhi or k_of(b + 1) == k + 1
            rlo = a - k * LN2 if rlo is None else min(rlo, a - k * LN2)
            rhi = b - k * LN2 if rhi is None else max(rhi, b - k * LN2)
        per.append((xlo, xhi, rlo, rhi))
        lo_all = rlo if lo_all is None else min(lo_all, rlo)
        hi_all = rhi if hi_all is None else max(hi_all, rhi)
    assert len(per) == 416
    return lo_all, hi_all, sorted(set(per))


def error_bound(exact, tab, r_lo, r_hi):
    mp.dps = 60
    a_max = (r_hi + 1) >> 26
    eps = {k: max(abs(v - i) for v, i in zip(exact[k], tab[k])) for k in exact}
    e2m = max(tab["exp_mid"]) / mpf(F)
    e3m = max(tab["exp_lo"]) / mpf(F)
    a_top = max(exact["exp_hi"][: a_max + 1])
    t1_top = max(tab["exp_hi"][: a_max + 1])
    dv = eps["exp_hi"] * (1 + e2m) + a_top * eps["exp_mid"] / F + 1
    v_top = t1_top * (1 + e2m)
    dw = dv * (1 + e3m) + v_top * eps["exp_lo"] / F + 1
    e_min = F * exp(mpf(r_lo) / F)
    alpha = dw / e_min * (1 + mpf(10) ** -20)
    return dict(
        a_max=a_max,
        abs_error_ulp_upper=float(dw),
        alpha_upper=float(alpha),
        alpha_upper_exact_text=mp.nstr(alpha, 30),
    )


def sampled(tab, r_lo, r_hi, n=200000, seed=7):
    mp.dps = 40
    rnd = random.Random(seed)
    pts = [r_lo, r_lo + 1, r_hi, r_hi - 1, 0, -1, (1 << 26) - 2, (1 << 13) - 2] + [
        rnd.randint(r_lo, r_hi) for _ in range(n)
    ]
    worst = mpf(0)
    for r in pts:
        if not r_lo <= r <= r_hi:
            continue
        want = F * exp(mpf(r) / F)
        worst = max(worst, abs((evaluate_w(r + 1, tab) - want) / want))
    return dict(points=len(pts), max_relative_error=float(worst))


def build_leaves(tab, leaves_dir):
    out = {}
    for name, q, _, s in CHUNKS:
        rows = [[v] for v in tab[name]]
        bits = max(tab[name]).bit_length()
        rep = check_lookup(rows, q, s, (bits,), 300)
        gates, qubits, args, outs, _ = build_select_swap_lookup(rows, q, s, (bits,))
        assert hashlib.sha256(gates.tobytes()).hexdigest() == rep["gate_sha256"]
        params = dict(table=name, bits=q)
        spec = dict(
            op="lookup", width=72, fraction_bits=40, params=params, table=rows, lowering=LOWERING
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
            table_bits=len(rows) * 72,
            oracle_cost_lowering=LOWERING,
            oracle_cost_check=dict(rep, s_bits=s, data_bits=bits),
        )
        (leaves_dir / f"{key}.json").write_text(json.dumps(entry))
        out[name] = dict(key=key, rows=rows, check=rep, ccx=int(cost["ccx"]), qubits=int(qubits))
    return out


def main(step_dir, out, cap):
    from pathlib import Path

    sys.set_int_max_str_digits(0)
    target = json.loads((Path(step_dir) / "target.json").read_text())
    r_lo, r_hi, per = r_hull(target)
    assert 0 <= r_lo + 1 and r_hi + 1 < F, (r_lo, r_hi)
    exact = exact_tables()
    tab, table_rep = rounded(exact)
    err = error_bound(exact, tab, r_lo, r_hi)
    samp = sampled(tab, r_lo, r_hi)
    assert samp["max_relative_error"] <= err["alpha_upper"], (samp, err)
    assert tab["exp_lo"] == list(range(1 << LO_BITS)), "low table is not the identity"
    proofs = dict(
        r_hull=[r_lo, r_hi], x_classes=len(per), tables=table_rep, error=err, sampled=samp
    )
    print(json.dumps(proofs, indent=1), flush=True)

    def prepare(ctx):
        for k in ("add", "mul_72_40", "mul_72_24"):
            assert KEYS[k] in ctx["used"], k
        leaves = build_leaves(tab, ctx["out"] / "leaves")
        one = ctx["const"](("e4l", "one"), 1)
        bk = {}
        for name, q, shift in [c[:3] for c in CHUNKS] + [("exp_lo", LO_BITS, 0)]:
            bp = dict(shift=shift, width=q, signed=False)
            bk[name] = (bp, ctx["lib"].get(dict(op="bits", args=[], params=bp, out=[]))[0])
        proofs["lookup_leaves"] = {
            k: dict(
                key=v["key"],
                ccx=v["ccx"],
                qubits=v["qubits"],
                toffoli_depth=v["check"]["toffoli_depth"],
            )
            for k, v in leaves.items()
        }
        return dict(leaves=leaves, one=one, bk=bk, tables={k: v["rows"] for k, v in leaves.items()})

    def build(st, emit, i, r, p):
        t = lambda *s: ("e4l", i, *s)  # noqa: E731
        emit("add", [r, st["one"]], {}, [t("rp")], KEYS["add"])
        word = {}
        for name, q, shift, _ in CHUNKS:
            bp, key = st["bk"][name]
            emit("bits", [t("rp")], bp, [t(name, "addr")], key)
            emit(
                "lookup",
                [t(name, "addr")],
                dict(table=name, bits=q),
                [t(name)],
                st["leaves"][name]["key"],
            )
            word[name] = t(name)
        bp, key = st["bk"]["exp_lo"]
        emit("bits", [t("rp")], bp, [t("exp_lo")], key)
        word["exp_lo"] = t("exp_lo")
        emit("mul", [word["exp_hi"], word["exp_mid"]], {}, [t("m1")], KEYS["mul_72_40"])
        emit("add", [word["exp_hi"], t("m1")], {}, [t("v")], KEYS["add"])
        emit("mul", [t("v"), word["exp_lo"]], {}, [t("m2")], KEYS["mul_72_24"])
        emit("add", [t("v"), t("m2")], {}, [p], KEYS["add"])

    splice(
        step_dir,
        out,
        cap,
        prepare,
        build,
        dict(idea=4, method="three-lookup bit-decomposed exp", proofs=proofs),
    )


if __name__ == "__main__":
    main(*sys.argv[1:])
