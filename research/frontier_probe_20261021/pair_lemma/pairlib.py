"""Shared helpers for the QAE +/- pair window-ceiling check (7 Dec 2026).

Conventions follow P2_DERIVATION.md: Q has eigenphases +phi and -phi, phi = 2*theta in [0, pi],
a = sin^2(phi/2); N calls give exponents n = -N..N (2N+1 taps); the readout is covariant
(randomised offset + inverse QFT), i.e. an estimate x on the circle with density
(1/2pi)|sum_n w_n e^{in(phase - x)}|^2 for a pure branch with phase `phase`.
Folded estimate: f(x) = arccos(cos x) in [0, pi]; success if |f(x) - phi| <= Delta.
"""
import numpy as np
from scipy.signal.windows import dpss
from scipy.special import i0

TWO_PI = 2 * np.pi


def ns(N):
    return np.arange(-N, N + 1)


def dpss_taps(N, Delta):
    M = 2 * N + 1
    W = Delta / TWO_PI
    w = dpss(M, M * W, Kmax=1)
    w = np.abs(w[0]) if w.ndim == 2 else np.abs(w)
    return w / np.linalg.norm(w)


def kaiser_taps(N, beta, gamma=0.0):
    """P2 window: w_n = I0(beta sqrt(1-(n/N)^2)) - gamma for |n|<N, w_{+-N} = (1-gamma)/2."""
    x = ns(N) / N
    w = i0(beta * np.sqrt(np.clip(1 - x**2, 0, None))) - gamma
    w[0] = w[-1] = (1 - gamma) / 2
    return w / np.linalg.norm(w)


def arc_kernel(N, a, b):
    """K[m,n] = (1/2pi) int_a^b e^{i(n-m)u} du, indices -N..N (Hermitian)."""
    k = ns(N)
    d = k[None, :] - k[:, None]
    K = np.empty(d.shape, dtype=complex)
    z = d == 0
    K[z] = (b - a) / TWO_PI
    dd = d[~z]
    K[~z] = (np.exp(1j * dd * b) - np.exp(1j * dd * a)) / (1j * dd * TWO_PI)
    return K


def band_kernel(N, Delta):
    return arc_kernel(N, -Delta, Delta).real


def lam_star(N, Delta):
    """Top eigenvalue of the concentration matrix = best single-eigenvector success (covariant)."""
    return np.linalg.eigvalsh(band_kernel(N, Delta))[-1]


def merge_arcs(arcs):
    """Union of arcs given as (a,b) with a<=b, reduced mod 2pi into [0, 2pi). Returns disjoint list."""
    pieces = []
    for a, b in arcs:
        if b - a >= TWO_PI:
            return [(0.0, TWO_PI)]
        a0 = a % TWO_PI
        b0 = a0 + (b - a)
        if b0 <= TWO_PI:
            pieces.append((a0, b0))
        else:
            pieces.append((a0, TWO_PI))
            pieces.append((0.0, b0 - TWO_PI))
    pieces.sort()
    out = []
    for a, b in pieces:
        if out and a <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def fold_success_set(phi, Delta):
    """{x on circle : |arccos(cos x) - phi| <= Delta} as disjoint arcs."""
    return merge_arcs([(phi - Delta, phi + Delta), (-phi - Delta, -phi + Delta)])


def readout_success(w, phase, arcs):
    """P(x in arcs) for the pure branch |w_phase> under the covariant readout.
    x = phase - u with u ~ (1/2pi)|W(u)|^2, so x in [a,b] <=> u in [phase-b, phase-a]."""
    N = (len(w) - 1) // 2
    tot = 0.0
    for a, b in arcs:
        K = arc_kernel(N, phase - b, phase - a)
        tot += np.real(np.conj(w) @ K @ w)
    return tot


def pair_fold_success(w, phi, Delta):
    arcs = fold_success_set(phi, Delta)
    return 0.5 * (readout_success(w, phi, arcs) + readout_success(w, -phi, arcs))
