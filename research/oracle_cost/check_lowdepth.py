"""Exactness check for the step 2d low-depth leaves (branch oracle-cost).

For each replacement, the archived leaf and the new leaf run on the same inputs, written on the
declared
argument and output registers (outputs start dirty: zero, all ones or random). The new leaf must:
  * give exactly the archived leaf's argument and output words after the forward pass,
  * equal an independent reference map on those words,
  * leave every private wire zero, and
  * return to the starting state under its literal inverse.
Inputs: edge words plus random native words (shift counts are drawn inside the proved 7-bit signed
contract the archived leaf carries; every other replaced leaf has no input contract).
Run: python -m research.oracle_cost.check_lowdepth <leaf_dir> <out.json> [n_random]
[keys,comma,separated]
"""

import hashlib
import json
import random
import sys
from pathlib import Path

import numpy as np

from research.controlled_source_completion.carry_lookahead import build_carry_lookahead
from research.controlled_source_completion.prefix_constant_multiplier import (
    build_prefix_constant_multiplier,
)
from research.controlled_source_completion.primitives import array_gates, run_gates
from research.oracle_cost import lowdepth_leaves as LD  # noqa: N812
from research.oracle_cost.ledger import leaf_toffoli_depth

W, F = 72, 40
MASK = (1 << W) - 1


def signed(v):
    return v - (1 << W) if v >> (W - 1) else v


def ref_shift(data, count):
    k = signed(count)
    return (signed(data) << k) & MASK if k >= 0 else (signed(data) >> -k) & MASK


def cmul_ref(c):
    return lambda x: (signed(x) * c // (1 << F)) & MASK


REPLACEMENTS = {
    # old key: (label, builder, reference over argument words, argument sampler)
    "accef7d1ddc50b31e14b": ("shift-fanout", LD.build_fanout_shift, ref_shift, "shift"),
    "e82b3b95aeec6ad90fab": (
        "add-cla-bk",
        lambda: build_carry_lookahead("add", W, "brent-kung"),
        lambda a, b: (a + b) & MASK,
        "free",
    ),
    "6df062000b948f6e088d": (
        "sub-cla-bk",
        lambda: build_carry_lookahead("sub", W, "brent-kung"),
        lambda a, b: (a - b) & MASK,
        "free",
    ),
    "e00bb3b9ef11d4232104": (
        "lt-prefix",
        LD.build_prefix_lt,
        lambda a, b: int(signed(a) < signed(b)),
        "free",
    ),
    "7cc2451f189dd5717985": (
        "select-fanout",
        LD.build_fanout_select,
        lambda f, a, b: a if f & 1 else b,
        "free",
    ),
    "bdac9a9b0786d8e79f4a": (
        "positive-fanout",
        LD.build_fanout_positive,
        lambda x: max(signed(x), 0),
        "free",
    ),
    "7f8858874fe3e7a6cbef": (
        "cmul-2^37-shift",
        LD.build_shift_right_cmul,
        cmul_ref(1 << 37),
        "free",
    ),
    "5927b55881bd2d0960cc": (
        "cmul--2^41-negate",
        LD.build_negate_double_cmul,
        cmul_ref(-(1 << 41)),
        "free",
    ),
    "15c2bc938573a8d1882a": (
        "cmul-1/ln2-prefix",
        lambda: build_prefix_constant_multiplier(
            W, F, 1586259972792, "signed-digit-prefix-carry-save"
        ),
        cmul_ref(1586259972792),
        "free",
    ),
}

# Second round: CSA multipliers with fanned partial products, a last full/half-adder layer instead
# of the
# ripple tail, and the final carries computed once (lowdepth_leaves.build_wallace_*). Same maps; the
# range
# multipliers are checked inside their proved signed-operand-width contracts, 762123384786 inside
# its
# zero-low-40 (and signed-upper-7) contracts, every other replaced multiplier on the full native
# domain.
WALLACE_MUL = {
    "bc7cb29c7fc457640cb1": None,
    "0e53da079f2257cd8c6b": (40, 72),
    "44e04a2a2977eac24772": (72, 40),
    "0d5149452181f9ada528": (24, 72),
    "bb37d8eada9f1cbcbe7e": (72, 24),
    "1e0b2dc8929b29814d9a": (40, 40),
}
for _key, _act in WALLACE_MUL.items():
    REPLACEMENTS[_key] = (
        f"mul-wallace-{_act}",
        lambda act=_act: LD.build_wallace_multiplier(W, F, act),
        lambda a, b: (signed(a) * signed(b) // (1 << F)) & MASK,
        "free" if _act is None else f"range:{_act[0]},{_act[1]}",
    )
WALLACE_CMUL = {
    "dd25b7d5d5630288a79d": (1586259972792, "free"),  # step-2d prefix leaf for archived 15c2bc93
    "beec9f7685f9a71d70a8": (28930064714, "free"),
    "bbd36a765722c55bb907": (35431948387, "free"),
    "73aeaabccee3f1202a36": (2643056798, "free"),
    "758b9e23ff5848f03074": (1067016148260, "free"),
    "8b42212b3a9fb0f6bb47": (762123384786, "zerolow40"),
    "703e1e8a74fb803ba042": (762123384786, "log7"),
}
# Third round: step 2c prefix sqrt root (replacing A11 160a18db) with per-stage scratch kept until
# the
# leaf's final inverse; checked inside A11's proved unsigned 46-bit input contract.
REPLACEMENTS["9675cb11f39c5031dac5"] = (
    "sqrt-prefix-kept-stages",
    lambda: __import__("research.oracle_cost.prefix_sqrt", fromlist=["x"]).build_prefix_sqrt(
        keep_stages=True
    ),
    lambda x: __import__("math").isqrt(x << F),
    "unsigned46",
)
for _key, (_c, _kind) in WALLACE_CMUL.items():
    REPLACEMENTS[_key] = (
        f"cmul-wallace-{_c}",
        lambda c=_c: LD.build_wallace_constant_multiplier(W, F, c),
        cmul_ref(_c),
        _kind,
    )

EDGE = [
    0,
    1,
    2,
    3,
    (1 << 40) - 1,
    1 << 40,
    (1 << 71) - 1,
    1 << 71,
    MASK,
    MASK - 1,
    (1 << 71) + 1,
    1 << 39,
    MASK - (1 << 40) + 1,
    0x555555555555555555,
    0xAAAAAAAAAAAAAAAAAA,
]


def argument_words(kind, arity, r, n):
    rows = []
    if kind == "shift":
        counts = list(range(-64, 64))
        for count in counts:
            for data in EDGE[:6] + [r.getrandbits(W) for _ in range(2)]:
                rows.append([data, count & MASK])
        rows += [[r.getrandbits(W), r.randrange(-64, 64) & MASK] for _ in range(n)]
        return rows
    import itertools

    if kind.startswith("range:"):
        widths = [int(v) for v in kind[6:].split(",")]

        def extend(v, bits):
            v &= (1 << bits) - 1
            return (v - (1 << bits) if v >> (bits - 1) else v) & MASK

        pool = [0, 1, -1, 2**39, -(2**39), 2**23 - 1, -(2**23)]
        rows = [[extend(x, widths[0]), extend(y, widths[1])] for x in pool for y in pool]
        rows += [
            [
                extend(r.getrandbits(widths[0]), widths[0]),
                extend(r.getrandbits(widths[1]), widths[1]),
            ]
            for _ in range(n)
        ]
        return rows
    if kind == "zerolow40":
        return [[(e >> 40) << 40] for e in EDGE] + [[r.getrandbits(32) << 40] for _ in range(n)]
    if kind == "unsigned46":
        rows = [[v] for v in (0, 1, 2, 3, 4, (1 << 46) - 1, 1 << 45, (1 << 45) - 1, 1 << 40)]
        for _ in range(n // 3):
            root = r.getrandbits(23)
            rows += [
                [min(root * root, (1 << 46) - 1)],
                [max(root * root - 1, 0)],
                [min(root * root + 1, (1 << 46) - 1)],
            ]
        rows += [[r.getrandbits(46)] for _ in range(n)]
        return rows
    if kind == "log7":
        return [[(k << 40) & MASK] for k in range(-64, 64)]
    if arity == 1:
        rows = [[e] for e in EDGE]
    elif arity == 2:
        rows = [list(t) for t in itertools.product(EDGE, repeat=2)]
    else:
        rows = [[f, a, b] for f in (0, 1, MASK, 2) for a in EDGE[:5] for b in EDGE[:5]]
    rows += [[r.getrandbits(W) for _ in range(arity)] for _ in range(n)]
    rows += [[int(r.uniform(-8, 8) * 2**40) & MASK for _ in range(arity)] for _ in range(n // 4)]
    return rows


def write(bits, register, value):
    for j, wire in enumerate(register):
        bits[wire] = (value >> j) & 1


def read(bits, register):
    return sum(int(bits[w]) << j for j, w in enumerate(register))


def run(gates, qubits, args, outs, words, init):
    bits = np.zeros(qubits, np.uint8)
    for reg, v in zip(args, words):
        write(bits, reg, v)
    write(bits, outs[0], init)
    start = bits.copy()
    run_gates(gates, bits, False)
    got = [read(bits, reg) for reg in args], read(bits, outs[0])
    occupied = {w for reg in args + outs for w in reg}
    dirty = any(bits[w] for w in range(qubits) if w not in occupied)
    run_gates(gates, bits, True)
    return got, dirty, bool(np.array_equal(bits, start))


def check(old_entry, old_gates, key, n, seed):
    label, builder, ref, kind = REPLACEMENTS[key]
    p, args, outs = builder()
    gates = array_gates(p)
    args = [list(a) for a in args]
    outs = [list(o) for o in outs]
    assert [len(a) for a in args] == [len(a) for a in old_entry["args"]], (
        "argument arity/width differs"
    )
    assert [len(o) for o in outs] == [len(o) for o in old_entry["outs"]], "output width differs"
    r = random.Random(seed)
    rows = argument_words(kind, len(args), r, n)
    for i, words in enumerate(rows):
        init = [0, MASK, r.getrandbits(W)][i % 3]
        new, dirty, back = run(gates, p.qubits, args, outs, words, init)
        old, old_dirty, old_back = run(
            old_gates,
            old_entry["resources"]["qubits"],
            old_entry["args"],
            old_entry["outs"],
            words,
            init,
        )
        want = init ^ (ref(*words) & MASK)
        if new != old:
            return dict(ok=False, why="differs from archived leaf", words=words, init=init)
        if new[1] != want or new[0] != words:
            return dict(ok=False, why="differs from reference", words=words, init=init)
        if dirty or not back:
            return dict(ok=False, why="dirty scratch or inverse", words=words)
        assert not old_dirty and old_back
    return dict(
        ok=True,
        cases=len(rows),
        label=label,
        qubits=p.qubits,
        ccx=int((gates[:, 0] == 3).sum()),
        toffoli_depth=leaf_toffoli_depth(gates, p.qubits),
        old_qubits=old_entry["resources"]["qubits"],
        old_ccx=old_entry["resources"]["ccx"],
        old_toffoli_depth=leaf_toffoli_depth(old_gates, old_entry["resources"]["qubits"]),
        gate_sha256=hashlib.sha256(gates.tobytes()).hexdigest(),
    )


def main(leaf_dir, out, n=300, keys=None):
    leaf_dir, rows = Path(leaf_dir), {}
    for key in keys.split(",") if keys else REPLACEMENTS:
        entry = json.loads((leaf_dir / f"{key}.json").read_text())
        old = np.load(leaf_dir / entry["gate_file"])
        rows[key] = check(entry, old, key, int(n), int(key[:8], 16))
        print(key, json.dumps(rows[key]), flush=True)
    Path(out).write_text(json.dumps(rows, indent=1) + "\n")


if __name__ == "__main__":
    main(*sys.argv[1:])
