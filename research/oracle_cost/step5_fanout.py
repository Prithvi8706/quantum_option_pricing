"""Step 5, depth cut 3 (branch oracle-cost): narrow add/sub/lt leaves with a Sklansky prefix and CX
fan-out copies.

v4's reaction-depth convention counts one layer per CCX layer and lets Cliffords merge levels
without adding one
(c11.iterate_compile.toffoli_depth). Under it two Toffolis that share a wire land in different
layers, so the step 4
Brent-Kung leaves pay for fan-out: _compose uses Ph in two Toffolis, and a prefix node read by
several later nodes
serialises them. Here every wire a stage's Toffolis read more than once is first copied with CX
(free under that
convention, undone with the rest), so each stage is one Toffoli layer, and a Sklansky prefix needs
ceil(log2 w)
stages instead of Brent-Kung's 2 log2 w - 1.

Same specs and contract as step4_narrow (operands and result in the signed w-bit interval; native
bits at or above
w - 1 take the sign of the w-bit result), a different lowering. More Toffolis per leaf: Sklansky has
about
(w/2) log2 w nodes against Brent-Kung's 2w, which raises the T supply; step5_assign chooses per
call.
"""

import hashlib
import random
from collections import Counter

from research.controlled_source_completion.primitives import array_gates
from research.journal_sprint.reversible_fixed_point import Program
from research.oracle_cost.ledger import leaf_toffoli_depth
from research.oracle_cost.step4_narrow import MASK, W, _run, narrow_words, signed

LOWERING = "oracle-cost-narrow-sklansky-fanout-v1"


def compose_stage(program, requests):
    """New (G, P) = high o low for every (high, low) request, as one Toffoli layer.

    G = Gh XOR Ph*Gl, P = Ph*Pl (as carry_lookahead._compose). Every wire a Toffoli of this stage
    reads is used by
    exactly one Toffoli: extra uses read CX copies made before the stage's first Toffoli.
    """
    uses = Counter()
    for (gh, ph), (gl, pl) in requests:
        uses[ph] += 2
        uses[gl] += 1
        uses[pl] += 1
    pool = {}
    for wire, n in uses.items():
        copies = []
        for _ in range(n - 1):
            c = program.register(1)[0]
            program.gate(wire, c)
            copies.append(c)
        pool[wire] = [wire] + copies
    take = lambda wire: pool[wire].pop()  # noqa: E731
    out = []
    for (gh, ph), (gl, pl) in requests:
        g, p = program.register(2)
        program.gate(gh, g)
        program.gate(take(ph), take(gl), g)
        program.gate(take(ph), take(pl), p)
        out.append((g, p))
    return out


def sklansky(program, pairs):
    """Inclusive low-to-high prefixes; ceil(log2 n) one-layer stages."""
    pairs = list(pairs)
    n, d = len(pairs), 1
    while d < n:
        req, idx = [], []
        for i in range(n):
            if (i // d) % 2:
                req.append((pairs[i], pairs[(i // d) * d - 1]))
                idx.append(i)
        for i, pair in zip(idx, compose_stage(program, req)):
            pairs[i] = pair
        d *= 2
    return pairs


def build_fanout_addsub(op, w):
    """|a,b,z> -> |a,b,z XOR sext_w((a +/- b) mod 2^w)> on 72-wire registers (step4_narrow
    semantics)."""
    assert op in ("add", "sub") and 2 <= w < W
    program = Program(compact=True)
    a, b = program.register(W), program.register(W)
    out = program.register(W)
    propagate = program.register(w)
    generate = program.register(w - 1)
    second = program.register(w) if op == "sub" else b[:w]
    start = len(program.gates)
    if op == "sub":
        for source, target in zip(b[:w], second):
            program.gate(target)
            program.gate(source, target)
    for index in range(w):
        program.gate(a[index], propagate[index])
        program.gate(second[index], propagate[index])
    gcopy = program.register(w - 1)  # the generate Toffolis read a and second once each
    acopy = program.register(w - 1)
    for index in range(w - 1):
        program.gate(a[index], acopy[index])
        program.gate(second[index], gcopy[index])
        program.gate(acopy[index], gcopy[index], generate[index])
    prefixes = sklansky(program, list(zip(generate, propagate[: w - 1])))
    end = len(program.gates)
    for position in range(W):
        index = min(position, w - 1)
        target = out[position]
        program.gate(propagate[index], target)
        if index:
            carry_generate, carry_propagate = prefixes[index - 1]
            program.gate(carry_generate, target)
            if op == "sub":
                program.gate(carry_propagate, target)
        elif op == "sub":
            program.gate(target)
    program.undo(start, end)
    return program, [a, b], [out]


def build_fanout_lt(w):
    """out[0] ^= signed_w(a) < signed_w(b) on 72-wire registers (as lowdepth_leaves.build_prefix_lt
    on low w bits)."""
    program = Program(compact=True)
    a, b, out = (program.register(W) for _ in range(3))
    inverted = program.register(w)
    propagate, generate = program.register(w), program.register(w)
    acopy = program.register(w)
    program.gate(a[w - 1])
    program.gate(b[w - 1])
    start = len(program.gates)
    for i in range(w):
        program.gate(inverted[i])
        program.gate(b[i], inverted[i])
        program.gate(a[i], propagate[i])
        program.gate(inverted[i], propagate[i])
        program.gate(a[i], acopy[i])
    for i in range(w):
        program.gate(acopy[i], inverted[i], generate[i])
    pairs = list(zip(generate, propagate))
    while len(pairs) > 1:
        req = [(pairs[i + 1], pairs[i]) for i in range(0, len(pairs) - 1, 2)]
        nxt = compose_stage(program, req)
        if len(pairs) % 2:
            nxt.append(pairs[-1])
        pairs = nxt
    g, p = pairs[0]
    end = len(program.gates)
    program.gate(g, out[0])
    program.gate(p, out[0])
    program.gate(out[0])
    program.undo(start, end)
    program.gate(a[w - 1])
    program.gate(b[w - 1])
    return program, [a, b], [out]


def check_fanout(op, w, n, seed):
    p, args, outs = build_fanout_lt(w) if op == "lt" else build_fanout_addsub(op, w)
    gates = array_gates(p)
    r = random.Random(seed)
    rows = narrow_words(op, w, r, n)
    for i, (x, y) in enumerate(rows):
        init = [0, MASK, r.getrandbits(W)][i % 3]
        sx, sy = signed(x), signed(y)
        want = int(sx < sy) if op == "lt" else ((sx + sy) if op == "add" else (sx - sy)) & MASK
        got_args, got, dirty, back = _run(gates, p.qubits, args, outs, (x, y), init)
        if got != init ^ want or got_args != [x, y] or dirty or not back:
            return dict(
                ok=False, op=op, w=w, words=[x, y], init=init, got=got, want=init ^ want
            ), None
    return dict(
        ok=True,
        op=op,
        w=w,
        cases=len(rows),
        qubits=p.qubits,
        ccx=int((gates[:, 0] == 3).sum()),
        toffoli_depth=leaf_toffoli_depth(gates, p.qubits),
        gate_sha256=hashlib.sha256(gates.tobytes()).hexdigest(),
    ), (p, args, outs, gates)


def exhaustive_small(op, w):
    """Every pair of signed w-bit operands (and, for add/sub, in-range result) at a small w, with
    the output
    register starting at 0 and at all ones; arguments must come back unchanged (review of
    77d0b0e4)."""
    p, args, outs = build_fanout_lt(w) if op == "lt" else build_fanout_addsub(op, w)
    gates = array_gates(p)
    lo, hi = -(1 << (w - 1)), (1 << (w - 1))
    n = 0
    for sx in range(lo, hi):
        for sy in range(lo, hi):
            res = sx < sy if op == "lt" else (sx + sy if op == "add" else sx - sy)
            if op != "lt" and not lo <= res < hi:
                continue
            want = int(res) if op == "lt" else res & MASK
            words = [sx & MASK, sy & MASK]
            for init in (0, MASK):
                got_args, got, dirty, back = _run(gates, p.qubits, args, outs, tuple(words), init)
                if got != init ^ want or got_args != words or dirty or not back:
                    return dict(ok=False, op=op, w=w, words=[sx, sy], init=init)
                n += 1
    return dict(ok=True, op=op, w=w, cases=n)
