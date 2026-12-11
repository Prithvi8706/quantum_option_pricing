"""Phase oracle check for the C3 + S1 + E3 + A1 combination (Dec 11), next to phase_oracle.py's own
checks (which stay unchanged).

phase_check_combo: the fused phase form P (phase_oracle.phase_gates_fused) of
combo_leaves.fused_selector, simulated gate by gate with a sign on edge and random (z, split of
S + C = z + D, u) and every (control, AF): every wire restored and sign (-1)^(control AF [u < c z]).
AF no longer carries nonneg(z) (combo_cuts A1), so z < 0 is tested with AF = 1; the fused selector
gives [u < c z] = 0 there, as the locked AND with nonneg(z) did. Also reruns phase_oracle.toy().

Run: python -m research.oracle_cost.combo_checks <D> [c b] [out.json]
"""

import json
import random
import sys
from pathlib import Path

from research.oracle_cost.combo_leaves import fused_selector
from research.oracle_cost.phase_oracle import basis, phase_gates_fused, run_signed, toy

W = 72


def phase_check_combo(word_width, c, b, D, n_z=30, seed=2026121101):
    p, regs = fused_selector(word_width, c, b, D)
    gates, (control, af, gw), k = phase_gates_fused(p, regs)
    r = random.Random(seed)
    top = (1 << word_width) - 1
    zs = [0, 1, -1, -D, (1 << 62) - 1, ((1 << b) - 1) // c, ((1 << b) - 1) // c + 1]
    zs += [r.randrange(1 << 62) for _ in range(n_z)]
    zs += [-r.randrange(1, D + 1) for _ in range(n_z // 3)]
    cases = fails = 0
    for z in zs:
        tot = z + D
        for sv in {min(tot, top), max(0, tot - top), r.randint(max(0, tot - top), min(tot, top))}:
            cv = tot - sv
            for u in {0, (1 << b) - 1, (c * z) % (1 << b) if z >= 0 else 0} | {
                r.randrange(1 << b) for _ in range(2)
            }:
                for ctl in (0, 1):
                    for a in (0, 1):
                        s0 = (
                            basis(regs["S"], sv)
                            | basis(regs["C"], cv)
                            | basis(regs["uniform"], u)
                            | (ctl << control)
                            | (a << af)
                        )
                        s1, sign = run_signed(gates, s0)
                        want = -1 if ctl and a and u < c * z else 1
                        cases += 1
                        fails += (s1 != s0) or (sign != want)
    return dict(
        c=c,
        b=b,
        D=D,
        cases=cases,
        failures=fails,
        cz_on_g=k,
        gates=len(gates),
        qubits=p.qubits + 3,
    )


def main(D, c=183459, b=71, out=None):
    D, c, b = int(D), int(c), int(b)
    res = dict(toy=toy(), fused=phase_check_combo(W, c, b, D))
    print(json.dumps(res), flush=True)
    assert res["toy"]["ok"] and not res["fused"]["failures"]
    if out:
        Path(out).write_text(json.dumps(res, indent=1) + "\n")


if __name__ == "__main__":
    main(*sys.argv[1:])
