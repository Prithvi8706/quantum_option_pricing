"""Step 2d (branch oracle-cost): low-Toffoli-depth replacements for serial leaves of the B8x52
source.

Each builder emits the same clean-XOR map as the leaf it replaces, on the same native interface
(arguments unchanged, output XOR f(args), every private wire back to zero), using only X, CX and
CCX.
The depth savings come from three standard moves and no new arithmetic:
  * fan-out: a control bit that gates a whole word (shift count bit, select flag, sign) is first
    copied
    into one wire per position with a CX doubling tree, so the CCX gates of one stage run in one
    layer;
  * prefix carries: comparators and adders use a log-depth (generate, propagate) network
    (carry_lookahead.prefix_pairs / _compose) instead of a Cuccaro ripple;
  * exact power-of-two constants: c = 2^37 is an arithmetic right shift by 3 (CX only) and
    c = -2^41 is -2x, whose bits are x shifted XOR a prefix OR (log depth).
Exactness is checked by check_lowdepth.py against the archived leaf (differential) and a reference
map.
"""

from research.controlled_source_completion.carry_lookahead import _compose
from research.journal_sprint.reversible_fixed_point import Program, copy

LOWERING = "oracle-cost-lowdepth-v1"


def fan_out(program, source, copies):
    """copies[i] ^= source for every i, CX doubling tree; reverse the returned span to clear."""
    start = len(program.gates)
    program.gate(source, copies[0])
    filled = 1
    while filled < len(copies):
        for j in range(min(filled, len(copies) - filled)):
            program.gate(copies[j], copies[filled + j])
        filled *= 2
    return start, len(program.gates)


def unfan(program, span):
    start, end = span
    program.gates.extend(program.gates[i] for i in range(end - 1, start - 1, -1))


def build_fanout_shift(width=72, fraction_bits=40, count_bits=7):
    """Same map as narrow_shift.build_narrow_shift (signed-count barrel), with fanned controls."""
    program = Program(compact=True)
    data, count, output = (program.register(width) for _ in range(3))
    work = program.register(width)
    magnitude = program.register(count_bits)
    carries = program.register(count_bits - 1) if count_bits > 1 else ()
    fill = program.register(1)[0]
    half = width // 2
    sign_copies = program.register(half)
    bit_copies = program.register(width)
    differences = program.register(width)
    sign = count[count_bits - 1]
    start = len(program.gates)
    copy(program, data, work)
    fan_out(program, sign, sign_copies)

    def conditional_reverse(word):
        for bit in range(half):
            low, high = word[bit], word[-1 - bit]
            program.gate(low, high)
            program.gate(sign_copies[bit], high, low)
            program.gate(low, high)

    conditional_reverse(work)
    program.gate(count[0], magnitude[0])
    for bit in range(1, count_bits):
        previous = sign if bit == 1 else carries[bit - 2]
        carry = carries[bit - 1]
        program.gate(previous, carry)
        program.gate(previous, count[bit - 1], carry)
        program.gate(count[bit], magnitude[bit])
        program.gate(sign, magnitude[bit])
        program.gate(carry, magnitude[bit])
    program.gate(sign, data[-1], fill)
    for bit in range(count_bits):
        distance = 1 << bit
        following = program.register(width)
        span = fan_out(program, magnitude[bit], bit_copies)
        # Three phases (all difference CX, one CCX layer, undo CX) rather than position by position:
        # the gates commute (each position owns its target and difference wire, sources are read
        # only),
        # and the shared fill wire then never chains the positions through the CX level merge.
        sources = [(work[p], work[p - distance] if p >= distance else fill) for p in range(width)]
        for position, (old, shifted) in enumerate(sources):
            program.gate(old, following[position])
            program.gate(old, differences[position])
            program.gate(shifted, differences[position])
        for position in range(width):
            program.gate(bit_copies[position], differences[position], following[position])
        for position, (old, shifted) in enumerate(sources):
            program.gate(shifted, differences[position])
            program.gate(old, differences[position])
        unfan(program, span)
        work = following
    conditional_reverse(work)
    end = len(program.gates)
    copy(program, work, output)
    program.undo(start, end)
    return program, [data, count], [output]


def build_fanout_select(width=72):
    """out ^= (flag ? a : b) with flag = bit 0 of the first argument (primitives.select)."""
    program = Program(compact=True)
    flags, a, b = (program.register(width) for _ in range(3))
    out = program.register(width)
    copies = program.register(width)
    span = fan_out(program, flags[0], copies)
    for i in range(width):
        program.gate(b[i], out[i])
        program.gate(copies[i], a[i], out[i])
        program.gate(copies[i], b[i], out[i])
    unfan(program, span)
    return program, [flags, a, b], [out]


def build_fanout_positive(width=72):
    """out ^= max(signed(x), 0) (reversible_fixed_point.positive_part)."""
    program = Program(compact=True)
    x, out = program.register(width), program.register(width)
    copies = program.register(width - 1)
    sign = x[-1]
    program.gate(sign)
    span = fan_out(program, sign, copies)
    for i in range(width - 1):
        program.gate(copies[i], x[i], out[i])
    unfan(program, span)
    program.gate(sign)
    return program, [x], [out]


def _reduce_pairs(program, pairs):
    """Single (G, P) for the whole low-to-high interval, balanced tree of _compose nodes."""
    pairs = list(pairs)
    while len(pairs) > 1:
        nxt = [_compose(program, pairs[i + 1], pairs[i]) for i in range(0, len(pairs) - 1, 2)]
        if len(pairs) % 2:
            nxt.append(pairs[-1])
        pairs = nxt
    return pairs[0]


def build_prefix_lt(width=72):
    """out[0] ^= signed(a) < signed(b); other output bits untouched (primitives 'lt')."""
    program = Program(compact=True)
    a, b, out = (program.register(width) for _ in range(3))
    inverted = program.register(width)
    propagate, generate = program.register(width), program.register(width)
    program.gate(a[-1])
    program.gate(b[-1])
    start = len(program.gates)
    for i in range(width):
        program.gate(inverted[i])
        program.gate(b[i], inverted[i])
        program.gate(a[i], propagate[i])
        program.gate(inverted[i], propagate[i])
        program.gate(a[i], inverted[i], generate[i])
    g, p = _reduce_pairs(program, list(zip(generate, propagate)))
    end = len(program.gates)
    # carry out of a + ~b + 1 is G XOR P (carry in 1); a < b unsigned iff that carry is 0
    program.gate(g, out[0])
    program.gate(p, out[0])
    program.gate(out[0])
    program.undo(start, end)
    program.gate(a[-1])
    program.gate(b[-1])
    return program, [a, b], [out]


def build_shift_right_cmul(width=72, shift=3):
    """out ^= floor(signed(x) * 2^(F - shift) / 2^F) = arithmetic shift right; c = 2^37 at F =
    40."""
    program = Program(compact=True)
    x, out = program.register(width), program.register(width)
    for j in range(width):
        program.gate(x[min(j + shift, width - 1)], out[j])
    return program, [x], [out]


def prefix_and(program, bits):
    """Out-of-place inclusive prefix ANDs (Brent-Kung); returns one wire per prefix."""
    nodes = list(bits)
    count = len(nodes)

    def node(high, low):
        wire = program.register(1)[0]
        program.gate(high, low, wire)
        return wire

    distance = 1
    while distance < count:
        prev = nodes
        nodes = prev.copy()
        for i in range(2 * distance - 1, count, 2 * distance):
            nodes[i] = node(prev[i], prev[i - distance])
        distance *= 2
    distance //= 4
    while distance >= 1:
        prev = nodes
        nodes = prev.copy()
        for i in range(3 * distance - 1, count, 2 * distance):
            nodes[i] = node(prev[i], prev[i - distance])
        distance //= 2
    return nodes


def build_negate_double_cmul(width=72):
    """out ^= (-2 signed(x)) mod 2^width, i.e. floor(signed(x) * -2^41 / 2^40) at F = 40.

    With y = 2x, -y has bit i = y_i XOR OR(y_0..y_{i-1}); here that is x_{i-1} XOR OR(x_0..x_{i-2}).
    The prefix OR is NOT of a prefix AND over complemented copies.
    """
    program = Program(compact=True)
    x, out = program.register(width), program.register(width)
    complement = program.register(width - 2)
    start = len(program.gates)
    for j in range(width - 2):
        program.gate(complement[j])
        program.gate(x[j], complement[j])
    zeros = prefix_and(program, complement)  # zeros[k] = AND(~x_0..~x_k) = NOT OR(x_0..x_k)
    end = len(program.gates)
    for i in range(1, width):
        program.gate(x[i - 1], out[i])
        if i >= 2:
            program.gate(zeros[i - 2], out[i])
            program.gate(out[i])
    program.undo(start, end)
    return program, [x], [out]


def fan_partial_products(program, args):
    """Same map, with every partial product CCX(a_j, b_i, v) reading its own copies of a_j and b_i.

    The archived CSA multipliers read each operand bit in up to one CCX per partial product, so
    under
    the depth convention their partial-product plane is as deep as an operand is wide. Here each
    (a_j, b_i)
    pair gets a private copy of a_j and of b_i, filled by a CX doubling tree before the compute and
    cleared
    by the reversed tree after the literal inverse; the inverse's partial products reuse the same
    copies.
    Every other gate is unchanged, so the map and all private wires are as in the source program.
    """
    from research.controlled_source_completion.primitives import array_gates

    rows = array_gates(program).tolist()
    left, right = set(args[0]), set(args[1])
    pairs = []
    for kind, c1, c2, _ in rows:
        if kind == 3 and ((c1 in left and c2 in right) or (c1 in right and c2 in left)):
            pair = (c1, c2) if c1 in left else (c2, c1)
            if pair not in pairs:
                pairs.append(pair)
    fanned = Program(compact=True)
    fanned.register(program.qubits)
    copy_of = {}
    users = {}
    for pair in pairs:
        wires = fanned.register(2)
        copy_of[pair] = wires
        users.setdefault(pair[0], []).append(wires[0])
        users.setdefault(pair[1], []).append(wires[1])
    spans = [fan_out(fanned, source, copies) for source, copies in users.items()]
    for kind, c1, c2, t in rows:
        if kind == 3 and (c1, c2) in copy_of:
            fanned.gate(*copy_of[(c1, c2)], t)
        elif kind == 3 and (c2, c1) in copy_of:
            x, y = copy_of[(c2, c1)]
            fanned.gate(y, x, t)
        else:
            fanned.gate(*(c1, c2, t)[:kind])
    for span in reversed(spans):
        unfan(fanned, span)
    return fanned


def _full_adder(program, x, y, z, last):
    summed = program.register(1)[0]
    program.gate(x, summed)
    program.gate(y, summed)
    carry = None
    if not last:
        carry = program.register(1)[0]
        program.gate(x, y, carry)  # xy and (x XOR y)z are disjoint, so XOR is majority
        program.gate(summed, z, carry)
    program.gate(z, summed)
    return summed, carry


def wallace_reduce(program, columns):
    """Reduce every column to at most two bits, keeping all old wires (exact literal cleanup later).

    The archived loop applies 3:2 compressors only while some column exceeds two bits. Once the
    heights
    are 3 and 2, each layer moves one carry one column up, so its tail is a ripple across the
    product
    (about two Toffoli layers per column). Here the 3:2 layers stop at height 3, and one last layer
    puts a
    full adder on every height-3 column and a half adder on every height-2 column: each column then
    holds
    its own sum and at most one incoming carry. Carries out of the top column vanish modulo 2^n.
    """
    n = len(columns)
    while max(map(len, columns)) > 3:
        following = [[] for _ in range(n)]
        for column, values in enumerate(columns):
            consumed = 0
            for offset in range(0, len(values) - 2, 3):
                summed, carry = _full_adder(program, *values[offset : offset + 3], column + 1 == n)
                if carry is not None:
                    following[column + 1].append(carry)
                following[column].append(summed)
                consumed = offset + 3
            following[column].extend(values[consumed:])
        columns = following
    following = [[] for _ in range(n)]
    for column, values in enumerate(columns):
        last = column + 1 == n
        if len(values) == 3:
            summed, carry = _full_adder(program, *values, last)
        elif len(values) == 2:
            x, y = values
            summed = program.register(1)[0]
            program.gate(x, summed)
            program.gate(y, summed)
            carry = None
            if not last:
                carry = program.register(1)[0]
                program.gate(x, y, carry)
        else:
            following[column].extend(values)
            continue
        following[column].append(summed)
        if carry is not None:
            following[column + 1].append(carry)
    assert max(map(len, following)) <= 2
    return following


def _finish(program, columns, n, fraction_bits, width, start, out):
    """Two rows to the output: prefix carries computed once and XORed straight into the output.

    The archived leaves embed a complete clean adder (compute, product copy, its own inverse) inside
    the
    compute that the leaf then inverts again, so the final add is paid four times; here it is
    computed
    once in the compute section and cleared by the leaf's literal inverse. Carry into bit i is
    G[i-1:0].
    """
    from research.controlled_source_completion.carry_lookahead import prefix_pairs

    columns = wallace_reduce(program, columns)
    left, right = program.register(n), program.register(n)
    for column, values in enumerate(columns):
        if values:
            program.gate(values[0], left[column])
        if len(values) == 2:
            program.gate(values[1], right[column])
    propagate, generate = program.register(n), program.register(n - 1)
    for i in range(n):
        program.gate(left[i], propagate[i])
        program.gate(right[i], propagate[i])
        if i < n - 1:
            program.gate(left[i], right[i], generate[i])
    prefixes = prefix_pairs(program, list(zip(generate, propagate[: n - 1])), "brent-kung")
    end = len(program.gates)
    for k, target in enumerate(out):
        bit = fraction_bits + k
        program.gate(propagate[bit], target)
        if bit:
            program.gate(prefixes[bit - 1][0], target)
    program.undo(start, end)


def build_wallace_multiplier(width=72, fraction_bits=40, active=None):
    """Same map as prefix_multiplier (active None) or range_multiplier (active = [left, right]
    signed
    operand widths, under that leaf's proved contract): fanned partial products + wallace_reduce."""
    if active is None:
        from research.controlled_source_completion.prefix_multiplier import signed_partial_terms

        terms, correction = signed_partial_terms(width, fraction_bits)
    else:
        from research.controlled_source_completion.range_multiplier import (
            signed_range_partial_terms,
        )

        terms, correction = signed_range_partial_terms(width, fraction_bits, *active)
    n = width + fraction_bits
    program = Program(compact=True)
    a, b, out = (program.register(width) for _ in range(3))
    columns = [[] for _ in range(n)]
    start = len(program.gates)
    users = {}
    copies = []
    for j, i, _, _ in terms:
        pair = program.register(2)
        copies.append(pair)
        users.setdefault(a[j], []).append(pair[0])
        users.setdefault(b[i], []).append(pair[1])
    for source, wires in users.items():
        fan_out(program, source, wires)
    for (j, i, column, negative), (ca, cb) in zip(terms, copies):
        value = program.register(1)[0]
        if negative:
            program.gate(value)
        program.gate(ca, cb, value)
        columns[column].append(value)
    for column in range(n):
        if (correction >> column) & 1:
            value = program.register(1)[0]
            program.gate(value)
            columns[column].append(value)
    _finish(program, columns, n, fraction_bits, width, start, out)
    return program, [a, b], [out]


def build_wallace_constant_multiplier(
    width, fraction_bits, coefficient, strategy="signed-digit-prefix-carry-save"
):
    """Same map as prefix_constant_multiplier (floor(signed(x) c / 2^f), full domain),
    wallace_reduce."""
    from research.controlled_source_completion.prefix_constant_multiplier import (
        signed_constant_partial_terms,
    )

    terms, correction = signed_constant_partial_terms(width, fraction_bits, coefficient, strategy)
    n = width + fraction_bits
    program = Program(compact=True)
    x, out = program.register(width), program.register(width)
    columns = [[] for _ in range(n)]
    start = len(program.gates)
    for index, column, negative in terms:
        value = program.register(1)[0]
        if negative:
            program.gate(value)
        program.gate(x[index], value)
        columns[column].append(value)
    for column in range(n):
        if (correction >> column) & 1:
            value = program.register(1)[0]
            program.gate(value)
            columns[column].append(value)
    _finish(program, columns, n, fraction_bits, width, start, out)
    return program, [x], [out]
