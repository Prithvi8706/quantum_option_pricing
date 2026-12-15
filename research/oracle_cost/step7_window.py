"""Step 7 (branch oracle-cost): the window state by table lookup and a phase-gradient rotation,
built and checked.

The C11 estimator prepares the P2 window state |w> = sum_{|n|<=N} w_n |n> / ||w|| on g =
ceil(log2(2N+1)) qubits
(two's complement n) with a binary tree of up to 2^g synthesised rotations, counted one after
another at 130 T each:
262,144 of the 262,488 rotations per shot at N = 100,924 (34.1M of the 34.2M overhead layers).

Here the same state is prepared level by level (Grover-Rudolph), most significant bit first. Level k
(k = 0..g-1)
rotates bit g-1-k by an angle that depends on the k bits above it:
  1. lookup: a unary-iteration table lookup (Babbush et al., PRX 8, 041015 (2018)) writes the b-bit
  angle word alpha
     of the current prefix into a data register D;
  2. rotation: H on the target, a phase e^{-+ i theta/2} applied by adding +-alpha into a
  phase-gradient register
     (Gidney, Quantum 2, 74 (2018)), H, S. This is Ry(theta) with theta = 4 pi alpha / 2^b. The +-
     is one adder:
     D and the carry-in are complemented when the target is 0 (-alpha = ~alpha + 1);
  3. the same lookup again, which clears D.
Every Toffoli that undoes an AND (unary-iteration nodes, adder carries) is turned into measured
uncompute by
step6_mbu.transform and proved there (static labels) and on lanes. The angle table is exact: masses
and angles are
computed with mpmath at 50 digits and each angle is rounded once to the nearest b-bit word (no
binary64 rounding).

Checks:
  * every level's lookup on all 2^k addresses (lanes): D equals the table word, all scratch back to
    0, no phase,
    for random, all-0 and all-1 measurement outcomes;
  * the +- adder: exhaustive at b = 4, random lanes at b = 40, sum and phase;
  * the whole preparation, end to end, as a state-vector simulation at g = 5 and g = 6 (MBU as a
    real X-basis
    measurement with random outcomes, the phase-gradient register in its exact state): the phase
    register must hold
    the predicted quantized state, the gradient register must be returned unchanged and every
    scratch wire must be 0;
  * the P2 part 4 implementation error with the new gate set, against the 4e-6 reserve, at N =
    100,924 and at the
    largest N in the P2 run (298,456).
Run: python -m research.oracle_cost.step7_window <out_dir> [b]
"""

import hashlib
import json
import math
import random
import sys
import time
from fractions import Fraction
from pathlib import Path

import mpmath as mp
import numpy as np

from research.oracle_cost import step6_mbu as M  # noqa: N812

H, CZ, Z, S = (
    4,
    5,
    6,
    8,
)  # 4, 5, 6 as in the reflection files; 8 = S (phase), free in the depth convention
N_WIN, BETA_WIN = 100924, "3.87"  # binding window cell (P2 run002, delta = 3/1000, gamma = 0)
N_MAX, C_MAX = 298456, "4.43"  # largest N and c in the P2 run002 parts 3-4 budget
T_ROT = 130
EPS_R = Fraction(1, 2**40)
PI_UP = Fraction(355, 113)  # > pi
DELTA_34 = Fraction(4, 10**6)  # P2 run002 reserve for parts 3 and 4


# ---------------------------------------------------------------- the angle table


def angle_table(g, N, beta, b, dps=50):
    """alpha[k][p]: the b-bit word of the level-k rotation for prefix p (k bits, MSB first), theta =
    4 pi alpha / 2^b.

    Exact masses (mpmath, dps digits) of the P2 taps w_n = I0(beta sqrt(1 - (n/N)^2)) for |n| < N,
    w_{+-N} = 1/2."""
    mp.mp.dps = dps
    G = 1 << g
    assert 2 * N + 1 <= G < 2 * (2 * N + 1)
    bt = mp.mpf(beta)
    w = [mp.besseli(0, bt * mp.sqrt(1 - (mp.mpf(n) / N) ** 2)) for n in range(N)] + [mp.mpf(1) / 2]
    sq = [mp.mpf(0)] * G
    for n in range(-N, N + 1):
        sq[n % G] = w[abs(n)] ** 2
    levels = [None] * (g + 1)
    levels[g] = sq
    for k in range(g - 1, -1, -1):
        m = levels[k + 1]
        levels[k] = [m[2 * p] + m[2 * p + 1] for p in range(1 << k)]
    scale = mp.mpf(2) ** b / (4 * mp.pi)
    alpha, closest_tie = [], mp.mpf(1)
    for k in range(g):
        m, row = levels[k + 1], []
        for p in range(1 << k):
            m0, m1 = m[2 * p], m[2 * p + 1]
            if m0 + m1 == 0:
                row.append(0)
                continue
            x = 2 * mp.atan2(mp.sqrt(m1), mp.sqrt(m0)) * scale
            a = int(mp.nint(x))
            closest_tie = min(closest_tie, abs(abs(x - a) - mp.mpf(1) / 2))
            row.append(a)
        alpha.append(row)
    assert closest_tie > mp.mpf(2) ** -100, "an angle sits on a rounding tie"
    amp = np.sqrt(np.array([float(v / levels[0][0]) for v in sq]))
    return alpha, amp, dict(closest_tie=float(closest_tie), max_word=max(max(r) for r in alpha))


def quantized_state(alpha, b):
    """The state the circuit prepares (float64): products of cos and sin of the rounded half
    angles."""
    amp = np.ones(1)
    for row in alpha:
        th = 4 * np.pi * np.asarray(row, dtype=np.float64) / 2.0**b
        amp = np.stack([amp * np.cos(th / 2), amp * np.sin(th / 2)], axis=1).reshape(-1)
    return amp


def table_sha(alpha, b):
    h = hashlib.sha256()
    for row in alpha:
        h.update(np.asarray(row, dtype=np.uint64).tobytes())
    h.update(str(b).encode())
    return h.hexdigest()


# ---------------------------------------------------------------- the circuit


class Layout:
    def __init__(self, g, b):
        self.g, self.b = g, b
        nxt = iter(range(10**9))
        self.P = [next(nxt) for _ in range(g)]  # phase register, P[j] = bit j of n mod 2^g
        self.U = [next(nxt) for _ in range(max(g - 2, 0))]  # unary-iteration nodes
        self.D = [next(nxt) for _ in range(b)]  # angle word
        self.GR = [next(nxt) for _ in range(b)]  # phase-gradient register
        self.C = [None] + [next(nxt) for _ in range(b - 1)]  # carries c_1..c_{b-1}
        self.cin = next(nxt)  # carry-in c_0
        self.qubits = next(nxt)


def lookup(L, k, words):
    """D ^= words[p] for the k-bit prefix p held in P[g-1..g-k] (unary iteration; every node AND is
    undone by the
    same Toffoli, so step6_mbu.transform makes each undo a measured uncompute). An involution on
    D."""
    ops = []
    addr = [L.P[L.g - 1 - lv] for lv in range(k)]

    def write(ctrl, p):
        for j in range(L.b):
            if (words[p] >> j) & 1:
                ops.append((2, ctrl, L.D[j], 0) if ctrl is not None else (1, L.D[j], 0, 0))

    def rec(ctrl, level, p):
        if level == k:
            write(ctrl, p)
            return
        a = addr[level]
        if ctrl is None:  # top bit: the address bit itself is the control
            ops.append((1, a, 0, 0))
            rec(a, level + 1, 2 * p)
            ops.append((1, a, 0, 0))
            rec(a, level + 1, 2 * p + 1)
            return
        node = L.U[level - 1]
        ops.extend([(1, a, 0, 0), (3, ctrl, a, node), (1, a, 0, 0)])  # node = ctrl AND NOT a
        rec(node, level + 1, 2 * p)
        ops.append((2, ctrl, node, 0))  # node = ctrl AND a
        rec(node, level + 1, 2 * p + 1)
        ops.extend([(2, ctrl, node, 0), (1, a, 0, 0), (3, ctrl, a, node), (1, a, 0, 0)])

    rec(None, 0, 0)
    return ops


def adder(L):
    """GR += D + cin (mod 2^b), ripple carry with every carry undone by the same Toffoli (Gidney
    2018 layout)."""
    b, D, T, C = L.b, L.D, L.GR, [L.cin] + L.C[1:]
    ops = []
    for i in range(b - 1):
        ops += [
            (2, C[i], D[i], 0),
            (2, C[i], T[i], 0),
            (3, D[i], T[i], C[i + 1]),
            (2, C[i], C[i + 1], 0),
        ]
    ops += [(2, D[b - 1], T[b - 1], 0), (2, C[b - 1], T[b - 1], 0)]
    for i in range(b - 2, -1, -1):
        ops += [
            (2, C[i], C[i + 1], 0),
            (3, D[i], T[i], C[i + 1]),
            (2, C[i], D[i], 0),
            (2, D[i], T[i], 0),
        ]
    return ops


def plus_minus(L, t):
    """GR += alpha if t = 1, GR -= alpha if t = 0 (alpha in D): complement D and set cin when t = 0,
    add, restore."""
    flip = [(1, t, 0, 0)] + [(2, t, d, 0) for d in L.D] + [(2, t, L.cin, 0), (1, t, 0, 0)]
    return flip + adder(L) + flip


def prepare(L, alpha):
    """The whole window preparation: per level lookup, rotation, lookup. Blocks are rewritten and
    checked first.
    Returns (gates int32, qubits with pool wires, per-block records)."""
    rec, out, qmax = [], [], L.qubits
    for k in range(L.g):
        t = L.P[L.g - 1 - k]
        lk = np.asarray(lookup(L, k, alpha[k]), dtype=np.int32).reshape(-1, 4)
        io_l = L.P[L.g - k :] + L.D
        lk_new, q_l, st_l = (
            M.transform(lk, L.qubits, io_l) if len(lk) else (lk, L.qubits, dict(ccx=0, mbu=0))
        )
        rot = np.asarray(plus_minus(L, t), dtype=np.int32)
        io_r = [t] + L.D + L.GR
        rot_new, q_r, st_r = M.transform(rot, L.qubits, io_r)
        qmax = max(qmax, q_l, q_r)
        block = [
            lk_new,
            np.asarray([(H, t, 0, 0)], np.int32),
            rot_new,
            np.asarray([(H, t, 0, 0), (S, t, 0, 0)], np.int32),
            lk_new,
        ]
        out += block
        rec.append(
            dict(
                level=k,
                target=t,
                lookup_rows=len(lk),
                lookup=(lk, lk_new, q_l, io_l, st_l),
                rotation=(rot, rot_new, q_r, io_r, st_r),
            )
        )
    return np.concatenate(out).astype(np.int32), qmax, rec


# ---------------------------------------------------------------- checks


def lane_int(bits):
    """A boolean vector as one lane integer (bit p = entry p)."""
    return int.from_bytes(
        np.packbits(np.asarray(bits, dtype=bool), bitorder="little").tobytes(), "little"
    )


def check_lookup(L, k, words, lk, lk_new, q_new, io, seed):
    """All 2^k addresses at once: D = words[p], every other wire as it was or 0, no phase, MBUs all
    valid."""
    proof = M.static_check(lk_new, q_new, io)
    width = 1 << k
    full = (1 << width) - 1
    p = np.arange(width, dtype=np.int64)
    wd = np.asarray(words, dtype=np.int64)
    init = {L.P[L.g - 1 - lv]: lane_int((p >> (k - 1 - lv)) & 1) for lv in range(k)}
    want = [lane_int((wd >> j) & 1) for j in range(L.b)]
    rows = [tuple(int(x) for x in r) for r in lk_new.tolist()]
    rng = random.Random(seed)
    modes = {}
    for mode, draw in (
        ("random", lambda: rng.getrandbits(1)),
        ("zeros", lambda: 0),
        ("ones", lambda: 1),
    ):
        bits, sign, bad = M.lanes(rows, q_new, init, draw, full=full)
        ok = all(bits[L.D[j]] == want[j] for j in range(L.b)) and sign == 0 and bad == 0
        ok &= all(bits[w] == init.get(w, 0) for w in range(q_new) if w not in L.D)
        modes[mode] = bool(ok)
    return dict(
        level=k,
        addresses=width,
        static_unproved=proof["unproved_clean_wires"],
        **modes,
        ok=all(modes.values()) and proof["unproved_clean_wires"] == 0,
    )


def check_rotation(L, t, rot, rot_new, q_new, io, seed, exhaustive=False):
    """GR' = GR + alpha (t = 1) or GR - alpha (t = 0) mod 2^b; D, t, scratch restored; no phase."""
    proof = M.static_check(rot_new, q_new, io)
    b = L.b
    if exhaustive:
        cases = [(tt, a, gr) for tt in (0, 1) for a in range(1 << b) for gr in range(1 << b)]
    else:
        r = random.Random(seed)
        cases = [(r.getrandbits(1), r.getrandbits(b), r.getrandbits(b)) for _ in range(M.SHOTS)]
        cases[:4] = [(0, 0, 0), (1, 0, 0), (0, (1 << b) - 1, 1), (1, (1 << b) - 1, (1 << b) - 1)]
    full = (1 << len(cases)) - 1
    init = {t: sum(c[0] << n for n, c in enumerate(cases))}
    for j in range(b):
        init[L.D[j]] = sum(((c[1] >> j) & 1) << n for n, c in enumerate(cases))
        init[L.GR[j]] = sum(((c[2] >> j) & 1) << n for n, c in enumerate(cases))
    out = [(c[2] + (c[1] if c[0] else -c[1])) % (1 << b) for c in cases]
    want = {L.GR[j]: sum(((o >> j) & 1) << n for n, o in enumerate(out)) for j in range(b)}
    rows = [tuple(int(x) for x in r) for r in rot_new.tolist()]
    rows0 = [tuple(int(x) for x in r) for r in rot.tolist()]
    rng = random.Random(seed)
    ref, ref_sign, _ = M.lanes(rows0, L.qubits, init, lambda: 0, full=full)
    modes = {}
    for mode, draw in (
        ("random", lambda: rng.getrandbits(1)),
        ("zeros", lambda: 0),
        ("ones", lambda: 1),
    ):
        bits, sign, bad = M.lanes(rows, q_new, init, draw, full=full)
        ok = sign == 0 and ref_sign == 0 and bad == 0 and bits[: L.qubits] == ref
        ok &= all(bits[w] == want.get(w, init.get(w, 0)) for w in range(q_new))
        modes[mode] = bool(ok)
    return dict(
        cases=len(cases),
        exhaustive=exhaustive,
        static_unproved=proof["unproved_clean_wires"],
        **modes,
        ok=all(modes.values()) and proof["unproved_clean_wires"] == 0,
    )


class Sim:
    """State vector on the nonzero basis states only (keys = wire bit strings). MBU is a real
    X-basis measurement."""

    def __init__(self, keys, amps, rng):
        self.k, self.a, self.rng, self.probs = (
            keys.astype(np.uint64),
            amps.astype(np.complex128),
            rng,
            [],
        )

    def bit(self, w):
        return (self.k >> np.uint64(w)) & np.uint64(1)

    def merge(self):
        u, inv = np.unique(self.k, return_inverse=True)
        a = np.zeros(len(u), np.complex128)
        np.add.at(a, inv, self.a)
        keep = np.abs(a) > 1e-13
        self.k, self.a = u[keep], a[keep]

    def run(self, gates):
        for kind, x, y, z in gates.tolist():
            if kind == 1:
                self.k ^= np.uint64(1) << np.uint64(x)
            elif kind == 2:
                self.k ^= self.bit(x) << np.uint64(y)
            elif kind == 3:
                self.k ^= (self.bit(x) & self.bit(y)) << np.uint64(z)
            elif kind == CZ:
                self.a = np.where((self.bit(x) & self.bit(y)) == 1, -self.a, self.a)
            elif kind == Z:
                self.a = np.where(self.bit(x) == 1, -self.a, self.a)
            elif kind == S:
                self.a = np.where(self.bit(x) == 1, 1j * self.a, self.a)
            elif kind == H:
                self.h(x)
            elif kind == M.MBU:
                self.h(z)
                one = self.bit(z) == 1
                p1 = float(np.sum(np.abs(self.a[one]) ** 2))
                m = int(self.rng.random() < p1)
                self.probs.append(p1)
                keep = one if m else ~one
                self.k, self.a = (
                    self.k[keep] & ~(np.uint64(1) << np.uint64(z)),
                    self.a[keep] / math.sqrt(p1 if m else 1 - p1),
                )
                if m:
                    self.a = np.where((self.bit(x) & self.bit(y)) == 1, -self.a, self.a)
            else:
                raise ValueError(kind)

    def h(self, w):
        m = np.uint64(1) << np.uint64(w)
        sgn = np.where(self.bit(w) == 1, -1.0, 1.0)
        self.k = np.concatenate([self.k & ~m, self.k | m])
        self.a = np.concatenate([self.a, sgn * self.a]) / math.sqrt(2)
        self.merge()


def simulate(g, N, beta, b, seed):
    """End to end at small size: the quantized state on P, the gradient register unchanged, every
    scratch wire 0."""
    alpha, ideal, _ = angle_table(g, N, beta, b)
    L = Layout(g, b)
    gates, qn, rec = prepare(L, alpha)
    assert qn < 64
    kk = np.arange(1 << b, dtype=np.uint64)
    gr_keys = np.zeros(1 << b, dtype=np.uint64)
    for j in range(b):
        gr_keys |= ((kk >> np.uint64(j)) & np.uint64(1)) << np.uint64(L.GR[j])
    gamma = np.exp(-2j * np.pi * np.arange(1 << b) / 2**b) / math.sqrt(2**b)
    sim = Sim(gr_keys, gamma, np.random.default_rng(seed))
    sim.run(gates)
    sim.merge()
    pmask = np.uint64((1 << g) - 1)
    grmask = np.uint64(sum(1 << w for w in L.GR))
    scratch_clean = bool(np.all((sim.k & ~(pmask | grmask)) == 0))
    p = (sim.k & pmask).astype(np.int64)
    kg = sum(
        ((sim.k >> np.uint64(w)) & np.uint64(1)).astype(np.int64) << j for j, w in enumerate(L.GR)
    )
    pred = quantized_state(alpha, b)
    want = pred[p] * gamma[kg]
    overlap = abs(np.vdot(want, sim.a))
    return dict(
        g=g,
        N=N,
        b=b,
        seed=seed,
        gates=len(gates),
        qubits=qn,
        mbu_measured=len(sim.probs),
        mbu_outcome_prob_min=min(sim.probs),
        mbu_outcome_prob_max=max(sim.probs),
        scratch_clean=scratch_clean,
        norm=float(np.sum(np.abs(sim.a) ** 2)),
        overlap_with_prediction=float(overlap),
        max_amp_error=float(np.max(np.abs(sim.a - want))),
        distance_prediction_to_window=float(np.linalg.norm(pred - ideal)),
        ok=scratch_clean and abs(overlap - 1) < 1e-9 and float(np.max(np.abs(sim.a - want))) < 1e-9,
    )


# ---------------------------------------------------------------- part 4 budget


def budget(N, c, b):
    """P2 part 4 with the new gate set: g quantised levels (each <= pi / 2^b in operator norm), b -
    3 synthesised
    rotations to prepare the gradient register (its top 3 phases are Z, S, T), 2 (g + 1) offset
    rotations (as P2),
    g rotations for a semiclassical inverse QFT (Griffiths & Niu, PRL 76, 3228 (1996)). eps3 as P2
    part 3."""
    g = math.ceil(math.log2(2 * N + 1))
    G, K = 2**g, 2**40
    eps3 = Fraction(2 * N + 1) * (1 + 4 * Fraction(c)) / (G * K)
    quant = g * PI_UP / 2**b
    n_rot = (b - 3) + 2 * (g + 1) + g
    eps_state = quant + n_rot * EPS_R
    old_rot = 2**g + 2 * (g + 1) + g * (g - 1)
    old_state = old_rot * EPS_R + 2**g * Fraction(4, 10**15)
    return dict(
        N=N,
        g=g,
        eps3=float(eps3),
        quantization_bound=float(quant),
        rotations=n_rot,
        eps_state=float(eps_state),
        delta_34=float(eps3 + 2 * eps_state),
        old_rotations=old_rot,
        old_eps_state=float(old_state),
        old_delta_34=float(eps3 + 2 * old_state),
        reserve=float(DELTA_34),
        within_reserve=eps3 + 2 * eps_state <= DELTA_34,
    )


# ---------------------------------------------------------------- main


def main(out, b=40):
    sys.set_int_max_str_digits(0)
    out, b = Path(out).resolve(), int(b)
    out.mkdir(parents=True, exist_ok=False)
    t0 = time.time()
    log = lambda **kw: print(json.dumps(dict(seconds=round(time.time() - t0, 1), **kw)), flush=True)  # noqa: E731

    small = [
        simulate(g, N, BETA_WIN, bb, s) for g, N, bb in ((5, 13, 8), (6, 27, 10)) for s in (1, 2)
    ]
    log(step="small_sim", ok=[s["ok"] for s in small])
    L4 = Layout(1, 4)
    pm4 = np.asarray(plus_minus(L4, L4.P[0]), np.int32)
    new4, q4, _ = M.transform(pm4, L4.qubits, [L4.P[0]] + L4.D + L4.GR)
    adder_small = check_rotation(
        L4, L4.P[0], pm4, new4, q4, [L4.P[0]] + L4.D + L4.GR, 7, exhaustive=True
    )
    log(step="adder_b4", ok=adder_small["ok"])

    g = math.ceil(math.log2(2 * N_WIN + 1))
    alpha, ideal, tinfo = angle_table(g, N_WIN, BETA_WIN, b)
    pred = quantized_state(alpha, b)
    measured = float(np.linalg.norm(pred - ideal))
    log(step="angle_table", g=g, measured=measured)

    L = Layout(g, b)
    gates, qn, rec = prepare(L, alpha)
    log(step="prepared", rows=len(gates), qubits=qn)
    lookups, rotations = [], []
    for r in rec:
        lk, lk_new, q_l, io_l, st_l = r["lookup"]
        lookups.append(
            dict(
                check_lookup(
                    L, r["level"], alpha[r["level"]], lk, lk_new, q_l, io_l, 100 + r["level"]
                ),
                ccx=int((lk_new[:, 0] == 3).sum()),
                mbu=int((lk_new[:, 0] == M.MBU).sum()),
                ccx_before=int((lk[:, 0] == 3).sum()),
            )
        )
        rot, rot_new, q_r, io_r, _ = r["rotation"]
        rotations.append(
            dict(
                check_rotation(L, r["target"], rot, rot_new, q_r, io_r, 200 + r["level"]),
                level=r["level"],
                ccx=int((rot_new[:, 0] == 3).sum()),
                mbu=int((rot_new[:, 0] == M.MBU).sum()),
            )
        )
        log(
            step="level",
            level=r["level"],
            lookup_ok=lookups[-1]["ok"],
            rotation_ok=rotations[-1]["ok"],
        )

    depth = int(M.depth(gates.tolist(), qn))
    ccx = int((gates[:, 0] == 3).sum())
    mbu = int((gates[:, 0] == M.MBU).sum())
    np.save(out / "window_prep.npy", gates)

    # M at the step 6 iterate, with the window overhead replaced (C11 conventions: rotations serial,
    # 130 T each)
    s6 = json.loads(
        (
            Path(__file__).resolve().parents[2]
            / "results/oracle_cost/step6_run001/step6_assemble.json"
        ).read_text()
    )
    from research.oracle_cost.step2_integrate import N_CALLS, OVERHEAD_LAYERS, T_C

    rot_old = (1 << g) + 2 * (g + 1) + g * (g - 1)
    code_ds = OVERHEAD_LAYERS - rot_old * T_ROT
    assert N_CALLS == N_WIN and code_ds == 60408, code_ds
    d_eff = max(s6["iterate"]["toffoli_depth"], s6["supply_depth"])
    rot_new = (b - 3) + 2 * (g + 1) + g
    parts = dict(
        prep_toffoli_depth=depth,
        gradient_rotations=(b - 3) * T_ROT,
        offset_rotations=2 * (g + 1) * T_ROT,
        semiclassical_iqft_rotations=g * T_ROT,
        code_and_direction_select=code_ds,
    )
    over = sum(parts.values())
    m = lambda o: 10 * (N_CALLS * d_eff + o) * 1e-7 / T_C  # noqa: E731
    over_qft_full = over - g * T_ROT + g * (g - 1) * T_ROT
    res = dict(
        schema="oracle-cost-step7-window-v1",
        b=b,
        g=g,
        N=N_WIN,
        beta=BETA_WIN,
        table=dict(sha256=table_sha(alpha, b), words=sum(len(r) for r in alpha), **tinfo),
        quantization=dict(measured_l2_float64=measured, bound=g * math.pi / 2**b),
        budget=[budget(N_WIN, "4.179", b), budget(N_MAX, C_MAX, b)],
        small_simulations=small,
        adder_b4_exhaustive=adder_small,
        lookups=lookups,
        rotations=rotations,
        prep=dict(
            rows=len(gates),
            qubits=qn,
            ccx=ccx,
            mbu=mbu,
            toffoli_depth=depth,
            t_count_qf=4 * ccx,
            supply_layers=4 * ccx / 1e5,
        ),
        width=dict(
            prep_qubits=qn,
            iterate_logical_qubits=s6["logical_qubits"],
            headroom_under_1e7_after_148_estimator_qubits=10**7 - s6["logical_qubits"] - 148,
        ),
        overhead=dict(
            old=OVERHEAD_LAYERS,
            old_rotations=rot_old,
            new=over,
            new_rotations=rot_new,
            parts=parts,
            new_with_full_iqft=over_qft_full,
        ),
        D_eff=d_eff,
        M_step6=s6["window_m"],
        M=m(over),
        M_with_full_iqft=m(over_qft_full),
        M_no_overhead=m(0),
    )
    res["all_ok"] = bool(
        all(s["ok"] for s in small)
        and adder_small["ok"]
        and all(x["ok"] for x in lookups)
        and all(x["ok"] for x in rotations)
        and all(x["within_reserve"] for x in res["budget"])
        and measured <= res["quantization"]["bound"]
    )
    (out / "step7_window.json").write_text(
        json.dumps(res, indent=1, sort_keys=True, default=int) + "\n"
    )
    log(
        step="done",
        all_ok=res["all_ok"],
        M=res["M"],
        overhead=over,
        ccx=ccx,
        depth=depth,
        qubits=qn,
    )


if __name__ == "__main__":
    main(*sys.argv[1:])
