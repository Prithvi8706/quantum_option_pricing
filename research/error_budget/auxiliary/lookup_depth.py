"""Depth of the exp lookup leaves (redesigned select-swap, copy_leaves) for d = 14 and d = 15 splits.
Tables built from narrow_exp's formulas; leaf priced with copy_charged.all_modes (free / multi / tree)."""
import sys, json, itertools
sys.path.insert(0, sys.argv[1])
import numpy as np
from research.oracle_cost import copy_leaves as CL, copy_charged as CC
import mpmath as mp
mp.mp.dps = 40
def tables(d, q1, q2):
    A = [int(mp.nint(2**40 * mp.power(2, mp.mpf(a) * mp.power(2, d + q2 - 40)))) for a in range(1 << q1)]
    B = [int(mp.nint(2**40 * (mp.power(2, mp.mpf(b) * mp.power(2, d - 40)) - 1))) for b in range(1 << q2)]
    return A, B
out = {}
for d, q1, q2 in [(14, 13, 13), (15, 13, 12), (15, 12, 13)]:
    A, B = tables(d, q1, q2)
    for name, tab, q in (("hi", A, q1), ("mid", B, q2)):
        w = max(tab).bit_length()
        rows = np.array(tab, dtype=np.int64).reshape(-1, 1)
        best = None
        for s in range(2, 9):
            g, qn, args, outs, _ = CL.build_select_swap_lookup_ip(rows, q, s, (w,))
            ccx = int((g[:, 0] == 3).sum())
            io = sorted({int(w) for a in args for w in a})
            dep, _ = CC.all_modes(g.astype(np.int32), int(qn), io)
            r = dict(s=s, ccx=ccx, width=w, **dep)
            if best is None or ccx < best["ccx"]:
                best = r
            out[f"d{d}_{q1}_{q2}_{name}_s{s}"] = r
        out[f"d{d}_{q1}_{q2}_{name}_best"] = best
        print(d, q1, q2, name, best, flush=True)
json.dump(out, open(sys.argv[2], "w"), indent=1)
