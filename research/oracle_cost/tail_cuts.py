"""Tail cuts (branch oracle-cost, Dec 7): fold the end constants, the barrier as one AND of per-date
flags, top-bit
comparators against round constants, and the positive part merged into the barrier select.

Input: the carry-save step-5 directory (carry_save.py output). The tail of the B8x52 graph is
    Y = select(max_j basket_j < H, cmul_d(positive(cmul_a(A) - K)), 0)
with A the 416-term carry-save sum, a = 2643056798 (2^40 / 416 rounded), K = 100, d = 1067016148260
(discount
literal), H = 140, and max_j a six-level select/lt tournament over the 52 basket values. Options
(comma separated):

  fold     Y = select(flag, positive(A - n K), 0) with n = 416 (the csum constant absorbs n K,
  exact). The two
           constant multipliers and the sub leave the circuit; the scale d / n moves into the
           selector's constant:
           flag_sel = [sel_b' < c' Y] with c' / 2^b' = 211 d / (n 2^53 2^40) rounded (C11's selector
           is
           [sel_53 < 211 Y]). The selector parameters go in fold.json and are read by step5_selector
           from
           ORACLE_COST_SELECTOR="c,b,yb". Rounding c' is a literal error: relative rho = |c'/2^b' -
           t| / t, at most
           40 rho dollars on the payoff (the cap the A2a certificate uses for the discount literal).
           The two floors
           and the 1/416 literal error of the old cmuls are gone, so the old certificate terms stay
           as outward
           over-counts.
  barrier  max_j basket_j < H  ==  AND_j (basket_j < H). The tournament (51 lt + 51 select) becomes
  52 lt
           against H (the old leaf, same width proof) and one AND-tree leaf (IR op "allflags").
           Exact.
  topbit   every lt(x, C) whose constant C has k >= 4 trailing zeros: x < C  ==  floor(x / 2^k) < C
  / 2^k for any
           integer x, so a leaf comparing only bits k .. w-1 of both words is exact (no bias). Leaf
           "oracle-cost-topbit-lt-v1", contract {"signed_narrow_bits": w, "const_trailing_zeros":
           k}, proved on
           bound_graph and on the constant's value before storage.
  merge    select(f, g(positive(z)), 0) with g a constant multiply (or nothing) == select(f AND z >=
  0, g(z), 0):
           the positive leaf leaves the critical path; the AND-tree leaf takes z's sign bit as one
           more input.

  clip     min(max(x, lo), hi) with constants lo < hi (two compare/select pairs in series, each
  select fanning its
           flag out to 72 wires) becomes one IR op "clip" {"lo", "hi"} and one leaf: both flags by
           top-bit compares
           in parallel (the second on a copy of x's top bits), keep = [lo <= x < hi] by two CX, one
           fan-out of keep
           (and of each flag to the bits where its constant has a 1), one Toffoli layer out ^= x AND
           keep, CX of the
           flag copies into out, everything else undone. Exact. Contract {"clip_input_bits": w}: x
           proved in the
           signed w-bit interval, lo and hi multiples of 2^k for the compare widths used.

IR op "allflags", params {"flags": n, "nonneg": m}: out = 1 if args[0..n) are all nonzero and
args[n..n+m) are all
>= 0, else 0 (ir.evaluate; interval_bounds gives [0, 1]). Leaf: bit 0 of each flag, NOT bit 71 of
each nonneg
argument, binary Toffoli tree, CX into out bit 0, undo (step6_mbu measures it out).

Checks: graph equivalence by ir.evaluate on random inputs (every kept SSA value and Y equal; with
fold, the selector
probability of the new graph equals the old within one raw unit times c' plus rho, checked exactly
per sample);
each new leaf exact against its definition on random and edge words with dirty outputs, arguments
restored,
scratch clean, literal inverse restores.
Run: python -m research.oracle_cost.tail_cuts <carry_save_dir> <out_dir> <options> [cap] [n_check]
[n_eval]
"""

import hashlib
import heapq
import json
import random
import shutil
import sys
from collections import defaultdict
from fractions import Fraction
from pathlib import Path

import numpy as np

from research.oracle_cost import csum_ext as ir  # reads csum, clip and allflags; ir.py stays pinned
from research.controlled_source_completion.primitives import array_gates
from research.journal_sprint.reversible_fixed_point import Program
from research.limitation_program_20261001.constant_library import canonical
from research.oracle_cost.csum_ext import (
    bound_graph,
)  # reads csum, clip and allflags; interval_bounds.py stays pinned
from research.limitation_program_20261001.prove_range_input import signed_interval_bits
from research.oracle_cost import carry_save as CS  # noqa: N812
from research.oracle_cost import copy_leaves as CL  # noqa: N812
from research.oracle_cost import step4_narrow as S4  # noqa: N812
from research.oracle_cost.copy_charged import all_modes
from research.oracle_cost.ledger import leaf_toffoli_depth

W, F = 72, 40
MASK = (1 << W) - 1
TOPBIT = "oracle-cost-topbit-lt-v1"
ALLFLAGS = "oracle-cost-allflags-v1"
CLIP = "oracle-cost-clip-v1"
OPTIONS = ("fold", "barrier", "topbit", "merge", "clip", "fuse")
from research.oracle_cost.payoff_cap import (  # noqa: E402
    SELECTOR_COEF as SEL_C,
)  # selector constant the fold rescales (cap)

SEL_B = 53  # C11 U2 selector width: flag = [sel_53 < SEL_C Y]
MIN_K = 4


# ---------------------------------------------------------------- specs and validators


def topbit_spec(w, k):
    return dict(
        op="lt",
        width=W,
        fraction_bits=F,
        params={},
        lowering=TOPBIT,
        input_contract={"signed_narrow_bits": w, "const_trailing_zeros": k},
        domain=f"both operands in the signed {w}-bit interval; the second is a constant, a "
        f"multiple of 2^{k}",
        rule="x < c 2^k == floor(x / 2^k) < c: Brent-Kung signed compare of bits k .. w-1 only",
    )


def allflags_spec(params):
    return dict(
        op="allflags",
        width=W,
        fraction_bits=F,
        params=params,
        lowering=ALLFLAGS,
        input_contract={"flag_args": params["flags"]},
        domain="the first 'flags' arguments are 0 or 1",
        rule=(
            "AND of bit 0 of each flag and NOT bit 71 of each nonneg argument, binary Toffoli tree"
        ),
    )


def is_topbit_entry(e):
    s = e.get("spec")
    return e.get("op") == "lt" and isinstance(s, dict) and s.get("lowering") == TOPBIT


def is_allflags_entry(e):
    s = e.get("spec")
    return e.get("op") == "allflags" and isinstance(s, dict) and s.get("lowering") == ALLFLAGS


def validate_topbit(node, entry, bounds, values):
    c = entry.get("input_contract")
    if (
        not isinstance(c, dict)
        or set(c) != {"signed_narrow_bits", "const_trailing_zeros"}
        or node["op"] != "lt"
    ):
        raise ValueError("unsupported top-bit contract")
    w, k = c["signed_narrow_bits"], c["const_trailing_zeros"]
    if not (type(w) is int and type(k) is int and 1 <= k and k + 2 <= w < W):
        raise ValueError("invalid top-bit leaf")
    exp = topbit_spec(w, k)
    if canonical(entry.get("spec")) != canonical(exp) or entry.get("key") != S4.spec_key(exp):
        raise ValueError("top-bit leaf specification/key mismatch")
    const = values.get(node["args"][1])
    if const is None or CS.signed72(const) % (1 << k):
        raise ValueError("top-bit leaf: second argument is not a constant multiple of 2^k")
    need = S4.proved_bits(node, bounds)
    if need > w:
        raise ValueError(f"top-bit contract not proved: needs {need} > {w} bits")
    return need


def validate_allflags(node, entry, bounds):
    c = entry.get("input_contract")
    if (
        node["op"] != "allflags"
        or not isinstance(c, dict)
        or c != {"flag_args": node["params"]["flags"]}
    ):
        raise ValueError("unsupported allflags contract")
    exp = allflags_spec(node["params"])
    if canonical(entry.get("spec")) != canonical(exp) or entry.get("key") != S4.spec_key(exp):
        raise ValueError("allflags leaf specification/key mismatch")
    for a in node["args"][: node["params"]["flags"]]:
        lo, hi = bounds[a]
        if not (0 <= lo and hi <= 1):
            raise ValueError("allflags: a flag argument is not proved to be 0 or 1")
    return 1


def clip_spec(params, w):
    return dict(
        op="clip",
        width=W,
        fraction_bits=F,
        params=params,
        lowering=CLIP,
        input_contract={"clip_input_bits": w},
        domain=f"x in the signed {w}-bit interval; lo < hi constants",
        rule="parallel top-bit compares, one fan-out of keep = [lo <= x < hi], out = x AND keep "
        "XOR flag*const",
    )


def is_clip_entry(e):
    s = e.get("spec")
    return e.get("op") == "clip" and isinstance(s, dict) and s.get("lowering") == CLIP


def validate_clip(node, entry, bounds):
    c = entry.get("input_contract")
    if node["op"] != "clip" or not isinstance(c, dict) or set(c) != {"clip_input_bits"}:
        raise ValueError("unsupported clip contract")
    w = c["clip_input_bits"]
    exp = clip_spec(node["params"], w)
    if (
        canonical(entry.get("spec")) != canonical(exp)
        or entry.get("key") != S4.spec_key(exp)
        or entry.get("params") != node["params"]
    ):
        raise ValueError("clip leaf specification/key mismatch")
    lo, hi = node["params"]["lo"], node["params"]["hi"]
    if not (-(1 << (w - 1)) <= lo < hi < 1 << (w - 1)):
        raise ValueError("clip constants out of order or out of range")
    lo_x, hi_x = bounds[node["args"][0]]
    if not (-(1 << (w - 1)) <= lo_x <= hi_x < 1 << (w - 1)):
        raise ValueError(f"clip contract not proved: input not in signed {w} bits")
    return w


def const_values(target):
    return {nd["out"][0]: nd["params"]["value"] for nd in target["nodes"] if nd["op"] == "const"}


# ---------------------------------------------------------------- leaves


def build_topbit_lt(w, k):
    """out[0] ^= signed_w(a) >> k < signed_w(b) >> k on 72-wire registers (bits k .. w-1 read)."""
    inner, (ia, ib), (io,) = CL.build_prefix_lt_ip(w - k)
    program = Program(compact=True)
    a, b, out = (program.register(W) for _ in range(3))
    remap = {}
    for src, dst in zip(
        list(ia) + list(ib) + list(io), list(a[k:w]) + list(b[k:w]) + list(out[: w - k])
    ):
        remap[src] = dst
    extra = inner.qubits - 3 * (w - k)
    scratch = program.register(extra) if extra else []
    rest = [q for q in range(inner.qubits) if q not in remap]
    assert len(rest) == extra
    remap.update(zip(rest, scratch))
    for g in inner.gates:
        program.gate(*[remap[q] for q in g])
    return program, [a, b], [out]


def _embed(program, inner, remap):
    """Append inner's gates to program; wires not in remap get fresh scratch."""
    rest = [q for q in range(inner.qubits) if q not in remap]
    if rest:
        remap = {**remap, **dict(zip(rest, program.register(len(rest))))}
    for g in inner.gates:
        program.gate(*[remap[q] for q in g])


def _const_lt(program, xs, const, flag):
    """flag ^= [signed(xs) < const] (const a signed int of len(xs) bits); xs restored."""
    n = len(xs)
    inner, (ia, ib), (io,) = CL.build_prefix_lt_ip(n)
    lit = program.register(n)
    remap = {**dict(zip(ia, xs)), **dict(zip(ib, lit)), io[0]: flag}
    ones = [lit[j] for j in range(n) if (const >> j) & 1]
    for q in ones:
        program.gate(q)
    _embed(program, inner, remap)
    for q in ones:
        program.gate(q)


def _fan(program, src, n):
    """n fresh copies of src as a binary CX tree (copy_charged prices it by model)."""
    copies = [src]
    fresh = list(program.register(n - 1)) if n > 1 else []
    while len(copies) < n:
        nxt = []
        for c in copies:
            if fresh and len(copies) + len(nxt) < n:
                t = fresh.pop()
                program.gate(c, t)
                nxt.append(t)
        copies += nxt
    return copies[:n]


def compare_shift(c, w):
    k = (c & -c).bit_length() - 1 if c else w
    return min(k, w - 2)


def build_clip(w, lo, hi):
    """out ^= min(max(x, lo), hi) for x in the signed w-bit interval, lo < hi constants."""
    k_lo, k_hi = compare_shift(lo, w), compare_shift(hi, w)
    program = Program(compact=True)
    x, out = program.register(W), program.register(W)
    f_lo, n_hi, keep, f_hi = program.register(4)
    start = len(program.gates)
    xs_hi = list(
        program.register(w - k_hi)
    )  # a copy of x's top bits for the second compare (runs in parallel)
    for src, dst in zip(x[k_hi:w], xs_hi):
        program.gate(src, dst)
    _const_lt(program, list(x[k_lo:w]), lo >> k_lo, f_lo)
    _const_lt(program, xs_hi, hi >> k_hi, n_hi)
    program.gate(
        n_hi, keep
    )  # keep = [x < hi] AND NOT [x < lo] = n_hi XOR f_lo (x < lo implies x < hi)
    program.gate(f_lo, keep)
    program.gate(n_hi, f_hi)
    program.gate(f_hi)
    keeps = _fan(program, keep, W)
    lo_bits = [j for j in range(W) if (lo >> j) & 1]
    hi_bits = [j for j in range(W) if (hi >> j) & 1]
    los = _fan(program, f_lo, len(lo_bits)) if lo_bits else []
    his = _fan(program, f_hi, len(hi_bits)) if hi_bits else []
    end = len(program.gates)
    for j in range(W):
        program.gate(x[j], keeps[j], out[j])
    for j, q in zip(lo_bits, los):
        program.gate(q, out[j])
    for j, q in zip(hi_bits, his):
        program.gate(q, out[j])
    program.undo(start, end)
    return program, [x], [out]


def check_clip(w, lo, hi, n, seed):
    p, args, outs = build_clip(w, lo, hi)
    r = random.Random(seed)
    a, b = -(1 << (w - 1)), (1 << (w - 1)) - 1
    xs = [a, b, 0, -1, 1, lo - 1, lo, lo + 1, hi - 1, hi, hi + 1, (lo + hi) // 2]
    xs += [r.randint(a, b) for _ in range(n)] + [r.randint(lo - 99, lo + 99) for _ in range(n)]
    xs += [r.randint(hi - 99, hi + 99) for _ in range(n)] + [r.randint(lo, hi) for _ in range(n)]
    rows = [[x & MASK] for x in xs if a <= x <= b]
    return _check(p, args, outs, lambda ws: [min(max(S4.signed(ws[0]), lo), hi) & MASK], rows, seed)


def build_allflags(n, m):
    program = Program(compact=True)
    args = [program.register(W) for _ in range(n + m)]
    out = program.register(W)
    start = len(program.gates)
    for j in range(n, n + m):
        program.gate(args[j][W - 1])
    level = [args[i][0] for i in range(n)] + [args[j][W - 1] for j in range(n, n + m)]
    while len(level) > 1:
        nxt = []
        for i in range(0, len(level) - 1, 2):
            t = program.register(1)[0]
            program.gate(level[i], level[i + 1], t)
            nxt.append(t)
        if len(level) % 2:
            nxt.append(level[-1])
        level = nxt
    end = len(program.gates)
    program.gate(level[0], out[0])
    program.undo(start, end)
    return program, args, [out]


def _check(p, args, outs, fn, rows, seed):
    gates = array_gates(p)
    r = random.Random(seed)
    for i, words in enumerate(rows):
        inits = [[0, MASK, r.getrandbits(W)][(i + j) % 3] for j in range(len(outs))]
        want = [init ^ v for init, v in zip(inits, fn(words))]
        got_args, got, dirty, back = CS._run(gates, p.qubits, args, outs, words, inits)
        if got != want or got_args != words or dirty or not back:
            return dict(
                ok=False, case=i, words=[hex(x) for x in words], dirty=dirty, back=back
            ), gates
    io = sorted({q for reg in list(args) + list(outs) for q in reg})
    return dict(
        ok=True,
        cases=len(rows),
        qubits=int(p.qubits),
        ccx=int((gates[:, 0] == 3).sum()),
        toffoli_depth=leaf_toffoli_depth(gates, p.qubits),
        copy_priced_depth=all_modes(gates, p.qubits, io),
        gate_sha256=hashlib.sha256(gates.tobytes()).hexdigest(),
    ), gates


def check_topbit(w, k, consts, n, seed):
    p, args, outs = build_topbit_lt(w, k)
    r = random.Random(seed)
    lo, hi = -(1 << (w - 1)), (1 << (w - 1)) - 1
    rows = []
    for c in (
        consts
    ):  # every constant this leaf serves, against edge words, random words and the band near c
        xs = [lo, hi, 0, -1, 1, c - 1, c, c + 1, c - (1 << k), c + (1 << k) - 1]
        xs += [r.randint(lo, hi) for _ in range(n)] + [
            c + r.randint(-(1 << (k + 1)), 1 << (k + 1)) for _ in range(n)
        ]
        rows += [[x & MASK, c & MASK] for x in xs if lo <= x <= hi]
    return _check(p, args, outs, lambda ws: [int(S4.signed(ws[0]) < S4.signed(ws[1]))], rows, seed)


def check_allflags(n, m, cases, seed):
    p, args, outs = build_allflags(n, m)
    r = random.Random(seed)
    rows = [[1] * n + [0] * m, [0] * n + [MASK] * m]
    for _ in range(cases):
        flags = [1 if r.random() < 0.97 else 0 for _ in range(n)]
        signs = [r.getrandbits(W) & ((MASK >> 1) if r.random() < 0.9 else MASK) for _ in range(m)]
        rows.append(flags + signs)
    for i in range(n + m):  # every single input off
        row = [1] * n + [0] * m
        row[i] = 0 if i < n else (1 << (W - 1))
        rows.append(row)

    def fn(ws):
        return [int(all(x & 1 for x in ws[:n]) and all(S4.signed(x) >= 0 for x in ws[n:]))]

    return _check(p, args, outs, fn, rows, seed)


# ---------------------------------------------------------------- graph rewrite


class Graph:
    def __init__(self, target, source):
        self.nodes = [dict(nd) for nd in target["nodes"]]
        calls = iter(source["forward_calls"])
        self.call = {i: dict(next(calls)) for i, nd in enumerate(self.nodes) if nd["op"] != "input"}
        self.prod = {v: i for i, nd in enumerate(self.nodes) for v in nd["out"]}
        self.readers = defaultdict(set)
        for i, nd in enumerate(self.nodes):
            for a in nd["args"]:
                self.readers[a].add(i)
        self.outputs = dict(target["outputs"])
        self.next_value = max(self.prod) + 1
        self.removed = set()
        self.added = {}  # priority -> list of new nodes (with "leaf")

    def node(self, v):
        return self.nodes[self.prod[v]]

    def op(self, v):
        return self.node(v)["op"]

    def const(self, v):
        nd = self.node(v)
        return CS.signed72(nd["params"]["value"]) if nd["op"] == "const" else None

    def new_value(self):
        self.next_value += 1
        return self.next_value - 1

    def add(self, priority, op, args, params, leaf):
        v = self.new_value()
        self.added.setdefault(priority, []).append(
            dict(op=op, args=list(args), params=params, out=[v], leaf=leaf)
        )
        return v


def is_max(g, v):
    """v = select(lt(a, b), b, a): the maximum(a, b) pattern of ir.Graph.maximum."""
    nd = g.node(v)
    if nd["op"] != "select":
        return None
    f, x, y = nd["args"]
    fn = g.node(f)
    if fn["op"] != "lt" or fn["args"] != [y, x] or g.readers[f] != {g.prod[v]}:
        return None
    return y, x, f


def tournament(g, v):
    """Leaves and internal values of the max tree under v. An inner max is folded in only when its
    parent's select
    and compare are its only readers (so removing the tree removes every use of it)."""
    leaves, internal, stack = [], [], [(v, None)]
    while stack:
        u, parent = stack.pop()
        m = is_max(g, u)
        if m is None or (parent is not None and g.readers[u] != parent):
            leaves.append(u)
            continue
        internal += [u, m[2]]
        own = {g.prod[u], g.prod[m[2]]}
        stack += [(m[1], own), (m[0], own)]
    return leaves[::-1], internal


def rewrite(target, source, options, bounds):
    g = Graph(target, source)
    info = {}
    y = g.outputs["Y"]
    yn = g.node(y)
    assert yn["op"] == "select" and g.const(yn["args"][2]) == 0, "Y must be select(flag, payoff, 0)"
    flag, pay = yn["args"][0], yn["args"][1]
    fl = g.node(flag)
    assert fl["op"] == "lt" and g.const(fl["args"][1]) is not None, (
        "barrier flag must be lt(max, H)"
    )
    H = g.const(fl["args"][1])
    # payoff chain: [cmul_d] positive (sub (cmul_a csum, K))
    chain, u = [], pay
    while g.op(u) in ("cmul", "positive", "sub"):
        chain.append(u)
        u = g.node(u)["args"][0]
    ops = [g.op(c) for c in chain]
    assert ops == ["cmul", "positive", "sub", "cmul"], ops
    cm_d, pos, sub, cm_a = chain
    A = u
    an = g.node(A)
    assert an["op"] == "csum" and len(an["out"]) == 1 and g.readers[A] == {g.prod[cm_a]}
    K = g.const(g.node(sub)["args"][1])
    c_a, c_d = g.node(cm_a)["params"]["c"], g.node(cm_d)["params"]["c"]
    n = len(an["args"])
    assert abs(c_a * n - (1 << F)) < n, "the average constant must be 2^40 / n rounded"
    info.update(H=H, K=K, c_avg=c_a, c_disc=c_d, n=n, payoff_chain=ops)
    prio_y = g.prod[y]
    new_flag_args, nonneg, zval = [flag], [], None
    sel_leaf = g.call[g.prod[y]]["leaf"]

    if (
        "clip" in options
    ):  # min(max(x, lo), hi): s2 = select(lt(s1, hi), s1, hi), s1 = select(lt(x, lo), lo, x)
        n_clip = 0
        for i2, s2 in enumerate(g.nodes):
            if s2["op"] != "select" or i2 in g.removed:
                continue
            f2, a2, b2 = s2["args"]
            hi = g.const(b2)
            if (
                hi is None
                or g.op(f2) != "lt"
                or g.node(f2)["args"] != [a2, b2]
                or g.op(a2) != "select"
            ):
                continue
            s1 = g.node(a2)
            f1, a1, b1 = s1["args"]
            lo = g.const(a1)
            if lo is None or g.op(f1) != "lt" or g.node(f1)["args"] != [b1, a1] or not lo < hi:
                continue
            if (
                g.readers[a2] != {g.prod[f2], i2}
                or g.readers[f1] != {g.prod[a2]}
                or g.readers[f2] != {i2}
            ):
                continue
            g.nodes[i2] = dict(s2, op="clip", args=[b1], params=dict(lo=lo, hi=hi))
            g.call[i2]["leaf"] = None
            g.removed |= {g.prod[f2], g.prod[a2], g.prod[f1]}
            n_clip += 1
        info["clip"] = dict(clamps=n_clip)

    if "barrier" in options:
        top, internal = tournament(g, fl["args"][0])
        assert len(top) >= 2 and all(g.readers[t] for t in top)
        lt_leaf = g.call[g.prod[flag]]["leaf"]
        flags = [g.add(g.prod[t] + 0.5, "lt", [t, fl["args"][1]], {}, lt_leaf) for t in top]
        g.removed |= {g.prod[u] for u in internal} | {g.prod[flag]}
        new_flag_args = flags
        info["barrier"] = dict(dates=len(top), tournament_nodes_removed=len(internal))

    if "fold" in options:
        # A' = A - n K: the csum's constant absorbs it (same leaf shape, new constant)
        an["params"] = dict(an["params"], constants=[an["params"]["constants"][0] - n * K])
        g.call[g.prod[A]]["leaf"] = None
        g.removed |= {g.prod[cm_d], g.prod[sub], g.prod[cm_a]}
        pos_arg = A
        info["fold"] = dict(new_constant=an["params"]["constants"][0])
    else:
        pos_arg = sub

    if "merge" in options:
        g.removed.add(g.prod[pos])
        nonneg = [pos_arg]
        if "fold" in options:
            pay_new = A
        else:
            g.node(cm_d)["args"] = [sub]
            pay_new = cm_d
    else:
        if "fold" in options:
            g.node(pos)["args"] = [A]
            pay_new = pos
        else:
            pay_new = pay
    if "barrier" in options or "merge" in options:
        params = dict(flags=len(new_flag_args), nonneg=len(nonneg))
        fv = g.add(prio_y - 0.5, "allflags", new_flag_args + nonneg, params, None)
    else:
        fv = flag
    yn["args"] = [fv, pay_new, yn["args"][2]]
    zval = pos_arg
    if (
        "fuse" in options
    ):  # Y = select(AF, z, 0) leaves the graph; the iterate's phase oracle reads AF and z
        assert "merge" in options and "barrier" in options and "fold" in options, (
            "fuse needs fold, barrier, merge"
        )
        assert not g.readers[y], "Y is read inside the graph"
        g.removed.add(g.prod[y])
        g.outputs = {"Y": pay_new, "AF": fv}
        info["fuse"] = dict(
            select_removed=True, outputs=["Y = z (the select's payoff argument)", "AF"]
        )

    # constants read only by removed nodes
    still_read = {a for lst in g.added.values() for nd in lst for a in nd["args"]}
    for i, nd in enumerate(g.nodes):
        if (
            nd["op"] == "const"
            and nd["out"][0] not in still_read
            and g.readers[nd["out"][0]]
            and g.readers[nd["out"][0]] <= g.removed
        ):
            g.removed.add(i)

    # order: kept nodes by index, new nodes at their priority
    items = [(float(i), nd, g.call.get(i)) for i, nd in enumerate(g.nodes) if i not in g.removed]
    items += [
        (p, dict(nd), dict(leaf=nd.pop("leaf"), args=nd["args"], out=nd["out"]))
        for p, lst in g.added.items()
        for nd in lst
    ]
    items.sort(key=lambda t: t[0])
    prod = {v: k for k, (_, nd, _) in enumerate(items) for v in nd["out"]}
    preds = {k: {prod[a] for a in nd["args"]} for k, (_, nd, _) in enumerate(items)}
    succ = defaultdict(set)
    for k, ps in preds.items():
        for j in ps:
            succ[j].add(k)
    indeg = {k: len(ps) for k, ps in preds.items()}
    heap = [k for k, d in indeg.items() if d == 0]
    heapq.heapify(heap)
    order = []
    while heap:
        k = heapq.heappop(heap)
        order.append(k)
        for j in succ[k]:
            indeg[j] -= 1
            if not indeg[j]:
                heapq.heappush(heap, j)
    assert len(order) == len(items)
    ren = {}
    for k in order:
        for v in items[k][1]["out"]:
            ren[v] = len(ren)
    nodes, calls = [], []
    for k in order:
        _, nd, call = items[k]
        nd = dict(nd, args=[ren[a] for a in nd["args"]], out=[ren[v] for v in nd["out"]])
        nodes.append(nd)
        if nd["op"] == "input":
            continue
        c = dict(call, args=nd["args"], out=nd["out"])
        if "argument_copy_cx" not in c:
            c["argument_copy_cx"] = 2 * W * len(nd["args"])
        calls.append(c)
    new_target = dict(
        target,
        nodes=nodes,
        inputs=[nd["out"][0] for nd in nodes if nd["op"] == "input"],
        outputs={k: ren[v] for k, v in g.outputs.items()},
        oracle_cost_tail_cuts=dict(options=sorted(options), **{k: v for k, v in info.items()}),
    )
    changed = {A, g.node(pos)["out"][0], y} if "fold" in options else set()
    # the fold moves n K into A's constant
    if (
        "merge" in options
    ):  # the discount multiply now reads z itself (negative z only when the flag is 0)
        changed |= {g.node(cm_d)["out"][0], g.node(pos)["out"][0]}
    kept = {
        v: ren[v] for v in ren if v in g.prod and g.prod[v] not in g.removed and v not in changed
    }
    info["zval_new"] = ren[zval]
    info["A_new"] = ren[A]
    info["sel_leaf"] = sel_leaf
    return new_target, calls, kept, info


def selector_params(info, extra_bits):
    """c' / 2^b' ~ 211 d / (n 2^53 2^40) (old selector [sel_53 < 211 Y], Y = floor(d (A/n - K)) in
    Q40)."""
    t = Fraction(SEL_C * info["c_disc"], info["n"] * (1 << (SEL_B + F)))
    b = SEL_B + extra_bits
    c = round(t * (1 << b))
    rho = abs(Fraction(c, 1 << b) - t) / t
    return c, b, t, rho


def y_interval(target, bounds):
    """Interval of the selector's Y: the output itself, or with fuse the merged select's [0, max(0,
    hi z)] (when AF
    is 1, z >= 0; when AF is 0 the phase oracle ignores Y)."""
    lo, hi = bounds[target["outputs"]["Y"]]
    return (0, max(0, hi)) if "AF" in target["outputs"] else (lo, hi)


def best_selector(info, max_rho):
    best = None
    for extra in range(0, 80):
        c, b, t, rho = selector_params(info, extra)
        if rho <= max_rho:
            pc = bin(c).count("1")
            if best is None or pc < best[0]:
                best = (pc, c, b, rho)
    return best


def equivalent(old, new, kept, options, info, sel, n_eval, seed):
    r = random.Random(seed)
    inputs = [nd for nd in old["nodes"] if nd["op"] == "input"]
    worst = Fraction(0)
    equivalent.paying = 0
    for _ in range(n_eval):
        x = {nd["params"]["name"]: r.getrandbits(nd["params"]["bits"]) for nd in inputs}
        o1, v1 = ir.evaluate(old, x, trace=True)
        o2, v2 = ir.evaluate(new, x, trace=True)
        if any(v1[a] != v2[b] for a, b in kept.items()):
            return False, None
        y1, y2 = CS.signed72(v1[old["outputs"]["Y"]]), CS.signed72(v2[new["outputs"]["Y"]])
        if "AF" in new["outputs"]:  # fused: the select is the phase oracle's AND with AF
            y2 = y2 if v2[new["outputs"]["AF"]] & 1 else 0
        if "fold" not in options:
            if y1 != y2:
                return False, None
            continue
        c, b = sel
        p1, p2 = Fraction(SEL_C * y1, 1 << SEL_B), Fraction(c * y2, 1 << b)
        if y2 < 0:
            return False, None
        worst = max(worst, abs(p1 - p2))
        equivalent.paying += y2 > 0
    return True, worst


# ---------------------------------------------------------------- main


def main(step_dir, out, options, cap=10_000_000, n_check=60, n_eval=12, max_rho="1e-8"):
    sys.set_int_max_str_digits(0)
    step_dir, out, cap, n_check, n_eval = (
        Path(step_dir).resolve(),
        Path(out).resolve(),
        int(cap),
        int(n_check),
        int(n_eval),
    )
    options = set(o for o in options.split(",") if o)
    assert options and options <= set(OPTIONS), options
    out.mkdir(parents=True, exist_ok=False)
    target = json.loads((step_dir / "target.json").read_text())
    source = json.loads((step_dir / "source.json").read_text())
    mapping = json.loads((step_dir / "replacements.json").read_text())
    shutil.copytree(step_dir / "leaves", out / "leaves")
    leaves = out / "leaves"
    bounds, _ = bound_graph(target)
    new_target, calls, kept, info = rewrite(target, source, options, bounds)
    new_bounds, _ = bound_graph(new_target)
    values = const_values(new_target)
    report = dict(options=sorted(options), info={k: v for k, v in info.items() if k != "sel_leaf"})
    sel = None
    if "fold" in options:
        pc, c, b, rho = best_selector(info, Fraction(max_rho))
        yb = max(signed_interval_bits(*y_interval(new_target, new_bounds), W) - 1, 1)
        sel = (c, b)
        report["selector"] = dict(
            c=c,
            b=b,
            yb=yb,
            popcount=pc,
            rho=float(rho),
            rho_exact=[rho.numerator, rho.denominator],
            payoff_literal_error_dollars_upper=float(40 * rho),
            old=dict(c=SEL_C, b=SEL_B, yb=46),
            builder=__import__(
                "research.oracle_cost.step5_selector", fromlist=["x"]
            ).SELECTOR_BUILD,
            env=f"{c},{b},{yb}",
        )
        (out / "fold.json").write_text(json.dumps(report["selector"], indent=1) + "\n")
    ok, worst = equivalent(target, new_target, kept, options, info, sel, n_eval, 91)
    assert ok, "tail rewrite changed a value"
    report["equivalence"] = dict(
        samples=n_eval,
        kept_values=len(kept),
        paying_samples=equivalent.paying,
        fold_max_probability_gap=float(worst) if worst is not None else None,
        fold_max_payoff_gap_dollars=float(worst * (1 << SEL_B) / SEL_C / (1 << F))
        if worst is not None
        else None,
    )
    nodes = [nd for nd in new_target["nodes"] if nd["op"] != "input"]
    built, checks = {}, {}
    for nd, call in zip(nodes, calls):
        if nd["op"] == "csum" and call["leaf"] is None:
            w = CS.proved_bits(nd, new_bounds)
            spec = CS.csum_spec(nd["params"], w)
            key = S4.spec_key(spec)
            if key not in built:
                rep, objs = CS.check_csum(
                    len(nd["args"]), nd["params"]["terms"], nd["params"]["constants"], w, n_check, 5
                )
                assert rep["ok"], rep
                p, args, outs, gates = objs
                S4._save(
                    leaves,
                    key,
                    "csum",
                    nd["params"],
                    p,
                    args,
                    outs,
                    gates,
                    spec=spec,
                    input_contract=spec["input_contract"],
                    oracle_cost_check=rep,
                )
                built[key], checks[key] = True, dict(kind="csum", **rep)
            call["leaf"] = key
        elif nd["op"] == "clip":
            w = S4.proved_bits(nd, new_bounds)
            w = max(
                w,
                max(
                    signed_interval_bits(c, c, W) for c in (nd["params"]["lo"], nd["params"]["hi"])
                ),
            )
            spec = clip_spec(nd["params"], w)
            key = S4.spec_key(spec)
            if key not in built:
                p, args, outs = build_clip(w, nd["params"]["lo"], nd["params"]["hi"])
                rep, gates = check_clip(w, nd["params"]["lo"], nd["params"]["hi"], n_check, 13)
                assert rep["ok"], rep
                S4._save(
                    leaves,
                    key,
                    "clip",
                    nd["params"],
                    p,
                    args,
                    outs,
                    gates,
                    spec=spec,
                    input_contract=spec["input_contract"],
                    oracle_cost_check=rep,
                )
                built[key], checks[key] = True, dict(kind="clip", w=w, **rep)
            validate_clip(nd, json.loads((leaves / f"{key}.json").read_text()), new_bounds)
            call["leaf"] = key
        elif nd["op"] == "allflags":
            spec = allflags_spec(nd["params"])
            key = S4.spec_key(spec)
            if key not in built:
                n, m = nd["params"]["flags"], nd["params"]["nonneg"]
                p, args, outs = build_allflags(n, m)
                rep, gates = check_allflags(n, m, max(n_check, 200), 7)
                assert rep["ok"], rep
                S4._save(
                    leaves,
                    key,
                    "allflags",
                    nd["params"],
                    p,
                    args,
                    outs,
                    gates,
                    spec=spec,
                    input_contract=spec["input_contract"],
                    oracle_cost_check=rep,
                )
                built[key], checks[key] = True, dict(kind="allflags", **rep)
            validate_allflags(nd, json.loads((leaves / f"{key}.json").read_text()), new_bounds)
            call["leaf"] = key
    if "topbit" in options:
        groups = defaultdict(list)
        for i, (nd, call) in enumerate(zip(nodes, calls)):
            if nd["op"] != "lt" or nd["args"][1] not in values:
                continue
            c = CS.signed72(values[nd["args"][1]])
            k = (c & -c).bit_length() - 1 if c else W
            w = S4.proved_bits(nd, new_bounds)
            k = min(k, w - 2)
            if k < MIN_K:
                continue
            groups[(w, k)].append((i, c))
        report["topbit"] = []
        for (w, k), sites in sorted(groups.items()):
            spec = topbit_spec(w, k)
            key = S4.spec_key(spec)
            consts = sorted({c for _, c in sites})
            p, args, outs = build_topbit_lt(w, k)
            rep, gates = check_topbit(w, k, consts, n_check, 11)
            assert rep["ok"], rep
            S4._save(
                leaves,
                key,
                "lt",
                {},
                p,
                args,
                outs,
                gates,
                spec=spec,
                input_contract=spec["input_contract"],
                oracle_cost_check=rep,
            )
            entry = json.loads((leaves / f"{key}.json").read_text())
            old_keys = sorted({calls[i]["leaf"] for i, _ in sites})
            for i, _ in sites:
                validate_topbit(nodes[i], entry, new_bounds, values)
                calls[i]["leaf"] = key
            checks[key] = dict(
                kind="topbit",
                w=w,
                k=k,
                constants=[str(c) for c in consts],
                calls=len(sites),
                replaced=old_keys,
                **rep,
            )
            report["topbit"].append(
                dict(
                    w=w,
                    k=k,
                    calls=len(sites),
                    constants_q40=[c / 2**F for c in consts],
                    compare_bits=w - k,
                    toffoli_depth=rep["toffoli_depth"],
                    copy_priced=rep["copy_priced_depth"][0],
                )
            )
    for k, v in checks.items():
        print(
            json.dumps({k: {x: y for x, y in v.items() if x not in ("gate_sha256",)}}, default=str),
            flush=True,
        )
    keys = sorted({c["leaf"] for c in calls})
    assert all(keys)
    inputs = [nd for nd in new_target["nodes"] if nd["op"] == "input"]
    new_source = dict(
        source,
        values=sum(len(nd["out"]) for nd in new_target["nodes"]),
        inputs=inputs,
        outputs=new_target["outputs"],
        forward_calls=calls,
        library=str(leaves),
        library_workspace_relative=str(leaves),
        library_keys=keys,
    )
    (out / "target.json").write_text(json.dumps(new_target))
    (out / "source.json").write_text(json.dumps(new_source))
    (out / "replacements.json").write_text(json.dumps(mapping, indent=1))
    (out / "tail_checks.json").write_text(json.dumps(checks, indent=1, default=str))
    report["calls"] = dict(before=len(source["forward_calls"]), after=len(calls))
    (out / "tail_cuts.json").write_text(json.dumps(report, indent=1, default=str) + "\n")
    print(json.dumps(report, indent=1, default=str))
    # schedule (same as carry_save): validators prove every contract on the new graph
    from research.oracle_cost import step5_schedule as S5S  # noqa: N812
    from research.oracle_cost.step5_assign import fanout_validators

    with fanout_validators(mapping, leaves) as V7:
        S5S.V7 = V7
        schedule, _ = S5S.make_schedule(new_target, new_source, cap, 0)
    (out / "schedule_capped.json").write_text(json.dumps(schedule))
    # step 5 summary in step5_assign's format (step6_assemble reproduces it), selector as the fold
    # chose it
    from research.claim_debts_20261022.c11 import iterate_compile as C  # noqa: N812
    from research.oracle_cost.step2_integrate import window_m
    from research.oracle_cost.step2_reflection import make_tree_reflection
    from research.oracle_cost.step5_selector import build_csa_selector, rows
    import research.oracle_cost.step5_selector as SEL  # noqa: N812

    C.make_reflection = make_tree_reflection
    fin, _, _ = C.financial(new_source, new_target, schedule)
    c, b, yb = (
        (report["selector"]["c"], report["selector"]["b"], report["selector"]["yb"])
        if sel
        else (SEL.COEF, SEL.B, SEL.YB)
    )
    assert (c, b, yb) == (SEL.COEF, SEL.B, SEL.YB), (
        f"run with ORACLE_COST_SELECTOR={c},{b},{yb} so every later step builds the same selector"
    )
    p, regs = build_csa_selector(W, yb, c, b)
    # the folded selector on edge and random cases (flag = [sel < c Y], every other wire restored)
    if sel:
        r = random.Random(17)
        ys = [0, 1, (1 << yb) - 1, (1 << yb) - 2] + [r.randrange(1 << yb) for _ in range(150)]
        fails = cases = 0
        for yv in ys:
            for sv in {
                0,
                1,
                (1 << b) - 1,
                max(c * yv - 1, 0) % (1 << b),
                (c * yv) % (1 << b),
                min(c * yv, (1 << b) - 1),
            } | {r.randrange(1 << b) for _ in range(6)}:
                cases += 1
                fails += not SEL.check(p, regs, yv, sv, c)
        assert not fails, fails
        report["selector"]["check"] = dict(cases=cases, failures=fails, qubits=p.qubits)
        (out / "tail_cuts.json").write_text(json.dumps(report, indent=1, default=str) + "\n")
    n_rand = sum(nd["params"]["bits"] for nd in inputs) + b
    it, parts = C.compose(fin, np.asarray(rows(p), dtype=np.int32), p.qubits, n_rand)
    supply = 4 * it["ccx"] / 1e5
    res = dict(
        schema="oracle-cost-step5-assign-v1",
        mode="tail-cuts",
        options=sorted(options),
        margin=0,
        cap=cap,
        passes=0,
        swaps={},
        candidates=0,
        checks=checks,
        selector=dict(c=c, b=b, yb=yb),
        critical_path_forward=schedule["critical_path_forward_toffoli_depth"],
        batches=len(schedule["groups"]),
        logical_qubits=schedule["resources"]["logical_qubits"],
        financial=fin,
        iterate=it,
        selector_toffoli_depth=parts["selector_toffoli_depth"],
        supply_depth=supply,
        window_m_depth_only=window_m(it["toffoli_depth"]),
        window_m=window_m(max(it["toffoli_depth"], supply)),
        base=str(step_dir),
    )
    (out / "step5_assign.json").write_text(
        json.dumps(res, indent=1, sort_keys=True, default=str) + "\n"
    )
    print(
        json.dumps(
            dict(
                batches=len(schedule["groups"]),
                logical_qubits=schedule["resources"]["logical_qubits"],
                critical_path_forward=schedule["critical_path_forward_toffoli_depth"],
                fin_tof=fin["toffoli_depth"],
                it_tof=it["toffoli_depth"],
                window_m=res["window_m"],
            ),
            default=str,
        )
    )


def selector_env(step_dir, options, max_rho="1e-8"):
    """Print the ORACLE_COST_SELECTOR value a fold run will choose (the later steps must run with it
    set)."""
    step_dir = Path(step_dir).resolve()
    target = json.loads((step_dir / "target.json").read_text())
    source = json.loads((step_dir / "source.json").read_text())
    new_target, _, _, info = rewrite(
        target, source, set(options.split(",")), bound_graph(target)[0]
    )
    _, c, b, _ = best_selector(info, Fraction(max_rho))
    yb = max(signed_interval_bits(*y_interval(new_target, bound_graph(new_target)[0]), W) - 1, 1)
    print(f"{c},{b},{yb}")


if __name__ == "__main__":
    if sys.argv[1] == "env":
        selector_env(*sys.argv[2:])
    else:
        main(*sys.argv[1:])
