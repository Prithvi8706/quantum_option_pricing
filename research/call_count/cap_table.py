"""Cap lever table: for caps S' = 8192/c', the clipped-tail bias E[(Y - S')^+] (sample mean, and a one-sided
empirical-Bernstein upper bound at failure 1e-4, Maurer-Pontil 2009 Thm 4, range S_v4 - S'), N and M under v4's rule.
The sample is exploratory (not fixed in advance), so the EB column shows what a pre-registered certificate of this
size would give, not a certificate.  Run: python3 research/call_count/cap_table.py <mu0.npz> <out.json>"""
import json
import math
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import n_levers as L  # noqa: E402


def eb_ucb(t, R, delta=1e-4):
    n = len(t)
    v = t.var(ddof=1)
    lg = math.log(2 / delta)
    return float(t.mean() + math.sqrt(2 * v * lg / n) + 7 * R * lg / (3 * (n - 1)))


def main():
    x = np.load(sys.argv[1])["X"]
    rows = []
    for c in (211, 240, 260, 280, 300, 310, 316, 320, 324, 330, 340):
        S = 8192 / c
        t = np.maximum(x - S, 0.0)
        n = L.n_calls(4.179, L.M_U_V4, S, L.E_STAT)
        rows.append(dict(c_prime=c, popcount=bin(c).count("1"), S=S, tail_mean=float(t.mean()),
                         tail_eb_ucb=eb_ucb(t, float(L.S_V4) - S), bias_total_est=L.BIAS_NOW + float(t.mean()),
                         N=n, N_cut=1 - n / 100924, M=L.ms([n])))
    for r in rows:
        print(r["c_prime"], r["popcount"], round(r["S"], 3), f"{r['tail_mean']:.3e}", f"{r['tail_eb_ucb']:.3e}",
              f"{r['bias_total_est']:.3e}", r["N"], round(100 * r["N_cut"], 1), r["M"])
    json.dump(rows, open(sys.argv[2], "w"), indent=1)


if __name__ == "__main__":
    main()
