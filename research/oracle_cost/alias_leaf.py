"""Step 3 (branch oracle-cost): low-depth select-swap table lookup for the alias loader.

Clean XOR interface, like every compiled lookup leaf: out_c ^= table[address mod 2^q][c] for the
three
columns (keep, own bin, alias bin), with every private wire returned to zero.

Lowering (select-swap / QROAM, Low-Kliuchnikov-Schaeffer style, made low-depth):
  1. one-hot decoder of the high m = q - s address bits: a binary tree of Toffolis, one Toffoli
  layer per
     address bit, each address bit fanned out (CX tree) so no control is shared inside a layer;
  2. load: every flag XORs the k = 2^s rows of its block into k workspace words (CX only);
  3. swap network on the low s bits: s layers of controlled swaps (fanned-out controls) bring word
  lo to slot 0;
  4. copy slot 0 into the three output registers (CX);
  5. literal inverse of steps 1-3.
Toffolis per call: 2 * ((2^m - 2) + (k - 1) * b), b = p + 2q data bits. Toffoli depth 2 * ((m - 1) +
s).

Gates are built directly as an int32 (n, 4) array in the repository's leaf format:
kind 1 X(a), kind 2 CX(a -> b), kind 3 CCX(a, b -> c).
"""

import numpy as np

LOWERING = "oracle-cost-select-swap-lookup-v1"
W = 72


class Alloc:
    def __init__(self, start):
        self.next = start

    def take(self, n):
        out = np.arange(self.next, self.next + n, dtype=np.int64)
        self.next += n
        return out


def _fan(rows, source, copies):
    """CX doubling tree: copies[0] ^= source, then each existing copy feeds a new one."""
    rows.append(np.array([[2, source, copies[0], 0]]))
    have = 1
    while have < len(copies):
        n = min(have, len(copies) - have)
        rows.append(
            np.stack([np.full(n, 2), copies[:n], copies[have : have + n], np.zeros(n, int)], 1)
        )
        have += n


def build_select_swap_lookup(table, q_bits, s_bits, col_bits):
    """table: list of rows (tuples of nonnegative ints); col_bits: bit width of each column."""
    table = np.asarray(table, dtype=np.int64)
    n_rows, n_cols = table.shape
    assert n_rows == 1 << q_bits and len(col_bits) == n_cols <= 3
    for c, wbits in enumerate(col_bits):
        assert table[:, c].min() >= 0 and int(table[:, c].max()) < (1 << wbits)
    m, k = q_bits - s_bits, 1 << s_bits
    b = sum(col_bits)
    address = np.arange(0, W)
    outs = [np.arange(W * (1 + c), W * (2 + c)) for c in range(n_cols)]
    al = Alloc(W * (1 + n_cols))
    rows = []
    # 1. decoder of the high bits a_t = address[s + t]
    hi = address[s_bits:q_bits]
    levels = []
    g = al.take(2)
    rows.append(np.array([[2, hi[0], g[1], 0], [1, g[0], 0, 0], [2, hi[0], g[0], 0]]))
    levels.append(g)
    for t in range(1, m):
        prev = levels[-1]
        n = len(prev)
        copies = al.take(n)
        _fan(rows, hi[t], copies)
        new = al.take(2 * n)
        rows.append(np.stack([np.full(n, 3), prev, copies, new[n:]], 1))
        rows.append(np.stack([np.full(n, 2), prev, new[:n], np.zeros(n, int)], 1))
        rows.append(np.stack([np.full(n, 2), new[n:], new[:n], np.zeros(n, int)], 1))
        levels.append(new)
    decoder_len = sum(len(r) for r in rows)
    flags = levels[-1] if m else None
    assert flags is not None and len(flags) == 1 << m
    # 2. load: workspace slot j, data bit beta
    work = al.take(k * b).reshape(k, b)
    shifts = np.cumsum([0] + list(col_bits[:-1]))
    packed_bits = np.zeros((n_rows, b), dtype=bool)
    for c, wbits in enumerate(col_bits):
        for j in range(wbits):
            packed_bits[:, shifts[c] + j] = (table[:, c] >> j) & 1
    r_idx, beta = np.nonzero(packed_bits)
    hi_val, slot = r_idx >> s_bits, r_idx & (k - 1)
    load = np.stack(
        [np.full(len(r_idx), 2), flags[hi_val], work[slot, beta], np.zeros(len(r_idx), int)], 1
    )
    rows.append(load)
    load_len = len(load)
    # 3. swap network on the low bits l_t = address[t]
    for t in range(s_bits):
        lefts = np.arange(0, k, 1 << (t + 1))
        x = work[lefts].reshape(-1)
        y = work[lefts + (1 << t)].reshape(-1)
        copies = al.take(len(x))
        _fan(rows, address[t], copies)
        z = np.zeros(len(x), int)
        rows.append(np.stack([np.full(len(x), 2), y, x, z], 1))
        rows.append(np.stack([np.full(len(x), 3), copies, x, y], 1))
        rows.append(np.stack([np.full(len(x), 2), y, x, z], 1))
    compute = np.concatenate(rows).astype(np.int32)
    # 4. copy slot 0 out
    copy = []
    for c, wbits in enumerate(col_bits):
        for j in range(wbits):
            copy.append([2, work[0, shifts[c] + j], outs[c][j], 0])
    gates = np.concatenate([compute, np.asarray(copy, dtype=np.int32), compute[::-1]])
    info = dict(
        m=m,
        k=k,
        b=b,
        decoder_len=decoder_len,
        load_len=load_len,
        swap_len=len(compute) - decoder_len - load_len,
        flags=flags,
        work=work,
    )
    return gates, al.next, [address], outs, info
