"""Leaf circuits for the C3 + S1 + E3 + A1 combination (branch oracle-cost, Dec 11; combo_cuts.py
wires them into the graph).

Every builder returns (program, args, outs) in the journal_sprint Program form (compute, copy out
with CX, undo), the same form as copy_leaves' in-place builders, so step6_mbu measures the undo out.

  cmul_rows(c)      C3: constant multiply out = floor(x c / 2^40) with no final adder. The partial
                    terms of signed_constant_partial_terms (the builder copy_leaves uses for the
                    locked cmul leaves) are reduced by copy_leaves.wallace_reduce_ip to two rows;
                    columns >= 40 are copied out as rows r0, r1 (72 bits each). Low columns keep at
                    most 2 bits each after the reduction, so their sum L < 2^41 and
                        r0 + r1 = floor(x c / 2^40) - e(x)  (mod 2^72),  e(x) = floor(L / 2^40) in
                        {0, 1}.
  onehot()          S1 decode: flags = 1 << ((k mod 32) XOR 16), i.e. 1 << (k + 16) for k in
                    [-16, 15]. Bits 0..3 of k decode in two 2-bit decoders, bit 4 picks the half
                    (inverted, which is the + 16), two layers of AND with fanned copies.
  onehot_shift()    S1 shift: out = XOR over v of [flag_v] (p << v >> 16) restricted to the 41
                    data bits of p, for v = 0 .. 28; with a one-hot flag word and 0 <= p < 2^41
                    this is floor(p 2^(v - 16)) = shift(p, k). One Toffoli layer on fanned copies.
  madd()            E3: out = A0 + floor(A1 b / 2^13), A0 < 2^41, A1 < 2^28, b < 2^13 unsigned.
                    Partial products of A1 x b and A0's bits at column 13 in one Wallace tree,
                    Brent-Kung final add (copy_leaves.prefix_pairs_ip), exact.
  avg_rows(n, w)    A1: the average sum without its final add. Each argument's low w bits with
                    bit w - 1 flipped (x + 2^(w-1), in [0, 2^w) when x is a signed w-bit value) go
                    into one Wallace tree, which leaves two unsigned rows S, C with
                        S + C = sum_i (x_i + 2^(w-1))  exactly (no wrap below 2^72).
                    The constant of the old csum is not added; the fused selector subtracts it.

simulate() runs a plain gate list on basis words (numba run_gates); the graph semantics of the two
row ops (combo_cuts.evaluate) are defined by these exact builders.
"""

import functools

import numpy as np

from research.controlled_source_completion.prefix_constant_multiplier import (
    signed_constant_partial_terms,
)
from research.controlled_source_completion.primitives import array_gates, run_gates
from research.journal_sprint.reversible_fixed_point import Program
from research.oracle_cost import copy_leaves as CL  # noqa: N812
from research.oracle_cost import lowdepth_leaves as LD  # noqa: N812

W, F = 72, 40
MASK = (1 << W) - 1
SHIFT_DATA_BITS = 41  # p < 2^41 (proved on bound_graph before storage)
SHIFT_VALUES = 29  # k + 16 in 0 .. 28 (clip output in [-16, 12])
SHIFT_DROP = 16
FLAG_BITS = 32


def cmul_rows(c, width=W, fb=F):
    terms, correction = signed_constant_partial_terms(
        width, fb, c, "signed-digit-prefix-carry-save"
    )
    n = width + fb
    p = Program(compact=True)
    x = p.register(width)
    o1, o2 = p.register(width), p.register(width)
    cols = [[] for _ in range(n)]
    start = len(p.gates)
    for index, column, negative in terms:
        v = p.register(1)[0]
        if negative:
            p.gate(v)
        p.gate(x[index], v)
        cols[column].append(v)
    for column in range(n):
        if (correction >> column) & 1:
            v = p.register(1)[0]
            p.gate(v)
            cols[column].append(v)
    cols = CL.wallace_reduce_ip(p, cols)
    assert max(map(len, cols)) <= 2
    end = len(p.gates)
    for k in range(width):
        col = cols[fb + k]
        if len(col) > 0:
            p.gate(col[0], o1[k])
        if len(col) > 1:
            p.gate(col[1], o2[k])
    p.undo(start, end)
    return p, [x], [o1, o2]


def _decode2(program, a, b, inv_b=False):
    """4 one-hot flags of (a, b) with one Toffoli; index = a + 2 b' with b' = b (or NOT b)."""
    f = program.register(4)
    f11 = f[3]
    program.gate(a, b, f11)  # a AND b
    program.gate(a, f[1])
    program.gate(f11, f[1])  # a AND NOT b
    program.gate(b, f[2])
    program.gate(f11, f[2])  # NOT a AND b
    program.gate(f[0])
    program.gate(a, f[0])
    program.gate(b, f[0])
    program.gate(f11, f[0])  # NOT a AND NOT b
    out = list(f)  # index a + 2 b
    if inv_b:
        out = [out[2], out[3], out[0], out[1]]
    return out


def _decode1(program, a, inv=False):
    f = program.register(2)
    program.gate(f[0])
    program.gate(a, f[0])  # NOT a
    program.gate(a, f[1])  # a
    return [f[1], f[0]] if inv else [f[0], f[1]]


def _combine(program, lo, hi):
    """flags[i + len(lo) j] = lo[i] AND hi[j]: one Toffoli layer on fanned copies."""
    out = [None] * (len(lo) * len(hi))
    lc = []
    for x in lo:
        c = program.register(len(hi))
        LD.fan_out(program, x, c)
        lc.append(c)
    hc = []
    for y in hi:
        c = program.register(len(lo))
        LD.fan_out(program, y, c)
        hc.append(c)
    for i in range(len(lo)):
        for j in range(len(hi)):
            w = program.register(1)[0]
            program.gate(lc[i][j], hc[j][i], w)
            out[i + len(lo) * j] = w
    return out


def onehot():
    p = Program(compact=True)
    k, out = p.register(W), p.register(FLAG_BITS)
    start = len(p.gates)
    f01 = _decode2(p, k[0], k[1])
    f23 = _decode2(p, k[2], k[3])
    f4 = _decode1(p, k[4], inv=True)  # (k mod 32) XOR 16: bit 4 inverted
    flags = _combine(p, _combine(p, f01, f23), f4)
    end = len(p.gates)
    for i, w in enumerate(flags):
        p.gate(w, out[i])
    p.undo(start, end)
    return p, [k], [out]


def onehot_shift(data_bits=SHIFT_DATA_BITS, values=SHIFT_VALUES, drop=SHIFT_DROP):
    p = Program(compact=True)
    data, flags, out = p.register(W), p.register(FLAG_BITS), p.register(W)
    start = len(p.gates)
    uses_v = {v: [] for v in range(values)}
    uses_s = {s: [] for s in range(data_bits)}
    for v in range(values):
        for s in range(data_bits):
            pos = s + v
            if pos >= drop and pos - drop < W:
                uses_v[v].append(s)
                uses_s[s].append(v)
    fc = {}
    for v in range(values):
        c = p.register(len(uses_v[v]))
        LD.fan_out(p, flags[v], c)
        fc[v] = dict(zip(uses_v[v], c))
    dc = {}
    for s in range(data_bits):
        c = p.register(len(uses_s[s]))
        LD.fan_out(p, data[s], c)
        dc[s] = dict(zip(uses_s[s], c))
    prods = []
    for v in range(values):
        for s in uses_v[v]:
            w = p.register(1)[0]
            p.gate(fc[v][s], dc[s][v], w)
            prods.append((w, s + v - drop))
    end = len(p.gates)
    for w, i in prods:
        p.gate(w, out[i])
    p.undo(start, end)
    return p, [data, flags], [out]


def madd(abits=28, bbits=13, frac=13, cbits=41):
    """out = C + floor(A B / 2^frac): args [C, A, B] (unsigned, C < 2^cbits, A < 2^abits,
    B < 2^bbits)."""
    p = Program(compact=True)
    c_reg, a, b = p.register(W), p.register(W), p.register(W)
    out = p.register(W)
    n = max(abits + bbits, cbits + frac) + 2
    start = len(p.gates)
    terms = [(i, j, i + j) for i in range(abits) for j in range(bbits)]
    users, copies = {}, []
    for i, j, _ in terms:
        pair = p.register(2)
        copies.append(pair)
        users.setdefault(a[i], []).append(pair[0])
        users.setdefault(b[j], []).append(pair[1])
    foldw = []
    for i in range(cbits):
        w_ = p.register(1)[0]
        users.setdefault(c_reg[i], []).append(w_)
        foldw.append((w_, i + frac))
    for src, wires in users.items():
        LD.fan_out(p, src, wires)
    cols = [[] for _ in range(n)]
    for (i, j, col), (ca, cb) in zip(terms, copies):
        v = p.register(1)[0]
        p.gate(ca, cb, v)
        cols[col].append(v)
    for w_, col in foldw:
        cols[col].append(w_)
    cols = CL.wallace_reduce_ip(p, cols)
    propagate, generate = [], []
    for k in range(n):
        vals = cols[k]
        if len(vals) == 2:
            lft, rgt = vals
            if k < n - 1:
                g = p.register(1)[0]
                p.gate(lft, rgt, g)
                generate.append(g)
            p.gate(lft, rgt)
            propagate.append(rgt)
        else:
            propagate.append(vals[0] if vals else p.register(1)[0])
            if k < n - 1:
                generate.append(p.register(1)[0])
    prefixes = CL.prefix_pairs_ip(p, list(zip(generate, propagate[: n - 1])))
    end = len(p.gates)
    for k in range(frac, n):
        if k - frac >= W:
            break
        p.gate(propagate[k], out[k - frac])
        if k:
            p.gate(prefixes[k - 1][0], out[k - frac])
    p.undo(start, end)
    return p, [c_reg, a, b], [out]


def avg_rows(n_args, w, nw=W):
    p = Program(compact=True)
    args = [p.register(W) for _ in range(n_args)]
    out_s, out_c = p.register(nw), p.register(nw)
    start = len(p.gates)
    cols = [[] for _ in range(nw)]
    for i in range(n_args):
        row = p.register(w)
        for k in range(w):
            p.gate(args[i][k], row[k])
            cols[k].append(row[k])
        p.gate(row[w - 1])  # + 2^(w-1)
    cols = CL.wallace_reduce_ip(p, cols)
    assert max(map(len, cols)) <= 2
    end = len(p.gates)
    for k, vals in enumerate(cols):
        if len(vals) > 0:
            p.gate(vals[0], out_s[k])
        if len(vals) > 1:
            p.gate(vals[1], out_c[k])
    p.undo(start, end)
    return p, args, [out_s, out_c]


# ---------------------------------------------------------------- reference simulation


@functools.lru_cache(maxsize=None)
def reference(kind, *params):
    """(gates int32 array, qubits, args, outs) of an exact builder, cached."""
    build = dict(cmul_rows=cmul_rows, avg_rows=avg_rows, onehot=onehot, madd=madd)[kind]
    p, args, outs = build(*params)
    g = np.asarray(array_gates(p), dtype=np.int32)
    return g, int(p.qubits), [list(map(int, a)) for a in args], [list(map(int, o)) for o in outs]


def simulate(kind, params, words):
    """Run the reference gate list on the basis state with args = words (raw 72-bit, low bits of
    each register); return the output register values."""
    g, qubits, args, outs = reference(kind, *params)
    bits = np.zeros(qubits, np.uint8)
    for reg, v in zip(args, words):
        v &= MASK
        for j, q in enumerate(reg):
            bits[q] = (v >> j) & 1
    run_gates(g, bits, False)
    return [sum(int(bits[q]) << j for j, q in enumerate(reg)) for reg in outs]


def fused_selector(nw, c, b, D):
    """A1 selector: flag ^= [u < c (S + C - D)] for unsigned nw-bit rows S, C and b-bit u, exact
    (two's complement in n = max(nw + bits(c) + 2, b + 2) bits). ~u in place plus the ones above b,
    the constant -c D, and c's shifted copies of S and C (fresh wires) in one Wallace tree; the top
    column's bits and the carry out of a (G, P) tree (selector_ip._compose) give the sign; every
    other wire is undone. Registers as step5_selector: value (S then C), uniform, flag."""
    from research.oracle_cost.selector_ip import _compose

    p = Program(compact=True)
    S, C, u = p.register(nw), p.register(nw), p.register(b)
    flag = p.register(1)[0]
    n = max(nw + c.bit_length() + 2, b + 2)
    start = len(p.gates)
    cols = [[] for _ in range(n)]
    for j in range(b):  # ~u in place
        p.gate(u[j])
        cols[j].append(u[j])
    K = (-c * D + ((1 << n) - (1 << b))) % (1 << n)  # -cD plus the ones above b
    for j in range(n):
        if (K >> j) & 1:
            q = p.register(1)[0]
            p.gate(q)
            cols[j].append(q)
    shifts = [i for i in range(c.bit_length()) if (c >> i) & 1]
    for reg in (S, C):
        for i in shifts:
            for j in range(nw):
                if i + j < n:
                    t = p.register(1)[0]
                    p.gate(reg[j], t)
                    cols[i + j].append(t)
    cols = CL.wallace_reduce_ip(p, cols)
    gp = []
    for vals in cols[: n - 1]:
        if not vals:
            gp.append((None, None))
        elif len(vals) == 1:
            gp.append((None, vals[0]))
        else:
            lft, rgt = vals
            g = p.register(1)[0]
            p.gate(lft, rgt, g)
            p.gate(lft, rgt)
            gp.append((g, rgt))
    while len(gp) > 1:
        nxt = [_compose(p, gp[k + 1], gp[k]) for k in range(0, len(gp) - 1, 2)]
        if len(gp) % 2:
            nxt.append(gp[-1])
        gp = nxt
    carry = gp[0][0]
    end = len(p.gates)
    for q in cols[n - 1] + ([carry] if carry is not None else []):
        p.gate(q, flag)
    p.gate(flag)
    p.undo(start, end)
    return p, dict(value=list(S) + list(C), uniform=list(u), flag=flag, S=list(S), C=list(C))
