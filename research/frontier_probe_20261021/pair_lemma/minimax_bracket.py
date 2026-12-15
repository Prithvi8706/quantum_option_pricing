"""Usage: python minimax_bracket.py OUT.json N1,N2,...

 bracket the minimax (worst-case over phi in [0, pi]) success of the best arbitrary
measurement, for fixed register state w = DPSS, small N, by multiplicative weights on the prior:
  upper bound = min over rounds of the certified Bayes bound (minimax <= Bayes for every prior);
  lower value = best worst-case-over-grid success of the POVMs found (achievable on the grid only).
Cases: folded pair, and sign revealed (single eigenvector known to lie in [0, pi])."""
import sys, os, json, time
import numpy as np
from scipy.optimize import brentq
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pairlib import dpss_taps, lam_star, ns
from bayes_bound import cover_sets, msqrt_inv

def states(w, phis, pair):
    k = ns((len(w) - 1) // 2)
    out = []
    for ph in phis:
        a = w * np.exp(1j * k * ph)
        if pair:
            b = w * np.exp(-1j * k * ph)
            out.append(0.5 * (np.outer(a, a.conj()) + np.outer(b, b.conj())))
        else:
            out.append(np.outer(a, a.conj()))
    return np.array(out)

def run(N, pair, rounds=60, inner=400, eta=400.0):
    c = brentq(lambda c: 1 - lam_star(N, c / N) - 0.003, 1.0, 8.0, xtol=1e-10)
    D = c / N
    w = dpss_taps(N, D)
    phis = np.linspace(0, np.pi, int(np.ceil(np.pi / (D / 20))) + 1)
    R = states(w, phis, pair)
    sets = cover_sets(phis, D, 0.0, np.pi)
    member = np.zeros((len(sets), len(phis)))
    for s, (i, j) in enumerate(sets):
        member[s, i:j + 1] = 1
    d = len(w); S = len(sets)
    p = np.full(len(phis), 1 / len(phis))
    E = np.repeat(np.eye(d, dtype=complex)[None] / S, S, axis=0)
    best_ub, best_lo, hist = 1.0, 0.0, []
    for r in range(rounds):
        cum = np.concatenate([np.zeros((1, d, d)), np.cumsum(R * p[:, None, None], axis=0)])
        Bs = np.array([cum[j + 1] - cum[i] for i, j in sets])
        for _ in range(inner):
            BEB = Bs @ E @ Bs
            Li, Pn = msqrt_inv(BEB.sum(0))
            E = Li[None] @ BEB @ Li[None] + Pn[None] / S
        Y = (Bs @ E).sum(0); Y = (Y + Y.conj().T) / 2
        eps = max(0.0, max(-np.linalg.eigvalsh(Y - B)[0] for B in Bs))
        ub = float(np.real(np.trace(Y))) + eps * d
        # per-phi success of this POVM: s_i = sum_C member[C,i] tr(E_C rho_i)
        tr = np.real(np.einsum('cab,iba->ci', E, R))
        s = (member * tr).sum(0)
        best_ub = min(best_ub, ub); best_lo = max(best_lo, float(s.min()))
        hist.append((ub, float(s.min())))
        p = p * np.exp(-eta * (s - s.mean())); p /= p.sum()
    return dict(N=N, pair=pair, c=c, Delta=D, single_fail=1 - lam_star(N, D),
                minimax_fail_lower_bound=1 - best_ub, achievable_worst_fail_on_grid=1 - best_lo,
                last_rounds=hist[-5:])

if __name__ == "__main__":
    out = []
    for N in [int(x) for x in sys.argv[2].split(",")]:
        for pair in (True, False):
            t0 = time.time(); r = run(N, pair); r["seconds"] = time.time() - t0
            print(json.dumps(r), flush=True); out.append(r)
    json.dump(out, open(sys.argv[1], "w"), indent=1)
