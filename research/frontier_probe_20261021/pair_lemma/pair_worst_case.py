"""Covariant readout at the real sizes.
Usage: python pair_worst_case.py OUT.json N1,N2,...

 covariant-readout class at the real sizes. For a window w, compute exactly (FFT of the
antiderivative of |W|^2, evaluated at shifted grids) the folded pair failure for phi on a fine grid in
[0, pi], its worst case, and compare with the single-eigenvector failure 1 - lambda0(w) and with the
proven lower bound (1 - lambda0)(1 - Delta/(pi - 2 Delta)). Then bracket the pair ceiling c."""
import os, sys, json, time
import numpy as np
from scipy.optimize import brentq
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pairlib import dpss_taps, kaiser_taps, TWO_PI

def antideriv_eval(w, L, shift):
    """G(u_j + shift) for u_j = 2 pi j / L, G(u) = (1/2pi) int_0^u |W|^2 (up to a constant, same for all calls)."""
    N = (len(w) - 1) // 2
    Lc = 1 << int(np.ceil(np.log2(4 * len(w))))
    Wf = np.fft.fft(w, Lc)
    r = np.fft.ifft(np.abs(Wf) ** 2)          # r[d] = sum_n w_n w_{n+d} (real symmetric w), d mod Lc
    d = np.arange(-2 * N, 2 * N + 1)
    rd = r[d % Lc].real
    r0 = rd[2 * N]
    c = np.zeros(L, dtype=complex)
    nz = d != 0
    c[d[nz] % L] = rd[nz] / (TWO_PI * 1j * d[nz]) * np.exp(1j * d[nz] * shift)
    u = TWO_PI * np.arange(L) / L
    return r0 * (u + shift) / TWO_PI + np.real(np.fft.ifft(c) * L)

def pair_curve(w, Delta, L):
    """Return phi grid (step pi/L... uses v = 2 phi on the u-grid), single fail, pair fail(phi)."""
    Gp = antideriv_eval(w, L, Delta)
    Gm = antideriv_eval(w, L, -Delta)
    M = Gp - Gm                               # mass of [v-Delta, v+Delta] for v on grid
    lam0 = M[0]
    v = TWO_PI * np.arange(L) / L
    # overlap of [v-Delta, v+Delta] with [-Delta, Delta]: for v in (0, 2Delta): [v-Delta, Delta];
    # for v in (2pi-2Delta, 2pi): [-Delta, v-2pi+Delta]
    ov = np.zeros(L)
    i1 = (v > 0) & (v < 2 * Delta)
    ov[i1] = Gp[0] - Gm[i1]                  # G(Delta) - G(v - Delta)
    i2 = (v > TWO_PI - 2 * Delta)
    ov[i2] = Gp[i2] - Gm[0] - antideriv_total(w)  # G(v+Delta) - G(2pi-Delta), and G(u+2pi) = G(u) + sum|w|^2
    ov[0] = lam0
    Mneg = np.roll(M[::-1], 1)                # M(-v)
    ovneg = np.roll(ov[::-1], 1)
    succ = lam0 + 0.5 * (M - ov + Mneg - ovneg)
    return v / 2, 1 - lam0, 1 - succ

def antideriv_total(w):
    return float(np.sum(np.abs(w) ** 2))      # (1/2pi) int_0^{2pi} |W|^2 = sum |w_n|^2 = 1

def analyse(w, Delta, L):
    phi, f1, fp = pair_curve(w, Delta, L)
    half = phi <= np.pi + 1e-15
    phi, fp = phi[half], fp[half]
    r = Delta / (np.pi - 2 * Delta)
    inter = (phi > Delta) & (phi < np.pi - Delta)
    return dict(single_fail=f1, pair_fail_sup=float(fp.max()), phi_at_sup=float(phi[fp.argmax()]),
                pair_fail_min=float(fp.min()), proven_lb=f1 * (1 - r),
                rel_gain=(f1 - float(fp.max())) / f1, r=r, interior_mean_gain=float((f1 - fp[inter]).mean()))

if __name__ == "__main__":
    res = []
    delta_target = 0.003
    for N in [int(x) for x in sys.argv[2].split(',')]:
        L = 1 << int(np.ceil(np.log2(48 * (4 * N + 1))))
        t0 = time.time()
        # single-eigenvector DPSS ceiling c_SE
        def se_fail(c):
            w = dpss_taps(N, c / N)
            return analyse_single(w, c / N)
        def analyse_single(w, Delta):
            Lmin = 1 << int(np.ceil(np.log2(4 * len(w)))); Gp = antideriv_eval(w, Lmin, Delta); Gm = antideriv_eval(w, Lmin, -Delta)
            return 1 - (Gp[0] - Gm[0])
        c_se = brentq(lambda c: se_fail(c) - delta_target, 3.5, 5.0, xtol=1e-7)
        # proven lower bound on the pair ceiling (any w, covariant readout): need (1-lam*)(1-r) <= 0.003
        c_lb = brentq(lambda c: se_fail(c) * (1 - (c / N) / (np.pi - 2 * c / N)) - delta_target, 3.5, 5.0, xtol=1e-7)
        # achievable with DPSS + fold: worst-case pair failure = 0.003
        c_dp = brentq(lambda c: analyse(dpss_taps(N, c / N), c / N, L)["pair_fail_sup"] - delta_target,
                      c_lb - 0.01, c_se + 0.01, xtol=1e-7)
        a_dp = analyse(dpss_taps(N, c_se / N), c_se / N, L)
        kai = analyse(kaiser_taps(N, 3.87), 4.179 / N, L)
        row = dict(N=N, L=L, c_single_DPSS=c_se, c_pair_lower_bound_any_window=c_lb, c_pair_DPSS_fold=c_dp,
                   DPSS_at_c_single=a_dp, Kaiser_beta3p87_at_c4p179=kai, seconds=time.time() - t0)
        res.append(row)
        print(json.dumps(row, indent=1), flush=True)
    json.dump(res, open(sys.argv[1], "w"), indent=1)
