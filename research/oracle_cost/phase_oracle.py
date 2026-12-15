"""The selector once per iterate: phase oracle in place of selector, CZ(control, flag), selector
inverse
(branch oracle-cost, Dec 7 squeeze).

The iterate is priced (copy_redesign.price, C11 iterate_compile.compose) as
    financial (F inverse and F) + 2 x selector + 1 (CZ(control, flag)) + reflection,
from the controlled Grover iterate Q = A S0 A^-1 S_chi with A = Sel G, G = F H (H on the random
wires), S_chi =
CZ(control, flag) and S0 the controlled reflection of step2_reflection (it never touches flag).

Identity. Sel is a permutation that only writes flag: Sel |x, f> = |x, f XOR t(x)>, t(x) = [u < c
Y(x)], every other
wire restored, and Sel^-1 = Sel. With Y_k := G S0 G^-1 P and P := Sel^-1 S_chi Sel,
    (A S0 A^-1 S_chi)^k A = Sel (G S0 G^-1 Sel^-1 S_chi Sel)^k G = Sel Y^k G,
because A S0 A^-1 S_chi = Sel (G S0 G^-1 Sel^-1 S_chi Sel) Sel^-1 and Sel^-1 Sel = 1. Inside Y^k
G|0> the flag stays
|0> (G, S0 and P never change it), and on flag-|0> states
    P |control, x, 0> = Sel CZ(control, flag) |control, x, t(x)> = (-1)^(control t(x)) |control, x,
    0>.
So each iterate needs only the phase (-1)^(control t(x)), and the state before measurement is the
same: the one
Sel that every circuit had at its start (inside A) now runs at its end. Per circuit the count of Sel
is unchanged,
so the window overhead (STEP7_OVERHEAD) does not move; per iterate, one selector and the CZ(control,
flag) leave.

Circuit of P. The selector builders compute a scratch state, write flag ^= t with CX from a few
wires w_i
(t = XOR_i w_i, then an X on flag for the complement), and undo the scratch. P is the same gate list
with each
CX(w_i, flag) replaced by CZ(control, w_i) and the X on flag by Z(control): the phase is
(-1)^(control (1 + XOR_i w_i)) = (-1)^(control t). Both are Clifford, the CZ count equals the CX
count, so pricing P
as the selector's own gate list (the CX into flag charged as before) is an upper bound under every
model; the +1
for CZ(control, flag) is kept as well, so the priced iterate only loses one selector:
    iterate = financial + selector + 1 + reflection.
T supply: the selector's CCX count once instead of twice.

Checks (run python -m research.oracle_cost.phase_oracle check [c b yb] [n]):
  * toy(): the identity on a 9-qubit statevector (3 input wires, 2 uniform wires, a 2-bit Y
    register, flag,
    control in |+>, F a random reversible map, the selector as a permutation, S0 and S_chi exactly
    as step2_reflection
    and compose build them): Q^k A |0> == Sel Y^k G |0> for k = 0..6 and several random F.
  * phase_check(): P built from the production selector (selector_ip, or the C11-era builder),
    simulated gate by gate
    with a sign: every wire (value, uniform, scratch, control) restored and sign == (-1)^(control [u
    < c Y]) on edge
    and random (Y, u), control 0 and 1.
Pricing (python -m research.oracle_cost.phase_oracle price <copy_redesign_dir> <batch_overlap.json>
<assemble_dir>
<out.json> <n_calls>) applies the iterate formula above to every schedule and model the two files
price.
"""

import json
import random
import sys
from pathlib import Path

import numpy as np

from research.oracle_cost.unlookup import STEP7_OVERHEAD
from research.oracle_cost.step2_integrate import T_C


# ---------------------------------------------------------------- P from a selector program


def phase_gates_fused(p, regs):
    """P with the barrier fused in (tail_cuts "fuse"): phase (-1)^(control AF t). g = CCX(control,
    AF) on a fresh wire
    at the start (wire-disjoint from the selector, so it runs beside the selector's first layer),
    CZ(g, w_i) and
    Z(g) in place of the flag gates, the selector undone, g undone. Wires: control, af, g
    appended."""
    flag = regs["flag"]
    control, af, gw = p.qubits, p.qubits + 1, p.qubits + 2
    out, k = [(control, af, gw)], 0
    for gt in p.gates:
        if gt[-1] != flag:
            assert flag not in gt, "the selector reads its flag"
            out.append(gt)
        elif len(gt) == 1:
            out.append(("z", gw))
        elif len(gt) == 2:
            out.append(("cz", gw, gt[0]))
            k += 1
        else:
            raise AssertionError("a Toffoli writes the flag")
    out.append((control, af, gw))
    return out, (control, af, gw), k


def phase_gates(p, regs):
    """Gate list of P: ('x'|'cx'|'ccx', wires...) and ('cz', control, w), ('z', control). Control is
    a new wire."""
    flag, control = regs["flag"], p.qubits
    out, cx_into_flag = [], 0
    for g in p.gates:
        if g[-1] != flag:
            assert flag not in g, "the selector reads its flag"
            out.append(g)
        elif len(g) == 1:
            out.append(("z", control))
        elif len(g) == 2:
            out.append(("cz", control, g[0]))
            cx_into_flag += 1
        else:
            raise AssertionError("a Toffoli writes the flag; P needs a different construction")
    return out, control, cx_into_flag


def run_signed(gates, state):
    """Basis-state simulation with a sign; X/CX/CCX are tuples of wires (target last)."""
    sign = 1
    for g in gates:
        if g[0] == "z":
            if (state >> g[1]) & 1:
                sign = -sign
        elif g[0] == "cz":
            if (state >> g[1]) & 1 and (state >> g[2]) & 1:
                sign = -sign
        elif all((state >> b) & 1 for b in g[:-1]):
            state ^= 1 << g[-1]
    return state, sign


def basis(wires, value):
    return sum(((value >> j) & 1) << w for j, w in enumerate(wires))


def phase_check(builder, word_width, c, b, yb, n_y=40, seed=2026120701):
    p, regs = builder(word_width, yb, c, b)
    gates, control, k = phase_gates(p, regs)
    r = random.Random(seed)
    ys = [0, 1, 2, (1 << yb) - 1, (1 << yb) - 2, ((1 << b) - 1) // c, ((1 << b) - 1) // c + 1] + [
        r.randrange(1 << yb) for _ in range(n_y)
    ]
    cases = fails = 0
    for y in ys:
        for u in {
            0,
            1,
            (1 << b) - 1,
            max(c * y - 1, 0) % (1 << b),
            (c * y) % (1 << b),
            min(c * y + 1, (1 << b) - 1),
        } | {r.randrange(1 << b) for _ in range(4)}:
            for ctl in (0, 1):
                s0 = basis(regs["value"], y) | basis(regs["uniform"], u) | (ctl << control)
                s1, sign = run_signed(gates, s0)
                want = -1 if ctl and u < c * y else 1
                cases += 1
                fails += (s1 != s0) or (sign != want)
    return dict(
        c=c,
        b=b,
        yb=yb,
        cases=cases,
        failures=fails,
        cz_on_control=k,
        gates=len(gates),
        qubits=p.qubits + 1,
    )


def phase_check_fused(builder, word_width, c, b, yb, n_y=30, seed=2026120702):
    """Fused P on edge and random (z, u), every (control, AF): wires restored, sign (-1)^(control AF
    [u < c z])."""
    p, regs = builder(word_width, yb, c, b)
    gates, (control, af, gw), k = phase_gates_fused(p, regs)
    r = random.Random(seed)
    ys = [0, 1, (1 << yb) - 1, ((1 << b) - 1) // c] + [r.randrange(1 << yb) for _ in range(n_y)]
    junk = [
        r.getrandbits(word_width) for _ in range(3)
    ]  # AF = 0 with any word in the value register
    cases = fails = 0
    for y in ys + junk:
        for u in {0, (1 << b) - 1, (c * (y % (1 << yb))) % (1 << b)} | {
            r.randrange(1 << b) for _ in range(3)
        }:
            for ctl in (0, 1):
                for a in (0, 1):
                    if y >= 1 << yb and a:
                        continue  # AF = 1 promises 0 <= z < 2^yb (the merged select's interval)
                    s0 = (
                        basis(regs["value"], y)
                        | basis(regs["uniform"], u)
                        | (ctl << control)
                        | (a << af)
                    )
                    s1, sign = run_signed(gates, s0)
                    want = -1 if ctl and a and u < c * y else 1
                    cases += 1
                    fails += (s1 != s0) or (sign != want)
    return dict(
        c=c,
        b=b,
        yb=yb,
        cases=cases,
        failures=fails,
        cz_on_g=k,
        gates=len(gates),
        qubits=p.qubits + 3,
    )


# ---------------------------------------------------------------- the identity on a statevector


def toy(n_trials=4, k_max=6, seed=7):
    """9 qubits: x (3), u (2), y (2), flag, control. Returns the largest |difference| over trials
    and k."""
    rng = np.random.default_rng(seed)
    X, U, Yw, FLAG, CTL = [0, 1, 2], [3, 4], [5, 6], 7, 8
    nq = 9
    dim = 1 << nq
    rand_w = X + U
    c = 1

    def perm_matrix(fn):
        m = np.zeros((dim, dim))
        for s in range(dim):
            m[fn(s), s] = 1
        return m

    def bits(s, ws):
        return sum(((s >> w) & 1) << j for j, w in enumerate(ws))

    h1 = np.array([[1, 1], [1, -1]]) / np.sqrt(2)
    H = np.array([[1.0]])
    for q in reversed(range(nq)):
        H = np.kron(H, h1 if q in rand_w else np.eye(2))

    def diag(fn):
        return np.diag([fn(s) for s in range(dim)])

    # S0 as step2_reflection: H X, CZ(root = AND(random), control), X H, Z(control); S_chi =
    # CZ(control, flag)
    S0 = (
        H
        @ diag(lambda s: -1.0 if (s >> CTL) & 1 and bits(s, rand_w) == 0 else 1.0)
        @ H
        @ diag(lambda s: -1.0 if (s >> CTL) & 1 else 1.0)
    )
    Schi = diag(lambda s: -1.0 if (s >> CTL) & 1 and (s >> FLAG) & 1 else 1.0)
    Sel = perm_matrix(lambda s: s ^ ((int(bits(s, U) < c * bits(s, Yw))) << FLAG))
    P = diag(lambda s: -1.0 if (s >> CTL) & 1 and bits(s, U) < c * bits(s, Yw) else 1.0)
    worst = 0.0
    for _ in range(n_trials):
        f = rng.integers(0, 4, size=8)  # Y = f(x), XORed into the y register
        F = perm_matrix(lambda s: s ^ (int(f[bits(s, X)]) << Yw[0]))
        G = F @ H
        A = Sel @ G
        Q = A @ S0 @ A.T @ Schi
        Y = G @ S0 @ G.T @ P
        psi0 = np.zeros(dim)
        psi0[0] = 1
        ctl_plus = (np.eye(dim) + perm_matrix(lambda s: s ^ (1 << CTL))) / np.sqrt(
            2
        )  # control |+> (from |0>)
        psi0 = ctl_plus @ psi0
        a = A @ psi0
        b = G @ psi0
        for k in range(k_max + 1):
            worst = max(worst, float(np.max(np.abs(a - Sel @ b))))
            a, b = Q @ a, Y @ b
    return dict(trials=n_trials, k_max=k_max, max_abs_difference=worst, ok=worst < 1e-9)


# ---------------------------------------------------------------- pricing


def m_of(n_calls, d_eff):
    return 10 * (n_calls * d_eff + STEP7_OVERHEAD) * 1e-7 / T_C


def price(cr_dir, bo_json, asm_dir, out, n_calls, fused="0"):
    """Reprice every schedule and model of copy_redesign.json ("serial") and batch_overlap.json (its
    variants)
    with one selector less per iterate; the T supply loses one selector's CCX count (MBU form)."""
    cr_dir, n_calls = Path(cr_dir), int(n_calls)
    cr = json.loads((cr_dir / "copy_redesign.json").read_text())
    bo = json.loads(Path(bo_json).read_text())
    asm = json.loads((Path(asm_dir) / "step6_assemble.json").read_text())
    sel_ccx = asm["selector"]["stats"]["ccx_mbu"]
    fused = fused not in ("0", "", "no")
    extra = (
        1 if fused else 0
    )  # fused: g = CCX(control, AF) priced as one more layer (it runs beside the selector)
    res = dict(
        n_calls=n_calls,
        selector_ccx_mbu=sel_ccx,
        step7_overhead=STEP7_OVERHEAD,
        t_c=T_C,
        fused=fused,
        formula="iterate = financial + selector + 1 + reflection (one selector less than before)"
        + (
            "; fused: + 1 for g = CCX(control, AF), the select batch already gone from financial"
            if fused
            else ""
        ),
        copy_redesign=str(cr_dir),
        batch_overlap=str(bo_json),
        schedules={},
    )
    for name, entry in cr["schedules"].items():
        rows = {}
        for m, v in entry["by_model"].items():
            assert v["iterate"] == v["financial"] + 2 * v["selector"] + 1 + v["reflection"], (
                name,
                m,
            )
            rows.setdefault("serial", {})[m] = dict(
                financial=v["financial"],
                selector=v["selector"],
                reflection=v["reflection"],
                supply_before=v["supply_depth"],
            )
        for variant, per in bo["schedules"].get(name, {}).items():
            if not isinstance(per, dict) or not all(isinstance(x, dict) for x in per.values()):
                continue
            for m, v in per.items():
                if m not in rows["serial"]:
                    continue
                rows.setdefault(variant, {})[m] = dict(rows["serial"][m], financial=v["financial"])
        out_rows = {}
        for variant, per in rows.items():
            for m, v in per.items():
                it_before = v["financial"] + 2 * v["selector"] + 1 + v["reflection"]
                it = v["financial"] + v["selector"] + extra + 1 + v["reflection"]
                supply = v["supply_before"] - 4 * (sel_ccx - (2 if fused else 0)) / 1e5
                d = max(it, supply)
                out_rows.setdefault(variant, {})[m] = dict(
                    financial=v["financial"],
                    selector=v["selector"],
                    reflection=v["reflection"],
                    iterate_before=it_before,
                    iterate=it,
                    supply_depth=supply,
                    d_eff=d,
                    binds="supply" if supply > it else "depth",
                    m=m_of(n_calls, d),
                    m_before=m_of(n_calls, max(it_before, v["supply_before"])),
                )
        res["schedules"][name] = out_rows
    best = {}
    for name, rows in res["schedules"].items():
        for variant, per in rows.items():
            for m, v in per.items():
                if m not in best or v["m"] < best[m]["m"]:
                    best[m] = dict(schedule=name, variant=variant, **v)
    res["best"] = best
    Path(out).write_text(json.dumps(res, indent=1) + "\n")
    print(json.dumps(best, indent=1))


if __name__ == "__main__":
    if sys.argv[1] == "check":
        from research.oracle_cost.selector_ip import build_csa_selector_ip
        from research.oracle_cost.step5_selector import W, build_csa_selector_fresh

        c, b, yb = (int(x) for x in (sys.argv[2:5] if len(sys.argv) > 4 else (183459, 71, 62)))
        print(json.dumps(dict(toy=toy())), flush=True)
        for name, bl in (("ip", build_csa_selector_ip), ("fresh", build_csa_selector_fresh)):
            print(json.dumps(dict(builder=name, **phase_check(bl, W, c, b, yb))), flush=True)
            print(
                json.dumps(dict(builder=name, fused=True, **phase_check_fused(bl, W, c, b, yb))),
                flush=True,
            )
    elif sys.argv[1] == "price":
        price(*sys.argv[2:])
