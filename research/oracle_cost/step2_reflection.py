"""Step 2: log-depth controlled reflection, a drop-in for make_reflection's linear ladder.

The C11 reflection computes AND(random) with a 2(n-1)-CCX linear ladder (Toffoli depth 2(n-1) =
30,056 at
n = 15,029). This builds the same H/X/CCX/CZ/Z array with a balanced AND tree over the same n-1
scratch wires,
so the CCX count, wire count and every other gate are identical; only the CCX order changes.

Exactness check (classical, bit-level): the CCX/CZ core is a permutation with a phase. For each test
input we
check that the tree and the ladder give the same phase and that every scratch wire returns to 0.
  * exhaustive over all 2^(n+1) inputs for n = 2..12;
  * for n = 15,029: all-ones, all-zeros, every single-zero pattern at 64 spread positions, and 64
    random inputs,
    each with control 0 and 1.
Usage: python research/oracle_cost/step2_reflection.py <out.json>
"""

import json
import math
import random
import sys

import numpy as np

from research.limitation_program_20261001.native_payoff_estimator_v2 import (
    extended_resources,
    make_reflection,
)
from research.claim_debts_20261022.c11.iterate_compile import toffoli_depth


def make_tree_reflection(n):
    ref, spec = make_reflection(n)
    random_w, control, scratch = spec["random"], spec["control"], spec["scratch"]
    pool = iter(scratch)
    layer, tree = list(random_w), []
    while len(layer) > 1:
        nxt = []
        for i in range(0, len(layer) - 1, 2):
            s = next(pool)
            tree.append((3, layer[i], layer[i + 1], s))
            nxt.append(s)
        if len(layer) % 2:
            nxt.append(layer[-1])
        layer = nxt
    root = layer[0]
    assert next(pool, None) is None, "tree must use exactly n-1 scratch wires"
    ops = [(4, w, 0, 0) for w in random_w] + [(1, w, 0, 0) for w in random_w]
    ops += tree + [(5, root, control, 0)] + list(reversed(tree))
    ops += (
        [(1, w, 0, 0) for w in random_w] + [(4, w, 0, 0) for w in random_w] + [(6, control, 0, 0)]
    )
    return np.asarray(ops, dtype=np.int32), spec


def core(gates):
    """The CCX/CZ block between the two X layers."""
    k = gates[:, 0]
    idx = np.nonzero((k == 3) | (k == 5))[0]
    return gates[idx[0] : idx[-1] + 1]


def run_core(block, bits):
    """bits: list of 0/1 per wire (modified copy). Returns (phase, final bits)."""
    b = list(bits)
    phase = 1
    for kind, a, c, t in block:
        if kind == 3:
            b[t] ^= b[a] & b[c]
        elif kind == 5:
            if b[a] and b[c]:
                phase = -phase
        else:
            raise AssertionError("unexpected gate in core")
    return phase, b


def check(n, inputs):
    lad, spec = make_reflection(n)
    tre, _ = make_tree_reflection(n)
    # same gate-kind counts, and identical gates outside the CCX/CZ core
    assert np.array_equal(
        np.bincount(lad[:, 0], minlength=7), np.bincount(tre[:, 0], minlength=7)
    ), "kinds differ"
    cl, ct = core(lad), core(tre)
    assert len(cl) == len(ct)
    head = np.nonzero((lad[:, 0] == 3) | (lad[:, 0] == 5))[0][0]
    assert np.array_equal(lad[:head], tre[:head]) and np.array_equal(
        lad[head + len(cl) :], tre[head + len(ct) :]
    )
    scratch = spec["scratch"]
    q = spec["qubits"]
    for rbits, cbit in inputs:
        bits = [0] * q
        for w, v in zip(spec["random"], rbits):
            bits[w] = v
        bits[spec["control"]] = cbit
        pl, bl = run_core(cl, bits)
        pt, bt = run_core(ct, bits)
        want = -1 if (cbit and all(rbits)) else 1
        assert pl == pt == want, (n, "phase")
        assert bl == bt == bits, (n, "state not restored")
        assert all(bt[s] == 0 for s in scratch)
    return len(inputs)


def main(out):
    cases = 0
    for n in range(2, 13):
        inp = [([(x >> i) & 1 for i in range(n)], c) for x in range(1 << n) for c in (0, 1)]
        cases += check(n, inp)
    n = 14976 + 53
    rng = random.Random(20261205)
    ones = [1] * n
    inp = [(ones, 0), (ones, 1), ([0] * n, 1)]
    for pos in sorted({int(i * (n - 1) / 63) for i in range(64)}):
        v = list(ones)
        v[pos] = 0
        inp += [(v, 1), (v, 0)]
    for _ in range(64):
        inp.append(([rng.getrandbits(1) for _ in range(n)], rng.getrandbits(1)))
    cases += check(n, inp)
    lad, spec = make_reflection(n)
    tre, _ = make_tree_reflection(n)
    q = spec["qubits"]
    res_l, res_t = extended_resources(lad, q), extended_resources(tre, q)
    assert res_l["ccx"] == res_t["ccx"] and res_l["t_count"] == res_t["t_count"]
    d_l, d_t = int(toffoli_depth(lad, q)), int(toffoli_depth(tre, q))
    assert d_t == 2 * math.ceil(math.log2(n)), d_t
    rec = dict(
        n_random=n,
        qubits=q,
        checked_inputs=cases,
        ladder_toffoli_depth=d_l,
        tree_toffoli_depth=d_t,
        ladder_resources=res_l,
        tree_resources=res_t,
        note="Same gates, same wires, same counts; balanced AND tree replaces the linear ladder.",
    )
    with open(out, "w", encoding="utf-8") as f:
        json.dump(rec, f, indent=1, sort_keys=True, default=int)
    print(json.dumps(dict(cases=cases, ladder=d_l, tree=d_t, ccx=res_t["ccx"], t=res_t["t_count"])))


if __name__ == "__main__":
    main(sys.argv[1])
