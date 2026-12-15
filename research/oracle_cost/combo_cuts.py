"""The fully checked combination C3 + S1 + E3 + A1 built into the gate list (branch oracle-cost,
Dec 11; part-research/COMBINED.md option 2).

Input: the locked tail-cuts step-5 directory (tail_cuts.py with fold,barrier,topbit,merge,clip,fuse;
results/oracle_cost/m_lock/f300). Output: a step-5 directory of the same form (target, source,
leaves, replacements, schedule_capped, step5_assign.json) for step6_mbu, step6_assemble, unlookup,
copy_redesign and batch_overlap, plus combo_cuts.json (rewrite, proofs, checks).

Cuts (IR ops in combo_ext.py, leaves in combo_leaves.py):

  C3  drop the correlation multiply's final adder. Every cmul with one of the two correlation
      constants (52 common-factor calls read by 8 prefix sums each, 416 idiosyncratic calls read by
      one) becomes cmulrows {c}: two rows r0, r1 with r0 + r1 = floor(x c / 2^40) - e(x),
      e(x) in {0, 1}. Each prefix csum that read the product reads both rows (r1 placed right
      after r0 in every term list, so the nested prefix structure and the increment grouping of
      carry_save.build_csum are unchanged); those csum leaves are rebuilt. This moves the floor of
      each correlation product by at most one unit (two per increment): the bias check
      (lever_bias with the extra units) covers it.
  S1  one-hot shift with the flags decoded early. Each exp shift(p, k) becomes
      f = onehot(k), out = ohshift(p, f). k is the clipped log-price's integer part, ready long
      before p; the decode runs beside the lookups and the shift itself is one Toffoli layer. Exact
      for k in [-16, 12] and 0 <= p < 2^41 (proved on bound_graph by the validator).
  E3  linear second table. p = A + floor(A B / 2^40) with A = exp_hi[a], B = exp_mid[b] becomes
      p = A0[a] + floor(A1[a] b / 2^13) with one two-column table exp_hi2 = (A0, A1) on the same
      address a and the same b bits: the exp_mid lookup, the multiply and the add leave; one 28x13
      multiply-add leaf (madd) is left. A0 = round(A_exact c0), A1 = round(A_exact s 2^13) with
      the minimax line c0 + s b of 2^(b / 2^26) on b in [0, 8191]. Error: proved here exhaustively
      over every (a, b) (e3_proof below); the narrowed-exp bound alpha grows by about 4.5e-10.
  A1  carry-save average compare. The 416-term average sum z = sum p_i 2^k_i + K (the fold's
      constant) becomes avgrows {n, w}: rows S, C with S + C = sum_i (x_i + 2^(w-1)), so
      z = S + C - D with D = n 2^(w-1) - K. The graph outputs S, C and the barrier AND without the
      nonneg(z) argument; the selector (step5_selector "fused", combo_leaves.fused_selector)
      computes flag ^= [u < c (S + C - D)] = [u < c z]. Equivalence with the locked phase
      oracle (flag AND [z >= 0] AND barrier): z < 0 gives c z < 0 <= u, flag 0, as the nonneg
      argument did; 0 <= z < 2^62 (proved on bounds) gives c z = c Y[0:62], the locked flag.

Checks: every new leaf exact against its definition (row leaves against their defining
identities) on edge and random words with dirty outputs, arguments restored, scratch clean and the
literal inverse; graph checks on random inputs against the locked graph (values outside the changed
cone equal; exp words equal to the E3 formula on the new log-price bits and within the proved bound
of the old formula; prefix sums lower by at most the number of row pairs they read; S + C - D equal
to the new average sum); validators (combo_ext semantics, contracts proved on bound_graph) inside
the storage check of step4_narrow.narrow_validators as combo_run wraps it, which every schedule
and replay step runs.

Run (combo_run applies the pipeline hooks; no pinned file is edited):
     python -m research.oracle_cost.combo_cuts env <f300_dir>          (prints D)
     ORACLE_COST_COMBO_D=<D> python -m research.oracle_cost.combo_run combo_cuts <f300_dir>
         <out_dir> [cap] [n_check] [n_eval]
     python -m research.oracle_cost.combo_cuts splice <lock step4_splice.json> <combo_cuts.json>
         <out>
"""

import hashlib
import json
import random
import shutil
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

from research.controlled_source_completion.primitives import array_gates
from research.limitation_program_20261001.constant_library import canonical
from research.limitation_program_20261001.prove_range_input import signed_interval_bits
from research.oracle_cost import carry_save as CS  # noqa: N812
from research.oracle_cost import combo_leaves as CLV  # noqa: N812
from research.oracle_cost import step4_narrow as S4  # noqa: N812
from research.oracle_cost import tail_cuts as TC  # noqa: N812
from research.oracle_cost.copy_charged import all_modes
from research.oracle_cost.csum_ext import bound_graph, evaluate
from research.oracle_cost.ledger import leaf_toffoli_depth

W, F = 72, 40
MASK = (1 << W) - 1
CORR = (51117496227, 41737260895)  # correlation constants (idiosyncratic, common factor)
LOW = dict(
    cmulrows="oracle-cost-cmul-rows-v1",
    onehot="oracle-cost-onehot-v1",
    ohshift="oracle-cost-onehot-shift-v1",
    madd="oracle-cost-madd-v1",
    avgrows="oracle-cost-avg-rows-v1",
)
SHIFT_K = (-16, 12)
ONEHOT_K = (-16, 15)
MADD_BITS = (41, 28, 13)
E3_TABLE = "exp_hi2"
D_Q1, D_Q2, D_D = 13, 13, 14  # the locked narrowed exp: q1 = q2 = 13 address bits, d = 14 dropped


# ---------------------------------------------------------------- specs and validators


def contract_for(op, params):
    return dict(
        cmulrows={"rows_read_in_pairs": 2},
        onehot={"count_range": list(ONEHOT_K)},
        ohshift={"count_range": list(SHIFT_K), "data_bits": 41},
        madd={"operand_bits": list(MADD_BITS)},
        avgrows={"avg_input_bits": params.get("w")},
    )[op]


DOMAIN = dict(
    cmulrows="any 72-bit x; both rows read together by every reader (a csum term pair)",
    onehot="k in [-16, 15]",
    ohshift="f = onehot(k) with k in [-16, 12]; 0 <= p < 2^41",
    madd="0 <= A0 < 2^41, 0 <= A1 < 2^28, 0 <= b < 2^13; result < 2^41",
    avgrows="every argument in the signed w-bit interval; rows read only as graph outputs",
)
RULE = dict(
    cmulrows="signed-digit partial terms (copy_leaves cmul terms), Wallace to two rows, columns "
    ">= 40 copied out, no final adder; r0 + r1 = floor(x c / 2^40) - e, e in {0, 1}",
    onehot="two 2-bit decoders and an inverted 1-bit decoder, two AND layers on fanned copies",
    ohshift="one Toffoli layer: out bit s + v - 16 ^= flag_v AND p_s on fanned copies",
    madd="A1 x b partial products and A0 at column 13 in one Wallace tree, Brent-Kung final add",
    avgrows="low w bits of each argument with bit w - 1 flipped, one Wallace tree to two rows",
)


def combo_spec(op, params):
    return dict(
        op=op,
        width=W,
        fraction_bits=F,
        params=params,
        lowering=LOW[op],
        input_contract=contract_for(op, params),
        domain=DOMAIN[op],
        rule=RULE[op],
    )


def is_combo_entry(e):
    s = e.get("spec")
    return isinstance(s, dict) and s.get("lowering") in LOW.values() and e.get("op") == s.get("op")


_CTX = {}


def _context(target):
    key = id(target)
    if key not in _CTX:
        prod = {o: n for n in target["nodes"] for o in n["out"]}
        readers = defaultdict(list)
        for n in target["nodes"]:
            for a in n["args"]:
                readers[a].append(n)
        _CTX.clear()
        _CTX[key] = (target, prod, readers)
    return _CTX[key][1], _CTX[key][2]


def _within(pair, lo, hi):
    return lo <= pair[0] <= pair[1] <= hi


def validate(target, node, entry, bounds):
    """Raise unless the combo leaf matches its spec and its contract holds on this graph."""
    op = node["op"]
    if op not in LOW or entry.get("op") != op or entry.get("params") != node["params"]:
        raise ValueError("combo leaf semantics mismatch")
    exp = combo_spec(op, node["params"])
    if (
        entry.get("input_contract") != exp["input_contract"]
        or canonical(entry.get("spec")) != canonical(exp)
        or entry.get("key") != S4.spec_key(exp)
    ):
        raise ValueError("combo leaf specification/key mismatch")
    prod, readers = _context(target)
    outputs = set(target["outputs"].values())
    b = lambda v: bounds[v]  # noqa: E731
    if op == "onehot":
        if not _within(b(node["args"][0]), *ONEHOT_K):
            raise ValueError("onehot: count not proved in [-16, 15]")
        f = node["out"][0]
        if f in outputs or any(r["op"] != "ohshift" or r["args"][1] != f for r in readers[f]):
            raise ValueError("onehot: flags read by something other than ohshift")
    elif op == "ohshift":
        p, f = node["args"]
        fp = prod[f]
        if fp["op"] != "onehot":
            raise ValueError("ohshift: flags not produced by onehot")
        if not _within(b(fp["args"][0]), *SHIFT_K):
            raise ValueError("ohshift: count not proved in [-16, 12]")
        if not _within(b(p), 0, (1 << 41) - 1):
            raise ValueError("ohshift: data not proved in [0, 2^41)")
    elif op == "madd":
        a0, a1, bb = node["args"]
        if not (
            _within(b(a0), 0, (1 << 41) - 1)
            and _within(b(a1), 0, (1 << 28) - 1)
            and _within(b(bb), 0, (1 << 13) - 1)
            and _within(b(node["out"][0]), 0, (1 << 41) - 1)
        ):
            raise ValueError("madd: operand or result range not proved")
    elif op == "cmulrows":
        r0, r1 = node["out"]
        if r0 in outputs or r1 in outputs:
            raise ValueError("cmulrows: a row is a graph output")
        rd = {id(r): r for r in readers[r0] + readers[r1]}.values()
        for r in rd:
            if r["op"] != "csum" or r["args"].count(r0) != 1 or r["args"].count(r1) != 1:
                raise ValueError("cmulrows: a row is read outside a csum pair")
            i0, i1 = r["args"].index(r0), r["args"].index(r1)
            for terms in r["params"]["terms"]:
                if (i0 in terms) != (i1 in terms) or terms.count(i0) > 1 or terms.count(i1) > 1:
                    raise ValueError("cmulrows: a csum output reads one row without the other")
    elif op == "avgrows":
        w, n = node["params"]["w"], node["params"]["n"]
        if n != len(node["args"]) or not 2 <= w < W:
            raise ValueError("avgrows: bad parameters")
        for a in node["args"]:
            if not _within(b(a), -(1 << (w - 1)), (1 << (w - 1)) - 1):
                raise ValueError(f"avgrows: argument not proved in signed {w} bits")
        if any(readers[o] for o in node["out"]):
            raise ValueError("avgrows: a row is read inside the graph")
    return 1


# ---------------------------------------------------------------- E3 tables and proof


def e3_tables():
    """(tA, tB, A0, A1, proof). tA, tB: the locked exp_hi / exp_mid rows (narrow_exp.tables);
    A0, A1: the linear second table; proof: exhaustive over every (a, b)."""
    from mpmath import mp, mpf

    from research.oracle_cost import narrow_exp as NE  # noqa: N812

    A, B = NE.tables(D_D, D_Q1, D_Q2)
    tA, tB = [int(mp.nint(x)) for x in A], [int(mp.nint(x)) for x in B]
    err = NE.error_bound(A, B, tA, tB, D_D)
    mp.dps = 60
    g = [mpf(2) ** (mpf(x) / (1 << (D_D + D_Q2 - D_Q2 + 12))) for x in range(1 << D_Q2)]
    # 2^(b / 2^26): b counts units of 2^-26 (b is bits 14..26 of f, f in units of 2^-40)
    assert D_D + D_Q2 - D_Q2 + 12 == 26
    s = (g[-1] - g[0]) / ((1 << D_Q2) - 1)
    gap = max(g[0] + s * x - g[x] for x in range(1 << D_Q2))
    c0 = g[0] - gap / 2
    A0 = [int(mp.nint(a * c0)) for a in A]
    A1 = [int(mp.nint(a * s * (1 << 13))) for a in A]
    bs = np.arange(1 << D_Q2, dtype=np.int64)
    tBa = np.array(tB, dtype=np.int64)
    per_a, pmax, pmin = [], 0, 1 << 80
    for a in range(1 << D_Q1):
        Aa = tA[a]
        hi_, lo_ = Aa >> 20, Aa & ((1 << 20) - 1)
        cur = Aa + ((hi_ * tBa + ((lo_ * tBa) >> 20)) >> 20)  # = Aa + floor(Aa tB / 2^40), exact
        lin = A0[a] + ((A1[a] * bs) >> 13)
        per_a.append(int(np.abs(lin - cur).max()))
        pmax, pmin = max(pmax, int(lin.max())), min(pmin, int(lin.min()))
    r = random.Random(1)
    for _ in range(2000):  # the split product above equals the exact floor
        a, x = r.randrange(1 << D_Q1), r.randrange(1 << D_Q2)
        hi_, lo_ = tA[a] >> 20, tA[a] & ((1 << 20) - 1)
        assert tA[a] + ((hi_ * tB[x] + ((lo_ * tB[x]) >> 20)) >> 20) == tA[a] + (
            (tA[a] * tB[x]) >> 40
        )
    FF = mpf(1 << F)
    TP = (
        max(abs(x - y) for x, y in zip(A, tA)) * (1 + max(tB) / FF)
        + max(A) * max(abs(x - y) for x, y in zip(B, tB)) / FF
        + 1
    )
    rel = max((TP + per_a[a]) / A[a] for a in range(1 << D_Q1))
    trunc = mpf(2) ** (mpf((1 << D_D) - 1) / FF) - 1
    alpha = (rel + trunc) * (1 + mpf(10) ** -20)
    proof = dict(
        method="exhaustive over all 8192 x 8192 (a, b): |p_lin - p_locked| <= D(a); "
        "|p_locked - E(ft)| <= TP (narrow_exp table and floor terms); "
        "alpha = max_a (TP + D(a)) / A_exact[a] + truncation, rounded up by 1e-20 relative",
        line=dict(c0=mp.nstr(c0, 30), slope=mp.nstr(s, 30), half_gap=float(gap / 2)),
        A0_bits=max(A0).bit_length(),
        A1_bits=max(A1).bit_length(),
        max_abs_diff_units=max(per_a),
        p_lin_range=[pmin, pmax],
        p_lin_below_2_41=pmax < (1 << 41),
        TP_units=float(TP),
        alpha_upper_text=mp.nstr(alpha, 36),
        alpha_locked_text=err["alpha_upper_text"],
        alpha_increase=float(alpha - mpf(err["alpha_upper_text"])),
    )
    assert proof["p_lin_below_2_41"] and proof["A0_bits"] <= 41 and proof["A1_bits"] <= 28
    return tA, tB, A0, A1, proof


def lookup2_leaf(name, rows, q, s, leaves_dir):
    """Two-column select-swap lookup leaf, built and keyed as narrow_exp.lookup_leaf."""
    from research.limitation_program_20261001.checkpoint_circuit import _native_cost
    from research.oracle_cost.alias_leaf import LOWERING, build_select_swap_lookup
    from research.oracle_cost.check_alias_leaf import check_lookup

    bits = tuple(max(r[j] for r in rows).bit_length() for j in range(len(rows[0])))
    rep = check_lookup(rows, q, s, bits, 300)
    gates, qubits, args, outs, _ = build_select_swap_lookup(rows, q, s, bits)
    assert hashlib.sha256(gates.tobytes()).hexdigest() == rep["gate_sha256"]
    params = dict(table=name, bits=q)
    key = S4.spec_key(
        dict(op="lookup", width=W, fraction_bits=F, params=params, table=rows, lowering=LOWERING)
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
        table_bits=len(rows) * W * len(rows[0]),
        oracle_cost_lowering=LOWERING,
        oracle_cost_check=dict(rep, s_bits=s, data_bits=list(bits)),
    )
    (leaves_dir / f"{key}.json").write_text(json.dumps(entry))
    return key, dict(
        ccx=int(cost["ccx"]), qubits=int(qubits), toffoli_depth=rep["toffoli_depth"], bits=bits
    )


# ---------------------------------------------------------------- leaf checks


def _check(p, args, outs, rows, want=None, prop=None, seed=0):
    """Run the leaf on each row of argument words with dirty outputs (0, all ones, random, masked
    to the register): outputs must equal init XOR want(words) (or prop(words, values) must hold),
    arguments unchanged, every other wire 0, and the literal inverse must restore the start."""
    gates = array_gates(p)
    r = random.Random(seed)
    for i, words in enumerate(rows):
        inits = [
            [0, MASK, r.getrandbits(W)][(i + j) % 3] & ((1 << len(o)) - 1)
            for j, o in enumerate(outs)
        ]
        got_args, got, dirty, back = CS._run(gates, p.qubits, args, outs, words, inits)
        vals = [g ^ x for g, x in zip(got, inits)]
        ok = got_args == [w & ((1 << len(a)) - 1) for w, a in zip(words, args)]
        ok = ok and not dirty and back
        ok = ok and (vals == want(words) if want else prop(words, vals))
        if not ok:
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


def _signed(v):
    v &= MASK
    return v - (1 << W) if v >> (W - 1) else v


def check_cmulrows(c, n, seed):
    p, args, outs = CLV.cmul_rows(c)
    r = random.Random(seed)
    xs = [0, 1, -1, MASK >> 1, -(1 << (W - 1)), 1 << F, -(1 << F), (1 << 44) - 1, -(1 << 44)]
    xs += [r.randrange(-(1 << 44), 1 << 44) for _ in range(n)]
    xs += [_signed(r.getrandbits(W)) for _ in range(n)]

    def prop(words, vals):
        exact = (_signed(words[0]) * c) >> F
        return (vals[0] + vals[1]) & MASK in {exact & MASK, (exact - 1) & MASK}

    return _check(p, args, outs, [[x & MASK] for x in xs], prop=prop, seed=seed)


def check_onehot(seed):
    p, args, outs = CLV.onehot()
    rows = [[k & MASK] for k in range(ONEHOT_K[0], ONEHOT_K[1] + 1)]
    return _check(p, args, outs, rows, want=lambda ws: [1 << ((ws[0] & 31) ^ 16)], seed=seed)


def check_ohshift(n, seed):
    p, args, outs = CLV.onehot_shift()
    r = random.Random(seed)
    rows = []
    for k in range(SHIFT_K[0], SHIFT_K[1] + 1):
        ps = [0, 1, (1 << 41) - 1, 1 << 40, (1 << 40) - 1] + [
            r.randrange(1 << 41) for _ in range(n)
        ]
        rows += [[x, 1 << (k + 16)] for x in ps]

    def want(ws):
        k = ws[1].bit_length() - 1 - 16
        return [(ws[0] << k if k >= 0 else ws[0] >> -k) & MASK]

    return _check(p, args, outs, rows, want=want, seed=seed)


def check_madd(n, seed):
    p, args, outs = CLV.madd()
    r = random.Random(seed)
    m0, m1, m2 = ((1 << b) - 1 for b in MADD_BITS)
    rows = [[a, b, c] for a in (0, m0) for b in (0, m1) for c in (0, m2)]
    rows += [[r.randint(0, m0), r.randint(0, m1), r.randint(0, m2)] for _ in range(n)]
    return _check(p, args, outs, rows, want=lambda ws: [ws[0] + ((ws[1] * ws[2]) >> 13)], seed=seed)


def check_avgrows(n_args, w, lo, hi, n, seed):
    p, args, outs = CLV.avg_rows(n_args, w)
    r = random.Random(seed)
    sl, sh = -(1 << (w - 1)), (1 << (w - 1)) - 1
    rows = [[sl] * n_args, [sh] * n_args, [0] * n_args, [lo] * n_args, [hi] * n_args]
    rows += [[r.randint(sl, sh) for _ in range(n_args)] for _ in range(n)]
    rows += [[r.randint(lo, hi) for _ in range(n_args)] for _ in range(n)]

    def prop(words, vals):
        return vals[0] + vals[1] == sum(_signed(x) + (1 << (w - 1)) for x in words)

    return _check(p, args, outs, [[x & MASK for x in row] for row in rows], prop=prop, seed=seed)


def check_fused_selector(p, regs, c, b, D, n, seed):
    """flag = [u < c (S + C - D)] with every other wire restored, on edge and random (S, C, u),
    including z < 0 and splits of S + C between the rows."""
    from research.oracle_cost.step5_selector import basis

    r = random.Random(seed)
    nw = len(regs["S"])
    fails = cases = 0
    for _ in range(n):
        z = r.choice(
            [
                0,
                1,
                -1,
                -D,
                (1 << 62) - 1,
                r.randrange(1 << 62),
                -r.randrange(1, D + 1),
                r.randrange(1 << 20),
            ]
        )
        tot = z + D
        if not 0 <= tot < (1 << (nw + 1)) - 1:
            continue
        s_ = r.randint(max(0, tot - (1 << nw) + 1), min(tot, (1 << nw) - 1))
        cc = tot - s_
        cz = c * z
        for u in {
            0,
            1,
            (1 << b) - 1,
            max(cz - 1, 0) % (1 << b),
            cz % (1 << b),
            min(max(cz, 0), (1 << b) - 1),
            r.randrange(1 << b),
        }:
            cases += 1
            s0 = basis(regs["S"], s_) | basis(regs["C"], cc) | basis(regs["uniform"], u)
            s1 = p.run(s0)
            ok = ((s1 >> regs["flag"]) & 1) == int(u < cz) and (s1 & ~(1 << regs["flag"])) == s0
            fails += not ok
    return dict(cases=cases, failures=fails, qubits=int(p.qubits))


# ---------------------------------------------------------------- graph rewrite


def find_parts(target):
    nodes = target["nodes"]
    prod = {o: i for i, n in enumerate(nodes) for o in n["out"]}
    readers = defaultdict(list)
    for i, n in enumerate(nodes):
        for a in n["args"]:
            readers[a].append(i)
    exps = []
    for si, s in enumerate(nodes):
        if s["op"] != "shift":
            continue
        p, k = s["args"]
        pi, ki = prod[p], prod[k]
        pn, kn = nodes[pi], nodes[ki]
        assert (
            pn["op"] == "add" and kn["op"] == "bits" and readers[k] == [si] and readers[p] == [si]
        )
        mi = next(prod[a] for a in pn["args"] if nodes[prod[a]]["op"] == "mul")
        A = next(a for a in pn["args"] if nodes[prod[a]]["op"] == "lookup")
        mn = nodes[mi]
        assert sorted(pn["args"]) == sorted([A, mn["out"][0]]) and readers[mn["out"][0]] == [pi]
        Bv = next(a for a in mn["args"] if a != A)
        ai, bi = prod[A], prod[Bv]
        assert (
            nodes[ai]["params"]["table"] == "exp_hi" and nodes[bi]["params"]["table"] == "exp_mid"
        )
        assert sorted(readers[A]) == sorted([mi, pi]) and readers[Bv] == [mi]
        bm = nodes[bi]["args"][0]
        assert readers[bm] == [bi] and nodes[prod[bm]]["params"] == dict(
            shift=D_D, width=D_Q2, signed=False
        )
        exps.append(dict(shift=si, add=pi, mul=mi, hi=ai, mid=bi, bm=bm, k=k, p=p, A=A))
    cm = [i for i, n in enumerate(nodes) if n["op"] == "cmul" and n["params"]["c"] in CORR]
    for i in cm:
        assert all(nodes[j]["op"] == "csum" for j in readers[nodes[i]["out"][0]])
    zv = target["outputs"]["Y"]
    zi = prod[zv]
    afv = target["outputs"]["AF"]
    afi = prod[afv]
    zn, afn = nodes[zi], nodes[afi]
    assert zn["op"] == "csum" and len(zn["out"]) == 1 and afn["op"] == "allflags"
    assert sorted(zn["params"]["terms"][0]) == list(range(len(zn["args"])))
    assert readers[zv] == [afi] and afn["args"][afn["params"]["flags"] :] == [zv]
    return dict(exps=exps, cmul=cm, z=zi, af=afi), prod, readers


def rewrite(target, source, bounds, A0, A1):
    nodes = target["nodes"]
    calls = iter(source["forward_calls"])
    call_of = {i: dict(next(calls)) for i, n in enumerate(nodes) if n["op"] != "input"}
    parts, prod, readers = find_parts(target)
    nv = [sum(len(n["out"]) for n in nodes)]

    def new():
        nv[0] += 1
        return nv[0] - 1

    drop = set()
    at = defaultdict(list)  # node index -> new nodes emitted there instead of it
    a1_of = {}
    for e in parts["exps"]:
        drop |= {e["mul"], e["mid"]}
        a1 = new()
        a1_of[e["hi"]] = a1
        at[e["hi"]] = [
            dict(
                op="lookup",
                args=nodes[e["hi"]]["args"],
                params=dict(table=E3_TABLE, bits=D_Q1),
                out=[e["A"], a1],
            )
        ]
        at[e["add"]] = [dict(op="madd", args=[e["A"], a1, e["bm"]], params={}, out=[e["p"]])]
        f = new()
        at[e["shift"]] = [
            dict(op="onehot", args=[e["k"]], params={}, out=[f]),
            dict(op="ohshift", args=[e["p"], f], params={}, out=nodes[e["shift"]]["out"]),
        ]
    rowmap = {}
    for i in parts["cmul"]:
        r0 = nodes[i]["out"][0]
        r1 = new()
        rowmap[r0] = r1
        at[i] = [
            dict(
                op="cmulrows",
                args=nodes[i]["args"],
                params=dict(c=nodes[i]["params"]["c"]),
                out=[r0, r1],
            )
        ]
    zn = nodes[parts["z"]]
    xs = [zn["args"][t] for t in zn["params"]["terms"][0]]
    w = max(signed_interval_bits(*bounds[x], W) for x in xs)
    K = CS.signed72(zn["params"]["constants"][0])
    D = len(xs) * (1 << (w - 1)) - K
    cv = new()
    at[parts["z"]] = [
        dict(op="avgrows", args=xs, params=dict(n=len(xs), w=w), out=[zn["out"][0], cv])
    ]
    afn = nodes[parts["af"]]
    nf = afn["params"]["flags"]
    at[parts["af"]] = [
        dict(op="allflags", args=afn["args"][:nf], params=dict(flags=nf, nonneg=0), out=afn["out"])
    ]
    changed_csum = set()
    out_nodes, out_calls = [], []
    for i, n in enumerate(nodes):
        if i in drop:
            continue
        if n["op"] == "csum" and any(a in rowmap for a in n["args"]) and i != parts["z"]:
            args = list(n["args"])
            extra = {}
            for j, a in enumerate(n["args"]):
                if a in rowmap:
                    extra[j] = len(args)
                    args.append(rowmap[a])
            terms = [
                [x for t in ts for x in ([t, extra[t]] if t in extra else [t])]
                for ts in n["params"]["terms"]
            ]
            nn = dict(n, args=args, params=dict(terms=terms, constants=n["params"]["constants"]))
            changed_csum.add(len(out_nodes))
            out_nodes.append(nn)
            out_calls.append(dict(call_of[i], leaf=None))
            continue
        if i in at:
            for nn in at[i]:
                out_nodes.append(nn)
                out_calls.append(dict(leaf=None))
            continue
        out_nodes.append(n)
        out_calls.append(call_of.get(i))
    # renumber values in emission order (contiguous ids, topological)
    ren = {}
    for n in out_nodes:
        for v in n["out"]:
            assert v not in ren
            ren[v] = len(ren)
    new_nodes, new_calls = [], []
    for n, c in zip(out_nodes, out_nodes and out_calls):
        nn = dict(n, args=[ren[a] for a in n["args"]], out=[ren[v] for v in n["out"]])
        new_nodes.append(nn)
        if n["op"] == "input":
            continue
        c = dict(c, args=nn["args"], out=nn["out"])
        if c.get("leaf") is None or "argument_copy_cx" not in c:
            c["argument_copy_cx"] = 2 * W * len(nn["args"])
        new_calls.append(c)
    tables = dict(target["tables"])
    tables[E3_TABLE] = [[a, b] for a, b in zip(A0, A1)]
    S, Cn, AF = ren[zn["out"][0]], ren[cv], ren[afn["out"][0]]
    new_target = dict(
        target,
        nodes=new_nodes,
        tables=tables,
        inputs=[n["out"][0] for n in new_nodes if n["op"] == "input"],
        outputs=dict(S=S, C=Cn, AF=AF),
        oracle_cost_combo=dict(
            cuts=["C3", "S1", "E3", "A1"], avg_w=w, avg_n=len(xs), avg_constant=K, selector_D=D
        ),
    )
    # values whose producer was not rewritten and that no rewritten node feeds
    touched = {ren[v] for i in list(at) + list(drop) for v in nodes[i]["out"] if v in ren}
    touched |= {ren[v] for v in rowmap.values()} | {S, Cn}
    for j in changed_csum:
        touched |= set(new_nodes[j + 0]["out"]) if False else set()
    cone = set(touched)
    changed_csum_vals = set()
    for j, n in enumerate(new_nodes):
        if j in changed_csum:
            changed_csum_vals |= set(n["out"])
        if any(a in cone for a in n["args"]) or set(n["out"]) & changed_csum_vals:
            cone |= set(n["out"])
    inv = {v: k for k, v in ren.items()}
    kept = {inv[v]: v for v in range(len(ren)) if v not in cone}
    info = dict(
        exps=len(parts["exps"]),
        cmul_rows=len(parts["cmul"]),
        csum_rebuilt=len(changed_csum),
        avg_w=w,
        avg_n=len(xs),
        avg_constant=K,
        D=D,
        ren=ren,
    )
    return new_target, new_calls, kept, info


def check_graph(old, new, kept, info, A0, A1, tA, tB, n_eval, seed):
    """Graph checks on random inputs (see module doc). Returns a report."""
    from research.oracle_cost.lever_replay import exp_pairs  # noqa: F401 (shared walk not needed)

    r = random.Random(seed)
    ren = info["ren"]
    onodes, nnodes = old["nodes"], new["nodes"]
    oprod = {o: n for n in onodes for o in n["out"]}
    nprod = {o: n for n in nnodes for o in n["out"]}
    # old prefix csum outputs and the number of row pairs each new one reads
    pairs = {}
    for n in nnodes:
        if n["op"] == "csum":
            rows = [
                i
                for i, a in enumerate(n["args"])
                if nprod[a]["op"] == "cmulrows" and nprod[a]["out"][0] == a
            ]
            for t, o in zip(n["params"]["terms"], n["out"]):
                pairs[o] = sum(1 for i in rows if i in t)
    shifts = [n for n in nnodes if n["op"] == "ohshift"]
    rep = dict(
        samples=n_eval,
        kept_values=len(kept),
        kept_equal=True,
        exp_formula_equal=True,
        exp_max_diff_vs_locked_formula_units=0,
        shift_equal=True,
        prefix_max_drop_units=0,
        prefix_within_pairs=True,
        rows_sum_equal=True,
        af_differs=0,
        z_max_abs_diff=0,
    )
    for _ in range(n_eval):
        inputs = {
            nd["params"]["name"]: r.getrandbits(nd["params"]["bits"])
            for nd in onodes
            if nd["op"] == "input"
        }
        _, vo = evaluate(old, inputs, trace=True)
        _, vn = evaluate(new, inputs, trace=True)
        if any(vo[a] != vn[b] for a, b in kept.items()):
            rep["kept_equal"] = False
        for n in shifts:
            p, f = n["args"]
            k = CS.signed72(vn[nprod[f]["args"][0]])
            md = nprod[p]
            a0, a1, bb = md["args"]
            look = nprod[a0]
            a = vn[look["args"][0]]
            b = vn[bb]
            pv = vn[p]
            if pv != A0[a] + ((A1[a] * b) >> 13) or vn[a0] != A0[a] or vn[a1] != A1[a]:
                rep["exp_formula_equal"] = False
            locked = tA[a] + ((tA[a] * tB[b]) >> F)
            rep["exp_max_diff_vs_locked_formula_units"] = max(
                rep["exp_max_diff_vs_locked_formula_units"], abs(pv - locked)
            )
            want = (pv << k if k >= 0 else pv >> -k) & MASK
            if vn[n["out"][0]] != want:
                rep["shift_equal"] = False
        for o, cnt in pairs.items():
            if not cnt:
                continue
            old_v = vo[next(k for k, v in ren.items() if v == o)]
            drop = CS.signed72(old_v) - CS.signed72(vn[o])
            rep["prefix_max_drop_units"] = max(rep["prefix_max_drop_units"], drop)
            if not 0 <= drop <= cnt:
                rep["prefix_within_pairs"] = False
        S, C, AF = (new["outputs"][x] for x in ("S", "C", "AF"))
        avg = next(n for n in nnodes if n["op"] == "avgrows")
        z_new = sum(CS.signed72(vn[x]) for x in avg["args"]) + info["avg_constant"]
        if vn[S] + vn[C] - info["D"] != z_new:
            rep["rows_sum_equal"] = False
        z_old = CS.signed72(vo[old["outputs"]["Y"]])
        rep["z_max_abs_diff"] = max(rep["z_max_abs_diff"], abs(z_new - z_old))
        af_old_flags = all(vo[a] & 1 for a in oprod[old["outputs"]["AF"]]["args"][: info["flags"]])
        rep["af_differs"] += int(bool(vn[AF]) != af_old_flags)
    rep["ok"] = all(
        rep[k]
        for k in (
            "kept_equal",
            "exp_formula_equal",
            "shift_equal",
            "prefix_within_pairs",
            "rows_sum_equal",
        )
    )
    return rep


# ---------------------------------------------------------------- main


def selector_d(step_dir):
    step_dir = Path(step_dir).resolve()
    target = json.loads((step_dir / "target.json").read_text())
    bounds, _ = bound_graph(target)
    parts, prod, _ = find_parts(target)
    zn = target["nodes"][parts["z"]]
    xs = zn["args"]
    w = max(signed_interval_bits(*bounds[x], W) for x in xs)
    return len(xs) * (1 << (w - 1)) - CS.signed72(zn["params"]["constants"][0])


def main(step_dir, out, cap=10_000_000, n_check=60, n_eval=6):
    sys.set_int_max_str_digits(0)
    step_dir, out = Path(step_dir).resolve(), Path(out).resolve()
    cap, n_check, n_eval = int(cap), int(n_check), int(n_eval)
    out.mkdir(parents=True, exist_ok=False)
    target = json.loads((step_dir / "target.json").read_text())
    source = json.loads((step_dir / "source.json").read_text())
    mapping = json.loads((step_dir / "replacements.json").read_text())
    shutil.copytree(step_dir / "leaves", out / "leaves")
    for f in ("fold.json", "tail_cuts.json", "tail_checks.json"):
        if (step_dir / f).exists():
            shutil.copy(step_dir / f, out / f)
    leaves = out / "leaves"
    bounds, _ = bound_graph(target)
    tA, tB, A0, A1, e3 = e3_tables()
    assert [r[0] for r in target["tables"]["exp_hi"]] == tA and [
        r[0] for r in target["tables"]["exp_mid"]
    ] == tB
    print(json.dumps(dict(e3_proof=e3)), flush=True)
    new_target, calls, kept, info = rewrite(target, source, bounds, A0, A1)
    info["flags"] = new_target["nodes"][new_target["outputs"]["AF"]] if False else None
    afn = next(n for n in new_target["nodes"] if n["op"] == "allflags")
    info["flags"] = afn["params"]["flags"]
    new_bounds, _ = bound_graph(new_target)
    report = dict(
        cuts=["C3", "S1", "E3", "A1"],
        base=str(step_dir),
        e3_proof=e3,
        rewrite={k: v for k, v in info.items() if k != "ren"},
    )
    # A1: 0 <= z < 2^62 wherever z >= 0 (z's interval from the new graph's bounds)
    avg = next(n for n in new_target["nodes"] if n["op"] == "avgrows")
    z_hi = sum(new_bounds[x][1] for x in avg["args"]) + info["avg_constant"]
    z_lo = sum(new_bounds[x][0] for x in avg["args"]) + info["avg_constant"]
    assert z_hi < (1 << 62), z_hi
    report["A1"] = dict(
        z_interval=[z_lo, z_hi],
        z_below_2_62=True,
        D=info["D"],
        S_C_upper=new_bounds[avg["out"][0]][1],
    )
    # leaves
    nodes = [n for n in new_target["nodes"] if n["op"] != "input"]
    built, checks = {}, {}

    def save(op, params, builder, checker):
        spec = combo_spec(op, params)
        key = S4.spec_key(spec)
        if key not in built:
            p, args, outs = builder()
            rep, gates = checker()
            assert rep["ok"], (op, params, rep)
            S4._save(
                leaves,
                key,
                op,
                params,
                p,
                args,
                outs,
                gates,
                spec=spec,
                input_contract=spec["input_contract"],
                oracle_cost_check=rep,
            )
            built[key] = True
            checks[key] = dict(
                kind=op, params=params, **{k: v for k, v in rep.items() if k != "gate_sha256"}
            )
        return key

    lk_key = None
    for nd, call in zip(nodes, calls):
        op = nd["op"]
        if op == "onehot":
            call["leaf"] = save(op, {}, CLV.onehot, lambda: check_onehot(3))
        elif op == "ohshift":
            call["leaf"] = save(op, {}, CLV.onehot_shift, lambda: check_ohshift(n_check, 5))
        elif op == "madd":
            call["leaf"] = save(op, {}, CLV.madd, lambda: check_madd(max(n_check, 300), 7))
        elif op == "cmulrows":
            c = nd["params"]["c"]
            call["leaf"] = save(
                op,
                dict(c=c),
                lambda: CLV.cmul_rows(c),
                lambda: check_cmulrows(c, max(n_check, 300), 9),
            )
        elif op == "avgrows":
            n_, w_ = nd["params"]["n"], nd["params"]["w"]
            lo = min(new_bounds[x][0] for x in nd["args"])
            hi = max(new_bounds[x][1] for x in nd["args"])
            call["leaf"] = save(
                op,
                dict(n=n_, w=w_),
                lambda: CLV.avg_rows(n_, w_),
                lambda: check_avgrows(n_, w_, lo, hi, 12, 11),
            )
        elif op == "lookup" and nd["params"]["table"] == E3_TABLE:
            if lk_key is None:
                lk_key, lk_rep = lookup2_leaf(
                    E3_TABLE, new_target["tables"][E3_TABLE], D_Q1, min(4, D_Q1 - 1), leaves
                )
                checks[lk_key] = dict(kind="lookup2", **lk_rep)
            call["leaf"] = lk_key
        elif op == "allflags" and call.get("leaf") is None:
            spec = TC.allflags_spec(nd["params"])
            key = S4.spec_key(spec)
            if key not in built:
                n_, m_ = nd["params"]["flags"], nd["params"]["nonneg"]
                p, args, outs = TC.build_allflags(n_, m_)
                rep, gates = TC.check_allflags(n_, m_, max(n_check, 200), 7)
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
                built[key] = True
                checks[key] = dict(
                    kind="allflags", **{k: v for k, v in rep.items() if k != "gate_sha256"}
                )
            TC.validate_allflags(nd, json.loads((leaves / f"{key}.json").read_text()), new_bounds)
            call["leaf"] = key
        elif op == "csum" and call.get("leaf") is None:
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
                built[key] = True
                checks[key] = dict(
                    kind="csum", **{k: v for k, v in rep.items() if k != "gate_sha256"}
                )
            CS.validate_csum(nd, json.loads((leaves / f"{key}.json").read_text()), new_bounds)
            call["leaf"] = key
        if op in LOW:
            validate(
                new_target,
                nd,
                json.loads((leaves / f"{call['leaf']}.json").read_text()),
                new_bounds,
            )
    assert all(c["leaf"] for c in calls)
    for k, v in checks.items():
        print(
            json.dumps({k: {x: y for x, y in v.items() if x != "copy_priced_depth"}}, default=str),
            flush=True,
        )
    report["graph_check"] = check_graph(target, new_target, kept, info, A0, A1, tA, tB, n_eval, 23)
    print(json.dumps(dict(graph_check=report["graph_check"])), flush=True)
    assert report["graph_check"]["ok"], report["graph_check"]
    keys = sorted({c["leaf"] for c in calls})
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
    (out / "combo_checks.json").write_text(json.dumps(checks, indent=1, default=str))
    report["calls"] = dict(
        before=len(source["forward_calls"]),
        after=len(calls),
        by_op=dict(Counter(n["op"] for n in nodes)),
    )
    (out / "combo_cuts.json").write_text(json.dumps(report, indent=1, default=str) + "\n")
    # schedule: validators prove every contract on the new graph (combo_run's narrow_validators runs
    # combo_cuts.validate)
    from research.oracle_cost import step5_schedule as S5S  # noqa: N812
    from research.oracle_cost.step5_assign import fanout_validators

    with fanout_validators(mapping, leaves) as V7:
        S5S.V7 = V7
        schedule, _ = S5S.make_schedule(new_target, new_source, cap, 0)
    (out / "schedule_capped.json").write_text(json.dumps(schedule))
    from research.claim_debts_20261022.c11 import iterate_compile as C  # noqa: N812
    from research.oracle_cost.step2_integrate import window_m
    from research.oracle_cost.step2_reflection import make_tree_reflection
    import research.oracle_cost.step5_selector as SEL  # noqa: N812

    assert SEL.SELECTOR_BUILD == "fused" and SEL.SELECTOR_D == info["D"], (
        f"run through combo_run with ORACLE_COST_COMBO_D={info['D']}"
    )
    C.make_reflection = make_tree_reflection
    fin, _, _ = C.financial(new_source, new_target, schedule)
    c, b, yb = SEL.COEF, SEL.B, SEL.YB
    p, regs = SEL.build_csa_selector(W, yb, c, b)
    report["selector"] = dict(
        c=c,
        b=b,
        yb=yb,
        D=info["D"],
        builder="fused",
        check=check_fused_selector(p, regs, c, b, info["D"], 120, 17),
    )
    assert not report["selector"]["check"]["failures"]
    n_rand = sum(nd["params"]["bits"] for nd in inputs) + b
    it, parts = C.compose(fin, np.asarray(SEL.rows(p), dtype=np.int32), p.qubits, n_rand)
    supply = 4 * it["ccx"] / 1e5
    res = dict(
        schema="oracle-cost-step5-assign-v1",
        mode="combo-cuts",
        options=["C3", "S1", "E3", "A1"],
        margin=0,
        cap=cap,
        passes=0,
        swaps={},
        candidates=0,
        checks=checks,
        selector=dict(c=c, b=b, yb=yb, D=info["D"], build="fused"),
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
    (out / "combo_cuts.json").write_text(json.dumps(report, indent=1, default=str) + "\n")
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


def splice(lock_splice, report, out):
    """The lock's step4_splice.json with the combination's two bias inputs: alpha from the E3
    exhaustive proof, and two extra raw floor units per increment for C3 (each increment reads one
    common-factor and one idiosyncratic correlation product, each at most one unit low)."""
    res = json.loads(Path(lock_splice).read_text())
    rep = json.loads(Path(report).read_text())
    e3 = rep["e3_proof"]
    assert res["proofs"]["error"]["alpha_upper_text"] == e3["alpha_locked_text"]
    res["proofs"]["error"] = dict(
        res["proofs"]["error"],
        alpha_upper_text=e3["alpha_upper_text"],
        alpha_upper=float(e3["alpha_upper_text"]),
        combo_e3="alpha from combo_cuts.e3_tables (exhaustive over every table address pair)",
    )
    res["proofs"]["extra_floor_units_per_increment"] = 2
    res["combo_cuts"] = dict(
        source=str(lock_splice),
        cuts=rep["cuts"],
        C3="2 extra raw floor units per increment (lever_bias.envelope)",
    )
    Path(out).write_text(json.dumps(res, indent=1) + "\n")


if __name__ == "__main__":
    if sys.argv[1] == "splice":
        splice(*sys.argv[2:5])
    elif sys.argv[1] == "env":
        print(selector_d(sys.argv[2]))
    else:
        main(*sys.argv[1:])
