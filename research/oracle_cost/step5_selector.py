"""Step 5, depth cut 1 (branch oracle-cost): a carry-save selector with the same flag as the U2
selector.

The U2 selector (c11/u2_wrapper.py) computes flag ^= [sel_b < c*Y] with four serial Cuccaro adds and
a Cuccaro
subtract, then undoes them: 1,008 Toffoli layers, paid twice per iterate (2,016 of 6,087).

This builder computes the same flag from the same registers:
  D = sum_i (Y << i for the set bits i of c) + (~sel zero-extended) = c*Y - sel - 1   (mod 2**n)
with n = max(b, y_bits + bitlen(c)) + 2, so D never wraps for any Y < 2**y_bits and any sel < 2**b,
and
flag ^= NOT sign(D) = [sel < c*Y]. The operands are reduced to two rows by 3:2 carry-save layers
(Dadda schedule; majority = (x^z)(y^z) ^ z, so one Toffoli layer per level), then the sign needs
only the carry into the top column,
computed by a binary (G, P) tree. Everything except the flag is undone, so the selector is clean, as
before.

Unlike the U2 comparator, it needs no support premise c*Y < 2**b; on that support the two flags are
equal, which
check() tests directly against the U2 builder.
Run: python -m research.oracle_cost.step5_selector <step4_narrow_dir> <out_dir>
"""

import json
import os
import random
import sys
import time
from pathlib import Path

import numpy as np

from research.claim_debts_20261022.c11 import iterate_compile as C  # noqa: N812
from research.claim_debts_20261022.c11.u2_wrapper import B, C as COEF_U2, W, YB, make_u2_selector
from research.oracle_cost.payoff_cap import SELECTOR_COEF as COEF  # production cap (payoff_cap.py)

# oracle_cost.tail_cuts fold: ORACLE_COST_SELECTOR="c,b,yb" replaces the selector constant, uniform
# width and Y width
# (flag = [sel_b < c Y]); every pipeline module imports COEF, B, YB from here. Unset = C11's 211,
# 53, 46.
SELECTOR_OVERRIDE = os.environ.get("ORACLE_COST_SELECTOR")
if SELECTOR_OVERRIDE:
    COEF, B, YB = (int(x) for x in SELECTOR_OVERRIDE.split(","))
from research.journal_sprint.reversible_fixed_point import Program  # noqa: E402
from research.oracle_cost.ledger import leaf_toffoli_depth  # noqa: E402
from research.oracle_cost.step2_integrate import C11_OUT, window_m  # noqa: E402

LOWERING = "oracle-cost-csa-selector-v1"


def rows(p):
    return [(len(g), *g, *([0] * (3 - len(g)))) for g in p.gates]


# Which selector circuit every pipeline module builds (Dec 7 squeeze): "ip" =
# selector_ip.build_csa_selector_ip
# (in-place adders, the production choice), "fresh" = build_csa_selector_fresh below (the C11-era
# circuit, kept to
# reproduce the earlier results). Same flag map and registers either way; every result file records
# the builder.
SELECTOR_BUILD = os.environ.get("ORACLE_COST_SELECTOR_BUILD", "ip")
assert SELECTOR_BUILD in ("ip", "fresh"), SELECTOR_BUILD


def build_csa_selector(word_width, y_bits, c, b):
    """flag ^= [unsigned(uniform) < c*unsigned(value[:y_bits])]; every other wire restored (builder
    per
    SELECTOR_BUILD)."""
    if SELECTOR_BUILD == "fresh":
        return build_csa_selector_fresh(word_width, y_bits, c, b)
    from research.oracle_cost.selector_ip import build_csa_selector_ip

    return build_csa_selector_ip(word_width, y_bits, c, b)


def build_csa_selector_fresh(word_width, y_bits, c, b):
    """flag ^= [unsigned(uniform) < c*unsigned(value[:y_bits])]; every other wire restored."""
    if not (c >= 1 and b >= 1 and 1 <= y_bits <= word_width):
        raise ValueError("bad parameters")
    p = Program(compact=True)
    value, uniform = p.register(word_width), p.register(b)
    flag = p.register(1)[0]
    shifts = [i for i in range(c.bit_length()) if (c >> i) & 1]
    n = max(b, y_bits + c.bit_length()) + 2
    new = lambda: p.register(1)[0]  # noqa: E731
    start = len(p.gates)
    cols = [[] for _ in range(n)]
    for i in shifts:
        for j in range(y_bits):
            if i + j < n:
                cols[i + j].append(value[j])
    for j in range(n):  # ~sel, zero-extended to n bits before complementing
        w = new()
        if j < b:
            p.gate(uniform[j], w)
        p.gate(w)
        cols[j].append(w)
    seq = [
        2
    ]  # Dadda targets: 2, 3, 4, 6, ...; reduce to each target below the tallest column in turn
    while seq[-1] < max(map(len, cols)):
        seq.append(seq[-1] * 3 // 2)
    levels = 0
    for d in [t for t in reversed(seq) if t < max(map(len, cols))]:
        nxt, cin = [[] for _ in range(n)], 0
        for j, bits in enumerate(cols):
            excess = max(0, len(bits) + cin - d)
            full = min(len(bits) // 3, (excess + 1) // 2)
            half = 1 if excess - 2 * full > 0 and len(bits) - 3 * full >= 2 else 0
            k = 0
            for _ in range(full):
                x, y, z = bits[k : k + 3]
                k += 3
                s = new()
                for q in (x, y, z):
                    p.gate(q, s)
                nxt[j].append(s)
                if j + 1 < n:  # majority(x,y,z) = (x^z)(y^z) ^ z, one Toffoli layer
                    a, bb, t = new(), new(), new()
                    p.gate(x, a)
                    p.gate(z, a)
                    p.gate(y, bb)
                    p.gate(z, bb)
                    p.gate(z, t)  # before the Toffoli (they commute), so z's level is not raised
                    p.gate(a, bb, t)
                    nxt[j + 1].append(t)
            if half:
                x, y = bits[k : k + 2]
                k += 2
                s = new()
                p.gate(x, s)
                p.gate(y, s)
                nxt[j].append(s)
                if j + 1 < n:
                    t = new()
                    p.gate(x, y, t)
                    nxt[j + 1].append(t)
            nxt[j].extend(bits[k:])
            cin = full + half
        assert max(map(len, nxt)) <= d, (d, [len(x) for x in nxt])
        cols = nxt
        levels += 1
    # (G, P) per column below the top; None is the constant 0
    gp = []
    for bits in cols[: n - 1]:
        if not bits:
            gp.append((None, None))
        elif len(bits) == 1:
            gp.append((None, bits[0]))
        else:
            g, q = new(), new()
            p.gate(bits[0], q)
            p.gate(bits[1], q)
            p.gate(bits[0], bits[1], g)
            gp.append((g, q))
    tree = 0
    while len(gp) > 1:
        nxt = []
        for k in range(0, len(gp) - 1, 2):
            (g_lo, p_lo), (g_hi, p_hi) = gp[k], gp[k + 1]
            p_hi2 = p_hi
            if None not in (
                p_hi,
                g_lo,
                p_lo,
            ):  # a free CX copy, so the two Toffolis below share no wire
                p_hi2 = new()
                p.gate(p_hi, p_hi2)
            if p_hi is None or g_lo is None:
                g = g_hi
            else:
                g = new()
                if g_hi is not None:
                    p.gate(g_hi, g)
                p.gate(p_hi, g_lo, g)  # g_hi and p_hi*g_lo are never both 1, so XOR is OR
            if p_hi is None or p_lo is None:
                q = None
            else:
                q = new()
                p.gate(p_hi2, p_lo, q)
            nxt.append((g, q))
        if len(gp) % 2:
            nxt.append(gp[-1])
        gp = nxt
        tree += 1
    carry = gp[0][0]
    end = len(p.gates)
    for q in cols[n - 1] + ([carry] if carry is not None else []):
        p.gate(q, flag)  # flag ^= sign(D)
    p.gate(flag)  # flag ^= 1, so flag ^= NOT sign(D)
    p.undo(start, end)
    return p, dict(
        value=value,
        uniform=uniform,
        flag=flag,
        n=n,
        shifts=shifts,
        csa_levels=levels,
        tree_levels=tree,
    )


def basis(reg, v):
    return sum(((v >> i) & 1) << q for i, q in enumerate(reg))


def check(p, regs, y, sel, c):
    s0 = basis(regs["value"], y) | basis(regs["uniform"], sel)
    s1 = p.run(s0)
    return ((s1 >> regs["flag"]) & 1) == int(sel < c * y) and (s1 & ~(1 << regs["flag"])) == s0


def exhaustive(word_width, y_bits, c, b):
    p, regs = build_csa_selector(word_width, y_bits, c, b)
    n = 0
    for y in range(1 << y_bits):
        for sel in range(1 << b):
            if not check(p, regs, y, sel, c):
                return dict(
                    word_width=word_width,
                    y_bits=y_bits,
                    c=c,
                    b=b,
                    cases=n,
                    passed=False,
                    failing=[y, sel],
                )
            n += 1
    return dict(
        word_width=word_width, y_bits=y_bits, c=c, b=b, cases=n, passed=True, support_premise="none"
    )


def full_width(n_y=300, seed=2026120501):
    """Production circuit on edge and random cases, and flag-equal to the U2 selector where U2 is
    defined."""
    p, regs = build_csa_selector(W, YB, COEF_U2, B)
    pu, ru = make_u2_selector(W, YB, COEF_U2, B)
    rng = random.Random(seed)
    sup = ((1 << B) - 1) // COEF_U2
    ys = [0, 1, 2, sup, sup - 1, sup // 2, (1 << YB) - 1, (1 << YB) - 2] + [
        rng.randrange(1 << YB) for _ in range(n_y)
    ]
    cases = fails = same = compared = 0
    for y in ys:
        sels = {
            0,
            1,
            (1 << B) - 1,
            max(COEF_U2 * y - 1, 0) % (1 << B),
            (COEF_U2 * y) % (1 << B),
            min(COEF_U2 * y + 1, (1 << B) - 1),
        } | {rng.randrange(1 << B) for _ in range(8)}
        for sel in sels:
            cases += 1
            if not check(p, regs, y, sel, COEF_U2):
                fails += 1
            if COEF_U2 * y < 1 << B:  # U2's support premise
                compared += 1
                s0 = basis(ru["value"], y) | basis(ru["uniform"], sel)
                same += ((pu.run(s0) >> ru["flag"]) & 1) == (
                    (p.run(basis(regs["value"], y) | basis(regs["uniform"], sel)) >> regs["flag"])
                    & 1
                )
    return (
        p,
        regs,
        dict(cases=cases, failures=fails, u2_compared=compared, u2_equal=same, seed=seed),
    )


def main(step_dir, out_dir):
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=False)
    t0 = time.time()
    small = [
        exhaustive(6, 4, 3, 6),
        exhaustive(6, 4, 13, 8),
        exhaustive(7, 5, 11, 9),
        exhaustive(5, 3, 211, 11),
        exhaustive(6, 4, 5, 7),
        exhaustive(5, 3, 1, 3),
        exhaustive(6, 5, 211, 6),
    ]
    p, regs, full = full_width()
    gates = np.asarray(rows(p), dtype=np.int32)
    u2 = json.loads((C11_OUT / "u2_selector_gates.json").read_text())
    u2_gates = np.asarray(u2["gates"], dtype=np.int32)
    depth = dict(
        csa=int(leaf_toffoli_depth(gates, p.qubits)),
        u2=int(leaf_toffoli_depth(u2_gates, u2["qubits"])),
    )
    step_dir = Path(step_dir)
    base = json.loads((step_dir / "step4_narrow.json").read_text())
    target = json.loads((step_dir / "target.json").read_text())
    fin = base["financial"]
    from research.oracle_cost.step2_reflection import make_tree_reflection

    C.make_reflection = make_tree_reflection
    n_rand = sum(nd["params"]["bits"] for nd in target["nodes"] if nd["op"] == "input") + 53
    it_u2, parts_u2 = C.compose(fin, u2_gates, u2["qubits"], n_rand)
    assert it_u2["toffoli_depth"] == base["iterate"]["toffoli_depth"], (
        "baseline compose does not reproduce step 4"
    )
    it, parts = C.compose(fin, gates, p.qubits, n_rand)
    supply = 4 * it["ccx"] / 1e5
    scratch = p.qubits - W - B - 1
    res = dict(
        schema="oracle-cost-step5-selector-v1",
        lowering=LOWERING,
        base=str(step_dir),
        construction=dict(
            n=regs["n"],
            shifts=regs["shifts"],
            csa_levels=regs["csa_levels"],
            tree_levels=regs["tree_levels"],
            qubits=p.qubits,
            scratch=scratch,
            fits_private_bank=scratch <= 1516959,
            gates=len(gates),
        ),
        exhaustive_small=small,
        full_width=full,
        selector_toffoli_depth=depth,
        selector_cost=parts["selector"],
        u2_selector_cost=parts_u2["selector"],
        iterate=it,
        iterate_u2=it_u2,
        supply_depth=supply,
        window_m_depth_only=window_m(it["toffoli_depth"]),
        window_m=window_m(max(it["toffoli_depth"], supply)),
        window_m_u2=base["window_m"],
        seconds=round(time.time() - t0, 1),
    )
    (out / "step5_selector.json").write_text(
        json.dumps(res, indent=1, sort_keys=True, default=int) + "\n"
    )
    print(
        json.dumps(
            dict(
                small=[(s["c"], s["cases"], s["passed"]) for s in small],
                full=full,
                depth=depth,
                construction=res["construction"],
                it_tof=it["toffoli_depth"],
                it_ccx=it["ccx"],
                supply=supply,
                window_m=res["window_m"],
                m_u2=base["window_m"],
            ),
            indent=1,
            default=int,
        )
    )


if __name__ == "__main__":
    main(*sys.argv[1:])
