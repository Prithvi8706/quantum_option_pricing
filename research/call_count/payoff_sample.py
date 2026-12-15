"""Call-count levers (Dec 7): iid payoff sample for the B8x52 knock-out basket Asian, plus the extra variables the
call-count analysis needs (geometric-average control, common-factor sum for importance sampling).

Same contract as research/claim_debts_20261022/u1/eb_sample.py (continuous GBM at the 52 dates, 8 assets,
S0 = K = 100, H = 140 on the date baskets, sigma 0.3, rho 0.4, r 0.03, T 1):
    Y = e^{-rT} (A - 100)^+ 1{max_j B_j < 140},  A = mean_{i,j} S_i(t_j),  B_j = mean_i S_i(t_j).
Importance sampling (mu != 0): the 52 common-factor increments are drawn from N(mu, 1) instead of N(0, 1); the
likelihood ratio is L = exp(-mu sum_j z0_j + 52 mu^2 / 2), and the saved payoff is X = Y L (E_Q[X] = E_P[Y]).
Saved per path (float64): X, Zg (geometric average of all 416 prices, e^{-rT}(G - 100)^+, no barrier) times L.
This is a classical model of the payoff law, not the circuit's finite loader; label meas (iid PRNG is assm).

Run: python3 research/call_count/payoff_sample.py <out.npz> <n_log2> <mu> [seed]
"""
import math
import sys
import time

import numpy as np

NA, NT = 8, 52
S0, K, H, SIG, RHO, R, T = 100.0, 100.0, 140.0, 0.3, 0.4, 0.03, 1.0
CHUNK = 2 ** 14


def chunk(rng, m, mu):
    dt = T / NT
    t = dt * np.arange(1, NT + 1)
    z0 = rng.standard_normal((m, NT)) + mu
    w0 = np.cumsum(z0, axis=1) * math.sqrt(dt)
    wi = np.cumsum(rng.standard_normal((m, NA, NT)), axis=2) * math.sqrt(dt)
    x = math.log(S0) + (R - 0.5 * SIG * SIG) * t + SIG * (math.sqrt(RHO) * w0[:, None, :] + math.sqrt(1 - RHO) * wi)
    s = np.exp(x)
    b = s.mean(axis=1)
    alive = (b < H).all(axis=1)
    a = b.mean(axis=1)
    disc = math.exp(-R * T)
    y = disc * np.maximum(a - K, 0.0) * alive
    g = np.exp(x.mean(axis=(1, 2)))
    zg = disc * np.maximum(g - K, 0.0)
    lr = np.exp(-mu * z0.sum(axis=1) + NT * mu * mu / 2) if mu else np.ones(m)
    return y * lr, zg * lr, lr


def main():
    out, n_log2, mu = sys.argv[1], int(sys.argv[2]), float(sys.argv[3])
    seed = int(sys.argv[4]) if len(sys.argv) > 4 else 20261207
    n = 2 ** n_log2
    rng = np.random.default_rng([seed, NA, NT, int(round(mu * 1e6))])
    X, Z, L = np.empty(n), np.empty(n), np.empty(n)
    t0 = time.perf_counter()
    for s in range(0, n, CHUNK):
        x, z, lr = chunk(rng, min(CHUNK, n - s), mu)
        X[s:s + len(x)], Z[s:s + len(x)], L[s:s + len(x)] = x, z, lr
    np.savez(out, X=X, Zg=Z, L=L, mu=mu, n=n, seed=seed, wall_s=time.perf_counter() - t0)
    print(dict(n=n, mu=mu, mean=X.mean(), sd=X.std(ddof=1), max=X.max(), p0=(X == 0).mean(),
               wall_s=round(time.perf_counter() - t0, 1)))


if __name__ == "__main__":
    main()
