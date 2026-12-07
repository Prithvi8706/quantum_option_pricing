"""In-place carry-save selector (branch oracle-cost, Dec 7 squeeze): step5_selector's flag from
copy_leaves' pieces.

step5_selector.build_csa_selector computes flag ^= [sel < c*Y] with a Dadda tree of fresh-wire 3:2
adders (each
adder copies x into a fresh sum wire and a fresh XOR wire) and a (G, P) tree that copies Gh into a
fresh G and Ph
into a second wire. Under the copies-charged prices those copies, not the Toffolis, set the
selector's depth.

This builder emits the same clean map on the same registers (value, uniform, flag) with the in-place
pieces that
copy_leaves.py already uses for the multipliers and the lt leaf:
  * ~sel in place: X on each uniform wire (undone at the end), constant-1 columns above b on fresh
    wires.
  * the shifted Y rows are read in place; a Y bit is copied only where a column holds more than one
    Y bit, so each
    adder has at most one read-only input, which goes in the x slot (full_adder_ip and half_adder_ip
    never write x).
  * Wallace-style 3:2 levels with full_adder_ip / half_adder_ip (one Toffoli per adder, fresh carry,
    no fresh sum).
  * the carry into the top column by a binary (G, P) reduction with compose_ip (G written into the
    Gh wire).
Everything except the flag is undone, as before. check() is step5_selector.check; exhaustive() runs
it on small
parameters and full_width() on the production parameters, so the two builders are compared on the
same cases.
Run: python -m research.oracle_cost.selector_ip [c b yb]  (prints depths of both builders under
every price)
"""

from research.journal_sprint.reversible_fixed_point import Program
from research.oracle_cost.copy_leaves import full_adder_ip, half_adder_ip

LOWERING = "oracle-cost-csa-selector-ip-v1"


def _compose(program, high, low):
    """(G, P) of high:low, None meaning the constant 0. G = Gh XOR Ph Gl (into Gh when Gh exists), P
    = Ph Pl."""
    gh, ph = high
    gl, pl = low
    p = None
    if ph is not None and pl is not None:
        p = program.register(1)[0]
        program.gate(ph, pl, p)
    if ph is None or gl is None:
        g = gh
    elif gh is None:
        g = program.register(1)[0]
        program.gate(ph, gl, g)
    else:
        program.gate(ph, gl, gh)  # Gh and Ph Gl are never both 1, so XOR is OR
        g = gh
    return g, p


def build_csa_selector_ip(word_width, y_bits, c, b):
    """flag ^= [unsigned(uniform) < c*unsigned(value[:y_bits])]; every other wire restored."""
    if not (c >= 1 and b >= 1 and 1 <= y_bits <= word_width):
        raise ValueError("bad parameters")
    p = Program(compact=True)
    value, uniform = p.register(word_width), p.register(b)
    flag = p.register(1)[0]
    shifts = [i for i in range(c.bit_length()) if (c >> i) & 1]
    n = max(b, y_bits + c.bit_length()) + 2
    start = len(p.gates)
    ro = set(value[:y_bits])  # read-only wires (the Y argument)
    cols = [[] for _ in range(n)]
    for j in range(n):  # ~sel zero-extended: in place below b, a constant 1 above
        if j < b:
            p.gate(uniform[j])
            cols[j].append(uniform[j])
        else:
            w = p.register(1)[0]
            p.gate(w)
            cols[j].append(w)
    for i in shifts:
        for j in range(y_bits):
            if i + j >= n:
                continue
            q = value[j]
            if any(x in ro for x in cols[i + j]):  # a second Y bit in this column: a writable copy
                t = p.register(1)[0]
                p.gate(q, t)
                q = t
            cols[i + j].append(q)

    def order(values):  # the read-only wire (at most one) first, so it lands in an x slot
        return sorted(values, key=lambda q: q not in ro)

    levels = 0
    while max(map(len, cols)) > 2:
        nxt = [[] for _ in range(n)]
        for j, values in enumerate(cols):
            values = order(values)
            last = j + 1 == n
            k = 0
            while len(values) - k >= 3:
                s, carry = full_adder_ip(p, *values[k : k + 3], last)
                k += 3
                nxt[j].append(s)
                if carry is not None:
                    nxt[j + 1].append(carry)
            if (
                len(values) - k == 2 and len(values) + len(nxt[j]) > 2 + k
            ):  # still too tall: half adder
                s, carry = half_adder_ip(p, *values[k : k + 2], last)
                k += 2
                nxt[j].append(s)
                if carry is not None:
                    nxt[j + 1].append(carry)
            nxt[j].extend(values[k:])
        cols = nxt
        levels += 1
    gp = []
    for values in cols[: n - 1]:
        values = order(values)
        if not values:
            gp.append((None, None))
        elif len(values) == 1:
            gp.append((None, values[0]))
        else:
            left, right = values
            g = p.register(1)[0]
            p.gate(left, right, g)
            p.gate(
                left, right
            )  # right <- left XOR right (right is writable: order() put the read-only wire first)
            gp.append((g, right))
    tree = 0
    while len(gp) > 1:
        nxt = [_compose(p, gp[k + 1], gp[k]) for k in range(0, len(gp) - 1, 2)]
        if len(gp) % 2:
            nxt.append(gp[-1])
        gp = nxt
        tree += 1
    carry = gp[0][0]
    end = len(p.gates)
    for q in cols[n - 1] + ([carry] if carry is not None else []):
        p.gate(q, flag)
    p.gate(flag)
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
