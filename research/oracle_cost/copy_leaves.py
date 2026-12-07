"""Copies charged, redesign (branch oracle-cost, Dec 7): the leaves that bind once fan-out copies
are charged.

copy_charged.py priced every CX onto |0> (a copy) and its mirror erase. Under that price the binding
layers sit in
the prefix adders, the Wallace multipliers, the lookup decoders and the shift. Each builder here
emits the same clean
XOR map as the leaf it replaces, with the same argument and output wires, but writes fewer copies or
lets them run in
parallel. Every change removes gates or moves them onto separate wires; none only reorders a copy so
that it lands
on a wire that already holds a value (that would change the label the price reads, not the work).
  * prefix node in place (Brent-Kung and the lt reduction tree): G = Gh XOR Ph Gl is written into
    the Gh wire, so the
    copy CX(Gh -> G) disappears (Brent-Kung never reads a node it overwrites in the same stage; the
    overwritten Gh is
    read by nothing later). P = Ph AND Pl stays a fresh wire.
  * Wallace full adder in place, one Toffoli (Cuccaro MAJ form): y <- x XOR y, z <- x XOR z, a fresh
    carry
    = x XOR (x XOR y)(x XOR z), then z <- x XOR y XOR z (no fresh sum wire, so no copy of x; the
    archived adder used
    two Toffolis); half adder y <- x XOR y after its carry Toffoli. The two final rows are used
    where they lie (no copy into left/right
    registers) and the propagate bit is written in place, r <- l XOR r, after the generate Toffoli
    read r.
  * lt: the propagate bit is written in place into the inverted-b wire after the generate Toffoli.
  * lookup decoder (forward select-swap leaf and the unlookup decoders): the low child is written in
    place,
    prev <- prev XOR (prev AND a_t), instead of copying prev into a fresh wire and XORing the high
    child.
  * shift: every stage gets its own copy register of its count bit and its own difference register,
    so the seven
    fan-outs run in parallel at the start and the seven clears at the end, instead of one shared
    register that
    forces fan, stage, clear, fan, ... in sequence.
The arguments are never written (as before). Inputs are compared against the stored step 5 leaf by
lanes.
"""

import contextlib

import numpy as np

from research.journal_sprint.reversible_fixed_point import Program, copy
from research.oracle_cost import alias_leaf as AL  # noqa: N812
from research.oracle_cost import lowdepth_leaves as LD  # noqa: N812
from research.oracle_cost import step4_narrow as S4  # noqa: N812
from research.oracle_cost import unlookup as UL  # noqa: N812

W = 72


# ---------------------------------------------------------------- prefix nodes in place


def compose_ip(program, high, low):
    """(G, P) of high:low with G written into the Gh wire: G = Gh XOR (Ph AND Gl), P = Ph AND Pl
    (fresh)."""
    gh, ph = high
    gl, pl = low
    propagate = program.register(1)[0]
    program.gate(
        ph, pl, propagate
    )  # P first: the P chain needs no G, so it runs one layer ahead of the G chain
    program.gate(ph, gl, gh)
    return gh, propagate


def prefix_pairs_ip(program, pairs, variant="brent-kung"):
    """carry_lookahead.prefix_pairs (Brent-Kung) with compose_ip. In every stage the written indices
    and the read
    low indices are disjoint, and an overwritten G is never read again, so in-place nodes give the
    same prefixes."""
    assert variant == "brent-kung"
    pairs = list(pairs)
    count = len(pairs)
    distance = 1
    while distance < count:
        previous = pairs
        pairs = previous.copy()
        written = set(range(2 * distance - 1, count, 2 * distance))
        assert not written & {i - distance for i in written}
        for index in sorted(written):
            pairs[index] = compose_ip(program, previous[index], previous[index - distance])
        distance *= 2
    distance //= 4
    while distance >= 1:
        previous = pairs
        pairs = previous.copy()
        written = set(range(3 * distance - 1, count, 2 * distance))
        assert not written & {i - distance for i in written}
        for index in sorted(written):
            pairs[index] = compose_ip(program, previous[index], previous[index - distance])
        distance //= 2
    return pairs


def reduce_pairs_ip(program, pairs):
    pairs = list(pairs)
    while len(pairs) > 1:
        nxt = [compose_ip(program, pairs[i + 1], pairs[i]) for i in range(0, len(pairs) - 1, 2)]
        if len(pairs) % 2:
            nxt.append(pairs[-1])
        pairs = nxt
    return pairs[0]


# ---------------------------------------------------------------- narrow add / sub / lt


def build_narrow_addsub_ip(op, w):
    """step4_narrow.build_narrow_addsub with in-place prefix nodes (same map, same wires for a, b,
    out)."""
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
        if index < w - 1:
            program.gate(a[index], second[index], generate[index])
    prefixes = prefix_pairs_ip(program, list(zip(generate, propagate[: w - 1])))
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


def build_prefix_lt_ip(width):
    """lowdepth_leaves.build_prefix_lt with the propagate bit in place (inverted <- a XOR NOT b) and
    in-place
    reduction nodes."""
    program = Program(compact=True)
    a, b, out = (program.register(width) for _ in range(3))
    inverted = program.register(width)
    generate = program.register(width)
    program.gate(a[-1])
    program.gate(b[-1])
    start = len(program.gates)
    for i in range(width):
        program.gate(inverted[i])
        program.gate(b[i], inverted[i])
        program.gate(a[i], inverted[i], generate[i])
        program.gate(a[i], inverted[i])  # inverted now holds the propagate bit a XOR NOT b
    g, p = reduce_pairs_ip(program, list(zip(generate, inverted)))
    end = len(program.gates)
    program.gate(g, out[0])
    program.gate(p, out[0])
    program.gate(out[0])
    program.undo(start, end)
    program.gate(a[-1])
    program.gate(b[-1])
    return program, [a, b], [out]


def build_narrow_lt_ip(w):
    """step4_narrow.build_narrow_lt on build_prefix_lt_ip (same remapping onto 72-wire
    registers)."""
    saved = LD.build_prefix_lt
    LD.build_prefix_lt = build_prefix_lt_ip
    try:
        return S4.build_narrow_lt(w)
    finally:
        LD.build_prefix_lt = saved


# ---------------------------------------------------------------- Wallace multipliers


def full_adder_ip(program, x, y, z, last):
    """One Toffoli (Cuccaro MAJ form, fresh carry): y <- x^y, z <- x^z, carry = x ^ (x^y)(x^z) =
    maj(x, y, z),
    then z <- y ^ z ^ x = x^y^z. The CX(x -> carry) follows the Toffoli so the carry wire holds
    exactly the AND
    when the uncompute reaches it (a measured uncompute, step6_mbu)."""
    carry = None
    if last:
        program.gate(x, y)
        program.gate(y, z)
        return z, carry
    program.gate(x, y)
    program.gate(x, z)
    carry = program.register(1)[0]
    program.gate(y, z, carry)
    program.gate(x, carry)
    program.gate(y, z)
    program.gate(x, z)
    return z, carry


def half_adder_ip(program, x, y, last):
    carry = None
    if not last:
        carry = program.register(1)[0]
        program.gate(x, y, carry)
    program.gate(x, y)
    return y, carry


def wallace_reduce_ip(program, columns):
    """lowdepth_leaves.wallace_reduce with in-place adders (same column schedule, same final
    heights)."""
    n = len(columns)
    while max(map(len, columns)) > 3:
        following = [[] for _ in range(n)]
        for column, values in enumerate(columns):
            consumed = 0
            for offset in range(0, len(values) - 2, 3):
                summed, carry = full_adder_ip(
                    program, *values[offset : offset + 3], column + 1 == n
                )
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
            summed, carry = full_adder_ip(program, *values, last)
        elif len(values) == 2:
            summed, carry = half_adder_ip(program, *values, last)
        else:
            following[column].extend(values)
            continue
        following[column].append(summed)
        if carry is not None:
            following[column + 1].append(carry)
    assert max(map(len, following)) <= 2
    return following


def finish_ip(program, columns, n, fraction_bits, width, start, out):
    """lowdepth_leaves._finish: rows used where they lie, propagate in place, in-place prefix
    nodes."""
    columns = wallace_reduce_ip(program, columns)
    propagate, generate = [], []
    for i, values in enumerate(columns):
        if len(values) == 2:
            left, right = values
            if i < n - 1:
                g = program.register(1)[0]
                program.gate(left, right, g)
                generate.append(g)
            program.gate(left, right)  # right now holds left XOR right
            propagate.append(right)
        else:
            propagate.append(values[0] if values else program.register(1)[0])
            if i < n - 1:
                generate.append(program.register(1)[0])  # no second row: generate is 0
    prefixes = prefix_pairs_ip(program, list(zip(generate, propagate[: n - 1])))
    end = len(program.gates)
    for k, target in enumerate(out):
        bit = fraction_bits + k
        program.gate(propagate[bit], target)
        if bit:
            program.gate(prefixes[bit - 1][0], target)
    program.undo(start, end)


@contextlib.contextmanager
def wallace_ip():
    saved = LD._finish
    LD._finish = finish_ip
    try:
        yield
    finally:
        LD._finish = saved


def build_wallace_multiplier_ip(width, fraction_bits, active):
    with wallace_ip():
        return LD.build_wallace_multiplier(width, fraction_bits, active)


def build_wallace_constant_multiplier_ip(width, fraction_bits, c):
    with wallace_ip():
        return LD.build_wallace_constant_multiplier(width, fraction_bits, c)


# ---------------------------------------------------------------- shift


def build_fanout_shift_ip(width=72, fraction_bits=40, count_bits=7):
    """lowdepth_leaves.build_fanout_shift with a private copy register and difference register per
    stage."""
    program = Program(compact=True)
    data, count, output = (program.register(width) for _ in range(3))
    work = program.register(width)
    magnitude = program.register(count_bits)
    carries = program.register(count_bits - 1) if count_bits > 1 else ()
    fill = program.register(1)[0]
    half = width // 2
    sign_copies = program.register(half)
    bit_copies = [program.register(width) for _ in range(count_bits)]
    differences = [program.register(width) for _ in range(count_bits)]
    sign = count[count_bits - 1]
    start = len(program.gates)
    copy(program, data, work)
    LD.fan_out(program, sign, sign_copies)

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
    spans = [LD.fan_out(program, magnitude[bit], bit_copies[bit]) for bit in range(count_bits)]
    clears = []
    for bit in range(count_bits):
        distance = 1 << bit
        following = program.register(width)
        diff = differences[bit]
        sources = [(work[p], work[p - distance] if p >= distance else fill) for p in range(width)]
        for position, (old, shifted) in enumerate(sources):
            program.gate(old, following[position])
            program.gate(old, diff[position])
            program.gate(shifted, diff[position])
        for position in range(width):
            program.gate(bit_copies[bit][position], diff[position], following[position])
        clears.append(
            [(shifted, old, diff[position]) for position, (old, shifted) in enumerate(sources)]
        )
        work = following
    for rows in clears:
        for shifted, old, d in rows:
            program.gate(shifted, d)
            program.gate(old, d)
    for span in reversed(spans):
        LD.unfan(program, span)
    conditional_reverse(work)
    end = len(program.gates)
    copy(program, work, output)
    program.undo(start, end)
    return program, [data, count], [output]


# ---------------------------------------------------------------- lookups


def decoder_rows_ip(rows, bits, al):
    """One-hot decoder of `bits` with the low child written in place: flags[v] = [bits == v]."""
    g = al.take(2)
    rows.append(np.array([[2, bits[0], g[1], 0], [1, g[0], 0, 0], [2, bits[0], g[0], 0]]))
    level = g
    for t in range(1, len(bits)):
        n = len(level)
        copies = al.take(n)
        AL._fan(rows, bits[t], copies)
        high = al.take(n)
        rows.append(np.stack([np.full(n, 3), level, copies, high], 1))
        rows.append(
            np.stack([np.full(n, 2), high, level, np.zeros(n, int)], 1)
        )  # level <- level AND NOT a_t
        level = np.concatenate([level, high])
    return level


def build_select_swap_lookup_ip(table, q_bits, s_bits, col_bits):
    """alias_leaf.build_select_swap_lookup with decoder_rows_ip (load, swap network and copy-out
    unchanged)."""
    table = np.asarray(table, dtype=np.int64)
    n_rows, n_cols = table.shape
    assert n_rows == 1 << q_bits and len(col_bits) == n_cols <= 3
    m, k = q_bits - s_bits, 1 << s_bits
    b = sum(col_bits)
    address = np.arange(0, W)
    outs = [np.arange(W * (1 + c), W * (2 + c)) for c in range(n_cols)]
    al = AL.Alloc(W * (1 + n_cols))
    rows = []
    flags = decoder_rows_ip(rows, address[s_bits:q_bits], al)
    assert len(flags) == 1 << m
    work = al.take(k * b).reshape(k, b)
    shifts = np.cumsum([0] + list(col_bits[:-1]))
    packed_bits = np.zeros((n_rows, b), dtype=bool)
    for c, wbits in enumerate(col_bits):
        for j in range(wbits):
            packed_bits[:, shifts[c] + j] = (table[:, c] >> j) & 1
    r_idx, beta = np.nonzero(packed_bits)
    hi_val, slot = r_idx >> s_bits, r_idx & (k - 1)
    rows.append(
        np.stack(
            [np.full(len(r_idx), 2), flags[hi_val], work[slot, beta], np.zeros(len(r_idx), int)], 1
        )
    )
    for t in range(s_bits):
        lefts = np.arange(0, k, 1 << (t + 1))
        x = work[lefts].reshape(-1)
        y = work[lefts + (1 << t)].reshape(-1)
        copies = al.take(len(x))
        AL._fan(rows, address[t], copies)
        z = np.zeros(len(x), int)
        rows.append(np.stack([np.full(len(x), 2), y, x, z], 1))
        rows.append(np.stack([np.full(len(x), 3), copies, x, y], 1))
        rows.append(np.stack([np.full(len(x), 2), y, x, z], 1))
    compute = np.concatenate(rows).astype(np.int32)
    out_copy = [
        [2, work[0, shifts[c] + j], outs[c][j], 0]
        for c, wbits in enumerate(col_bits)
        for j in range(wbits)
    ]
    gates = np.concatenate([compute, np.asarray(out_copy, dtype=np.int32), compute[::-1]])
    return gates, al.next, [address], outs, dict(m=m, k=k, b=b, flags=flags, work=work)


def decoder_ip(rows, bits, al):
    return decoder_rows_ip(rows, bits, al)


@contextlib.contextmanager
def unlookup_ip():
    saved = UL.decoder
    UL.decoder = decoder_ip
    try:
        yield
    finally:
        UL.decoder = saved
