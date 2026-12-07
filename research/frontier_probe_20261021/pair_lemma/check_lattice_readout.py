"""Usage: python check_lattice_readout.py (prints to stdout)

Check that the discrete readout converges to the covariant formula as the offset lattice K grows."""
import os, sys
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pairlib import *
rng = np.random.default_rng(1)
N, theta = 6, np.pi/4; phi = 2*theta; Delta = 3.0/N
w = dpss_taps(N, 4.0/N) * np.exp(1j*rng.uniform(0, 2*np.pi, 2*N+1))
k = ns(N); wp = w*np.exp(1j*k*phi); wm = w*np.exp(-1j*k*phi)
rho = 0.5*(np.outer(wp, wp.conj()) + np.outer(wm, wm.conj()))
arcs = fold_success_set(phi, Delta)
G = 64
F = np.exp(1j*TWO_PI*np.outer(np.arange(G), k)/G)/np.sqrt(G)   # rows f_j^*... use conj below
for K in (16, 64, 256, 1024):
    s = 0.0
    for l in range(K):
        tau = TWO_PI*l/(G*K); D = np.exp(1j*k*tau)
        r = D[:, None]*rho*D.conj()[None, :]
        p = np.real(np.einsum('jn,nm,jm->j', F.conj(), r, F))
        x = (TWO_PI*np.arange(G)/G - tau) % TWO_PI
        mask = np.zeros(G, bool)
        for a, b in arcs: mask |= (x >= a) & (x <= b)
        s += p[mask].sum()/K
    print(K, s, s - pair_fold_success(w, phi, Delta))
