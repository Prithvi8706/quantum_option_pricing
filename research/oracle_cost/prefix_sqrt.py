"""Step 2: non-restoring root with an out-of-place prefix (carry-lookahead) add in every stage.

Same recurrence, registers, interface and contract as
research/controlled_source_completion/nonrestoring_sqrt.py (A11). The only change: stage s writes
next_remainder = (4*R + digit pair + operand) mod 2**r out of place with a Brent-Kung or Kogge-Stone
prefix adder (research/controlled_source_completion/carry_lookahead.prefix_pairs) instead of copying
4*R + digits into next_remainder and adding the operand with a ripple (Cuccaro) add. The shifted
value
and the prefix scratch live in one pool that is cleared and reused every stage.
"""

from research.controlled_source_completion.carry_lookahead import prefix_pairs
from research.controlled_source_completion.nonrestoring_sqrt import leaf_spec as a11_leaf_spec
from research.journal_sprint.reversible_fixed_point import Program, copy

LOWERING = "unsigned-nonrestoring-sqrt-signed-remainder-prefix-add-v1"


class _Pool:
    """Program proxy: register() hands out wires from a fixed zeroed pool; gate()/undo() pass
    through."""

    def __init__(self, program, wires):
        self.p, self.wires, self.used = program, wires, 0

    def register(self, width):
        if self.used + width > len(self.wires):
            raise ValueError("pool exhausted")
        out = tuple(self.wires[self.used : self.used + width])
        self.used += width
        return out

    def gate(self, *bits):
        self.p.gate(*bits)

    @property
    def gates(self):
        return self.p.gates


def _stage_need(r, variant):
    probe = Program(compact=False)
    pool = _Pool(probe, list(range(10**6)))
    probe.qubits = 10**6
    pairs = [(900000 + 2 * i, 900001 + 2 * i) for i in range(r - 1)]
    prefix_pairs(pool, pairs, variant)
    return pool.used + r + r + (r - 1)  # prefix nodes + shifted + P + G


def leaf_spec(width=72, fraction_bits=40, active_bits=46, variant="brent-kung", keep_stages=False):
    base = a11_leaf_spec(width, fraction_bits, active_bits)
    algorithm = f"signed-remainder-prefix-add-{variant}" + (
        "-kept-stage-scratch" if keep_stages else ""
    )
    return dict(base, algorithm=algorithm, lowering=LOWERING, variant=variant)


def build_prefix_sqrt(
    width=72, fraction_bits=40, active_bits=46, variant="brent-kung", keep_stages=False
):
    """keep_stages: give every stage its own operand and pool and clear them only in the leaf's
    final
    literal inverse, instead of undoing each stage's adder right after it is used. Same gates per
    stage,
    no per-stage inverse on the critical path, more qubits."""
    spec = leaf_spec(width, fraction_bits, active_bits, variant, keep_stages)
    k, r = spec["result_bits"], spec["remainder_bits"]
    p = Program(compact=True)
    argument, output = p.register(width), p.register(width)
    roots = p.register(k)
    remainders = [p.register(r) for _ in range(k + 1)]
    operand = p.register(r)
    pool_wires = list(p.register(_stage_need(r, variant)))
    start = len(p.gates)
    for stage in range(k):
        position = k - 1 - stage
        previous, nxt = remainders[stage : stage + 2]
        if keep_stages and stage:
            operand = p.register(r)
            pool_wires = list(p.register(_stage_need(r, variant)))
        pool = _Pool(p, pool_wires)
        shifted = pool.register(r)
        stage_start = len(p.gates)
        for bit in range(r - 2):
            p.gate(previous[bit], shifted[bit + 2])
        for bit in (0, 1):
            source = 2 * position + bit - fraction_bits
            if 0 <= source < active_bits:
                p.gate(argument[source], shifted[bit])
        p.gate(operand[0])
        p.gate(operand[1])
        for bit in range(2, r):
            p.gate(operand[bit])
            p.gate(previous[-1], operand[bit])
            root_bit = position + bit - 1
            if root_bit < k:
                p.gate(roots[root_bit], operand[bit])
        propagate, generate = pool.register(r), pool.register(r - 1)
        for i in range(r):
            p.gate(shifted[i], propagate[i])
            p.gate(operand[i], propagate[i])
            if i < r - 1:
                p.gate(shifted[i], operand[i], generate[i])
        prefixes = prefix_pairs(pool, list(zip(generate, propagate[: r - 1])), variant)
        compute_stop = len(p.gates)
        for i in range(r):
            p.gate(propagate[i], nxt[i])
            if i:
                p.gate(prefixes[i - 1][0], nxt[i])
        if not keep_stages:
            p.undo(
                stage_start, compute_stop
            )  # clears prefixes, G, P, operand and shifted; pool is zero again
        p.gate(roots[position])
        p.gate(nxt[-1], roots[position])
    stop = len(p.gates)
    copy(p, roots, output[:k])
    p.undo(start, stop)
    return p, [argument], [output]
