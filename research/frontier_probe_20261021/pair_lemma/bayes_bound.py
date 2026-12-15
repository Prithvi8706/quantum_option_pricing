"""Arbitrary register measurements, Bayes bound (small N).
Usage: python bayes_bound.py OUT.json N1,N2,...

 arbitrary (not only covariant) register measurements, small N.
For a fixed register state w, the Bayes success of the best POVM under a prior on phi is an upper
bound on the worst-case success of every measurement + post-processing (minimax <= Bayes). The best
POVM over the maximal cover sets C (exact for continuous estimates x in [0, pi], since B_x only depends
on which grid phases lie within Delta of x) is found with the Jezek-Rehacek-Fiurasek iteration. The
certificate is the dual point Y = Herm(sum_C B_C E_C) plus the smallest multiple of I that makes
Y >= B_C for every C, so tr Y is a valid upper bound.

Cases per N: (P) the folded pair rho_phi = 1/2(|w_phi><w_phi| + |w_-phi><w_-phi|);
(S) sign revealed, i.e. the single eigenvector |w_phi> with phi known to lie in the same range.
Priors: uniform grid on the interior [Delta, pi - Delta], and on a narrower middle range.
Compared with lambda*(N, Delta), the best covariant single-eigenvector success (full circle)."""
import sys, os, json, time
import numpy as np
from scipy.optimize import brentq
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pairlib import dpss_taps, lam_star, ns, TWO_PI, pair_fold_success

def cover_sets(phis, Delta, lo, hi):
    xs = set([lo, hi])
    for p in phis:
        for x in (p + Delta, p - Delta):
            xs.add(min(max(x, lo), hi))
    sets = set()
    for x in xs:
        idx = np.nonzero(np.abs(phis - x) <= Delta + 1e-12)[0]
        if len(idx):
            sets.add((idx[0], idx[-1]))
    # drop dominated (contained) intervals
    sets = sorted(sets)
    keep = [s for s in sets if not any((t != s and t[0] <= s[0] and s[1] <= t[1]) for t in sets)]
    return keep

def bayes_upper(w, Delta, phis, pair=True, prior=None):
    N = (len(w) - 1) // 2
    k = ns(N)
    p = np.full(len(phis), 1.0 / len(phis)) if prior is None else prior / prior.sum()
    rhos = []
    for ph in phis:
        a = w * np.exp(1j * k * ph)
        if pair:
            b = w * np.exp(-1j * k * ph)
            rhos.append(0.5 * (np.outer(a, a.conj()) + np.outer(b, b.conj())))
        else:
            rhos.append(np.outer(a, a.conj()))
    rhos = np.array(rhos) * p[:, None, None]
    cum = np.concatenate([np.zeros((1,) + rhos.shape[1:]), np.cumsum(rhos, axis=0)])
    sets = cover_sets(phis, Delta, 0.0, np.pi)
    Bs = [(cum[j + 1] - cum[i]) for i, j in sets]
    d = len(w)
    Bs = np.array(Bs)
    return primal_dual(Bs, d)

def msqrt_inv(H, rel=1e-13):
    ev, V = np.linalg.eigh((H + H.conj().T) / 2)
    keep = ev > rel * ev.max()
    Vk = V[:, keep]
    return (Vk / np.sqrt(ev[keep])) @ Vk.conj().T, np.eye(len(H)) - Vk @ Vk.conj().T

def primal_dual(Bs, d, iters=6000, tol=1e-13):
    """Jezek-Rehacek-Fiurasek iteration for the optimal POVM, then a certified dual bound:
    Y = Herm(sum_C B_C E_C) + eps*I with eps making Y >= B_C for all C."""
    S = len(Bs)
    E = np.repeat(np.eye(d, dtype=complex)[None] / S, S, axis=0)
    last = -1
    for it in range(iters):
        BE = Bs @ E
        BEB_s = BE @ Bs
        Li, Pnull = msqrt_inv(BEB_s.sum(0))
        E = Li[None] @ BEB_s @ Li[None] + Pnull[None] / S
        if it % 50 == 0:
            val = float(np.real(np.trace((Bs @ E).sum(0))))
            if abs(val - last) < tol:
                break
            last = val
    val = float(np.real(np.trace((Bs @ E).sum(0))))
    Y = (Bs @ E).sum(0)
    Y = (Y + Y.conj().T) / 2
    eps = max(0.0, max(-np.linalg.eigvalsh(Y - B)[0] for B in Bs))
    ub = float(np.real(np.trace(Y))) + eps * d
    return ub, val, eps, S

if __name__ == "__main__":
    out = []
    for N in [int(x) for x in sys.argv[2].split(",")]:
        t0 = time.time()
        c = brentq(lambda c: 1 - lam_star(N, c / N) - 0.003, 1.0, 8.0, xtol=1e-9)
        Delta = c / N
        ls = lam_star(N, Delta)
        w = dpss_taps(N, Delta)
        row = dict(N=N, c_single=c, Delta=Delta, lam_star=ls, single_fail=1 - ls)
        for name, lo, hi in (("sin2_prior_full", 0.0, np.pi),):
            npts = int(np.ceil((hi - lo) / (Delta / 20))) + 1
            phis = np.linspace(lo, hi, npts)
            prior = np.sin(phis) ** 2
            fold_bayes = float(np.sum(prior * np.array([pair_fold_success(w, ph, Delta) for ph in phis])) / prior.sum())
            row[name + "_covariant_fold_bayes_success"] = fold_bayes
            for pair in (True, False):
                ub, val, eps, ns_ = bayes_upper(w, Delta, phis, pair, prior)
                row[f"{name}_{'pair' if pair else 'signknown'}"] = dict(bayes_success_ub=ub, solver_value=val,
                    feas_shift=eps, n_sets=ns_, n_grid=npts, fail_lb=1 - ub, fail_ratio_to_single=(1 - ub) / (1 - ls))
        row["seconds"] = time.time() - t0
        out.append(row)
        print(json.dumps(row, indent=1), flush=True)
    json.dump(out, open(sys.argv[1], "w"), indent=1)
