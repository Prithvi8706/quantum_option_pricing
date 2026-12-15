"""Cap lever, circuit side: the CSA selector with c' = 300 instead of 211 (span S' = 8192/300 = $27.307).

step5_selector.build_csa_selector computes flag ^= [sel < c*Y] on n = max(b, y_bits + bitlen(c)) + 2 bits, so c*Y
never wraps. With c = 300, c*Y exceeds 2^53 for Y > 2^53/300 (Y$ > $27.307); there sel < 2^53 <= c*Y and the flag
is always 1. So P(flag) = E[min(300 Y, 2^53)] / 2^53 = E[min(Y$, S')]/S': the cap is exact, with no new gate.

This script builds both selectors (211 as the reproduction check, 300 the new one) with the same code path as
step6_assemble.selector (step6_mbu.transform, static proof, lane checks) and prices them with copy_charged.all_modes
(v4 count, free, multi-target CNOT, CX tree). Extra checks for 300: exhaustive small cases where c*y crosses 2^b
(the clip region), and full-width cases on both sides of the clip point Y = 2^53/300 and at the top of the 46-bit
word, run on the original and the MBU-rewritten circuit.
Run (repo root): python3 -m research.call_count.cap_selector <out.json>
"""
import json
import random
import sys

import numpy as np

from research.oracle_cost import step6_mbu as M
from research.oracle_cost.copy_charged import all_modes
from research.oracle_cost.step5_selector import B, W, YB, build_csa_selector, check, rows

REF_211 = dict(free=9, multi=28, tree=34)  # carry_save/copy_redesign.json best selector depths (77d0b0e4)


def exhaustive_lanes(args):
    """All (y, sel) at once on lanes, after the MBU rewrite, for random / all-0 / all-1 measurement outcomes."""
    p, regs = build_csa_selector(*args)
    g = np.asarray(rows(p), dtype=np.int32)
    io = list(regs["value"]) + list(regs["uniform"]) + [regs["flag"]]
    new, qn, st = M.transform(g, p.qubits, io)
    proof = M.static_check(new, qn, io)
    _, y_bits, c, b = args
    cases = [(y, s) for y in range(1 << y_bits) for s in range(1 << b)]
    full = (1 << len(cases)) - 1
    init = {}
    for j, w in enumerate(regs["value"]):
        init[w] = sum(((y >> j) & 1) << n for n, (y, _) in enumerate(cases))
    for j, w in enumerate(regs["uniform"]):
        init[w] = sum(((s >> j) & 1) << n for n, (_, s) in enumerate(cases))
    want = sum(int(s < c * y) << n for n, (y, s) in enumerate(cases))
    clipped = sum(1 for y, _ in cases if c * y >= 1 << b)
    ok = proof["unproved_clean_wires"] == 0
    rng = random.Random(sum(args))
    for draw in (lambda: rng.getrandbits(1), lambda: 0, lambda: 1):
        bits, sign, bad = M.lanes([tuple(r) for r in new.tolist()], qn, init, draw, full=full)
        ok &= bits[regs["flag"]] == want and sign == 0 and bad == 0 and not any(bits[p.qubits:])
        ok &= all(bits[w] == init.get(w, 0) for w in range(p.qubits) if w != regs["flag"])
    return dict(args=list(args), cases=len(cases), clip_cases=clipped, ok=bool(ok))


def full_width(c, seed=2026120702, n_y=300):
    p, regs = build_csa_selector(W, YB, c, B)
    rng = random.Random(seed)
    yc = (1 << B) // c  # largest y with c*y < 2^53 is yc or yc - 1
    ys = {0, 1, 2, yc - 2, yc - 1, yc, yc + 1, yc + 2, (1 << YB) - 1, (1 << YB) - 2, 42680645956484}
    ys |= {rng.randrange(1 << YB) for _ in range(n_y)} | {rng.randrange(yc - 1000, yc + 1000) for _ in range(40)}
    cases = fails = clip = 0
    for y in sorted(ys):
        sels = {0, 1, (1 << B) - 1, (1 << B) - 2} | {rng.randrange(1 << B) for _ in range(8)}
        if c * y < 1 << B:
            sels |= {max(c * y - 1, 0), c * y, min(c * y + 1, (1 << B) - 1)}
        for s in sels:
            cases += 1
            clip += c * y >= 1 << B
            fails += not check(p, regs, y, s, c)
    return dict(cases=cases, clip_cases=clip, failures=fails, seed=seed, clip_point_y=yc)


def build(c):
    p, regs = build_csa_selector(W, YB, c, B)
    g = np.asarray(rows(p), dtype=np.int32)
    io = list(regs["value"]) + list(regs["uniform"]) + [regs["flag"]]
    new, qn, st = M.transform(g, p.qubits, io)
    proof = M.static_check(new, qn, io)
    lanes = [M.lane_check(g, new, p.qubits, qn, io, s) for s in (11, 12)]
    depth, _ = all_modes(new.tolist(), max(qn, p.qubits), sorted(io))
    return dict(c=c, popcount=bin(c).count("1"), n=regs["n"], shifts=regs["shifts"], qubits=int(qn),
                ccx=int(st["ccx"]), ccx_mbu=int(st["ccx_mbu"]), static_unproved=int(proof["unproved_clean_wires"]),
                lanes_ok=all(x["ok"] for x in lanes), depth=depth)


def main(out):
    res = dict(sel_211=build(211), sel_300=build(300))
    assert {k: res["sel_211"]["depth"][k] for k in REF_211} == REF_211, ("211 does not reproduce", res["sel_211"])
    res["exhaustive_small"] = [exhaustive_lanes(a) for a in
                               [(5, 3, 300, 9), (6, 4, 300, 10), (6, 5, 300, 11), (5, 3, 211, 8), (6, 4, 37, 7),
                                (6, 5, 300, 12), (5, 4, 25, 6)]]
    res["full_width_300"] = full_width(300)
    res["full_width_211"] = full_width(211)
    ok = (all(x["ok"] for x in res["exhaustive_small"]) and res["full_width_300"]["failures"] == 0
          and res["full_width_211"]["failures"] == 0 and res["sel_300"]["static_unproved"] == 0
          and res["sel_300"]["lanes_ok"])
    res["all_checks_pass"] = bool(ok)
    res["iterate_delta_per_model"] = {k: 2 * (res["sel_300"]["depth"][k] - res["sel_211"]["depth"][k])
                                      for k in ("v4", "free", "multi", "tree")}
    json.dump(res, open(out, "w"), indent=1)
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    main(sys.argv[1])
