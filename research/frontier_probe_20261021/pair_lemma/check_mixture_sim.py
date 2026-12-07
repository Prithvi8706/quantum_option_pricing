"""Usage: python check_mixture_sim.py OUT.json

 simulate the actual QAE window circuit on a 2-dim Grover plane and check
(i) Q's eigenphases are +-2theta, (ii) A|0> has weight exactly 1/2 on each eigenvector,
(iii) the reduced register state equals 1/2(|w_phi><w_phi| + |w_-phi><w_-phi|) (cross terms vanish),
(iv) the discrete readout (inverse QFT over G points, averaged over K offsets) matches the
covariant formula used in pairlib, and (v) the folded pair success on a theta grid."""
import os, sys, json
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pairlib import *

def grover(theta):
    A = np.array([[np.cos(theta), -np.sin(theta)], [np.sin(theta), np.cos(theta)]])  # basis (bad, good)
    S0 = np.diag([-1.0, 1.0]); Schi = np.diag([1.0, -1.0])
    Q = -A @ S0 @ A.T @ Schi
    return A, Q

out = {"checks": []}
rng = np.random.default_rng(1)
for N in (3, 6, 10):
    for theta in (1e-3, 0.05, 0.4, np.pi/4, 1.2, np.pi/2 - 0.05, np.pi/2 - 1e-3):
        phi = 2 * theta
        A, Q = grover(theta)
        ev = np.angle(np.linalg.eigvals(Q))
        psi0 = A @ np.array([1.0, 0.0])
        _, V = np.linalg.eig(Q)
        weights = np.abs(V.conj().T @ psi0) ** 2
        w = dpss_taps(N, 4.0 / N) if N > 2 else np.ones(2*N+1)/np.sqrt(2*N+1)
        w = w * np.exp(1j * rng.uniform(0, 2*np.pi, len(w)))  # arbitrary complex taps for generality
        # joint state sum_n w_n |n> (x) Q^n A|0>
        Qinv = np.linalg.inv(Q)
        joint = np.array([w[i] * (np.linalg.matrix_power(Q, n) if n >= 0 else np.linalg.matrix_power(Qinv, -n)) @ psi0
                          for i, n in enumerate(ns(N))])  # (2N+1, 2)
        rho = joint @ joint.conj().T
        k = ns(N)
        wp = w * np.exp(1j * k * phi); wm = w * np.exp(-1j * k * phi)
        rho_mix = 0.5 * (np.outer(wp, wp.conj()) + np.outer(wm, wm.conj()))
        # discrete readout: G >= 2N+1, offset tau = 2 pi l/(G K)
        G, K = 64, 64
        Delta = 3.0 / N
        arcs = fold_success_set(phi, Delta)
        def in_arcs(x):
            x = x % TWO_PI
            return any(a <= x <= b for a, b in arcs)
        succ_disc = 0.0
        for l in range(K):
            tau = TWO_PI * l / (G * K)
            D = np.exp(1j * k * tau)
            r = (D[:, None] * rho * D.conj()[None, :])
            # register index n -> position n mod G; inverse QFT outcome j prob = <f_j| r |f_j>, f_j = e^{2pi i n j/G}/sqrt(G)
            for j in range(G):
                f = np.exp(1j * TWO_PI * k * j / G) / np.sqrt(G)
                p = np.real(f.conj() @ r @ f)
                xhat = TWO_PI * j / G - tau
                if in_arcs(xhat):
                    succ_disc += p / K
        succ_cov = pair_fold_success(w, phi, Delta)
        out["checks"].append(dict(N=N, theta=theta, eig_phases=sorted(ev.tolist()), weights=sorted(weights.tolist()),
                                  max_rho_diff=float(np.abs(rho - rho_mix).max()),
                                  succ_discrete=succ_disc, succ_covariant=succ_cov))
for c in out["checks"]:
    print(f"N={c['N']:2d} theta={c['theta']:.4f} phases={np.round(c['eig_phases'],4)} w={np.round(c['weights'],6)} "
          f"rho_diff={c['max_rho_diff']:.1e} disc={c['succ_discrete']:.6f} cov={c['succ_covariant']:.6f}")
json.dump(out, open(sys.argv[1], "w"), indent=1)
