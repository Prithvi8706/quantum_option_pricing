"""Practice-style confidence on the quantum side at the binding cell (B8x52, $0.001, e = 0.45 eps).

Estimator: the P2 window estimator (direction-select, N calls give n = -N..N, G-point readout with a
uniform
known offset), so the phase error U has density F(u)/2pi, F(u) = sum_d r_d e^{idu} / r_0, r = tap
autocorrelation. Everything below is exact in float64: interval probabilities from the r_d series,
and moments
from E[cos U] = r_1/r_0, E[cos 2U] = r_2/r_0. Dollar estimate: S sin^2(theta + U/2), theta =
asin(sqrt(m/S)).

  A  v4 rule (reproduced): N = ceil(4.179 / Delta), Kaiser beta 3.87, gamma 0, delta 0.003.
  B  single shot, exact error law at the true amplitude (no worst case over the amplitude, no
  certification
     slack, no mean credit): min N with P(|X| + 2^-39 <= e) >= 1 - delta, best window found.
  B2 single shot, normal-approximation interval 2.576 sd(X) <= e (a model interval), with its exact
  coverage.
  C  R independent shots, Student-t 99% over shots (the classical-practice analog): t_{R-1}
  sd/sqrt(R) + |bias|
     + 2^-39 <= e; total calls R n; Monte Carlo coverage from the exact law.
Analysis only: v4 stays as it is. Run: python3 research/oracle_cost/practice_ci.py <out.json>
"""

import json
import math
import sys
import numpy as np
from scipy import special, stats

S = 8192 / 211
M_TRUE = 3.2816193580246855  # results/frontier_classical_20261001/c1 price, B8x52
SIGMA_Q = 5.183395545396595  # results/frontier_classical_20261001/sigma_dev, B8x52
E = 0.45 * 0.001
READ = 2.0**-39
A = M_TRUE / S
TH = math.asin(math.sqrt(A))
SE = SIGMA_Q / E
# step 7 (76c2d6a9) M inputs
N7, D_EFF, T_C = 100924, 972.27064, 8.886479314695709
OH_PREP_G18, OH_REST = 524782, 597280 - 524782
DF_FACTOR = 17.346359168921165


def taps(N, kind, beta=0.0, gamma=0.0):
    n = np.arange(-N, N + 1)
    if kind == "sine":
        return np.sin(np.pi * (n + N + 1) / (2 * N + 2))
    x = n / N
    w = special.i0(beta * np.sqrt(np.clip(1 - x * x, 0, None))) - gamma
    w[0] = w[-1] = (1 - gamma) / 2
    return w


def autocorr(w):
    L = 1 << int(math.ceil(math.log2(2 * len(w))))
    f = np.fft.rfft(w, L)
    r = np.fft.irfft(f * np.conj(f), L)[: len(w)]
    return r


def interval_prob(r, u1, u2):
    d = np.arange(1, len(r))
    return (r[0] * (u2 - u1) + 2 * np.sum(r[1:] * (np.sin(d * u2) - np.sin(d * u1)) / d)) / (
        2 * np.pi * r[0]
    )


def success_intervals(err):
    lo, hi = A - err / S, A + err / S
    s_lo, s_hi = math.sqrt(max(lo, 0.0)), math.sqrt(hi)
    v = [(math.asin(s_lo), math.asin(s_hi)), (-math.asin(s_hi), -math.asin(s_lo))]
    return [(2 * (a - TH), 2 * (b - TH)) for a, b in v]


def p_ok(r):
    return sum(interval_prob(r, a, b) for a, b in success_intervals(E - READ))


def moments(r):
    rho1, rho2 = r[1] / r[0], r[2] / r[0]
    ec = math.cos(2 * TH) * rho1  # E cos(2 theta + U)
    ec2 = (1 + math.cos(4 * TH) * rho2) / 2  # E cos^2(2 theta + U)
    mean_hat = S * (1 - ec) / 2
    return mean_hat - M_TRUE, (S / 2) * math.sqrt(max(ec2 - ec * ec, 0.0))


def r_of(N, win):
    return autocorr(taps(N, *win))


def bisect(pred, lo, hi):
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if pred(mid):
            hi = mid
        else:
            lo = mid
    return hi


def M_of(total_calls, shots, n_per_shot):  # noqa: N802
    g = max(1, math.ceil(math.log2(2 * n_per_shot + 1)))
    oh = shots * (OH_PREP_G18 * 2.0 ** (g - 18) + OH_REST)
    m = 10 * (total_calls * D_EFF + oh) * 1e-7 / T_C
    m0 = 10 * (total_calls * D_EFF) * 1e-7 / T_C
    return dict(M=m, M_zero_overhead=m0, overhead_layers=oh, g=g)


def main():
    out = dict(
        inputs=dict(S=S, m_true=M_TRUE, sigma_q=SIGMA_Q, e=E, a=A, theta=TH, sigma_over_e=SE)
    )
    rA = r_of(N7, ("kaiser", 3.87, 0.0))
    out["A_v4"] = dict(N=N7, k=N7 / SE, P_ok_exact_true_amplitude=p_ok(rA), **M_of(N7, 1, N7))
    print("A", out["A_v4"], flush=True)
    wins = {f"kaiser g0 b{b / 100:.2f}": ("kaiser", b / 100, 0.0) for b in range(250, 481, 10)}
    wins.update(
        {f"kaiser g1 b{b / 100:.2f}": ("kaiser", b / 100, 1.0) for b in range(200, 481, 10)}
    )
    wins["sine"] = ("sine",)
    resB = {}
    for delta in (0.003, 0.01):
        best = None
        for name, win in wins.items():
            n = bisect(lambda N: p_ok(r_of(N, win)) >= 1 - delta, 20000, 200000)
            if best is None or n < best[0]:
                best = (n, name, win)
        n, name, win = best
        # refine beta in 0.01 steps around the best
        if win[0] == "kaiser":
            for b in np.arange(win[1] - 0.09, win[1] + 0.095, 0.01):
                w2 = ("kaiser", round(float(b), 2), win[2])
                n2 = bisect(lambda N: p_ok(r_of(N, w2)) >= 1 - delta, 20000, 200000)
                if n2 < n:
                    n, name, win = n2, f"kaiser g{int(win[2])} b{w2[1]:.2f}", w2
        resB[str(delta)] = dict(
            window=name, N=n, k=n / SE, P_ok=p_ok(r_of(n, win)), **M_of(n, 1, n)
        )
        print("B", delta, resB[str(delta)], flush=True)
    out["B_single_exact"] = resB
    # B2 normal approximation with the sine window
    z = stats.norm.ppf(0.995)
    for name, win in (("sine", ("sine",)),):
        n = bisect(
            lambda N: z * moments(r_of(N, win))[1] + abs(moments(r_of(N, win))[0]) + READ <= E,
            2000,
            400000,
        )
        r = r_of(n, win)
        out["B2_normal_approx"] = dict(
            window=name, N=n, k=n / SE, exact_coverage=p_ok(r), **M_of(n, 1, n)
        )
        print("B2", out["B2_normal_approx"], flush=True)
    # C replicate Student-t; window: sine and the Kaiser with the smallest sd
    nref = 20000
    cand = {"sine": ("sine",)}
    cand.update({f"kaiser g1 b{b / 100:.2f}": ("kaiser", b / 100, 1.0) for b in range(0, 301, 10)})
    sds = {k: moments(r_of(nref, w))[1] * nref for k, w in cand.items()}
    out["C_sd_times_n_by_window"] = {k: v for k, v in sorted(sds.items(), key=lambda kv: kv[1])[:6]}
    out["C_dollar_scale_S_sqrt_a1ma_pi_over_2"] = S * math.sqrt(A * (1 - A)) * math.pi / 2
    bestw = min(sds, key=sds.get)
    win = cand[bestw]
    resC = {}
    for R in (2, 3, 4, 5, 6, 7, 8, 9, 10, 12, 16, 24, 32):
        t = stats.t.ppf(0.995, R - 1)

        def ok(n):
            mu, sd = moments(r_of(n, win))
            return t * sd / math.sqrt(R) + abs(mu) + READ <= E

        n = bisect(ok, 200, 2000000)
        mu, sd = moments(r_of(n, win))
        resC[R] = dict(
            window=bestw,
            t=t,
            n_per_shot=n,
            total=R * n,
            k=R * n / SE,
            bias=mu,
            sd=sd,
            **M_of(R * n, R, n),
        )
        print("C", R, resC[R], flush=True)
    out["C_replicate_student_t"] = resC
    Rb = min(resC, key=lambda R: resC[R]["M"])
    out["C_best_R"] = Rb
    rng = np.random.default_rng(20261206)
    mc = {}
    for R in sorted({Rb, 16}):
        n = resC[R]["n_per_shot"]
        L = 1 << int(math.ceil(math.log2(64 * (2 * n + 1))))
        w = taps(n, *win)
        buf = np.zeros(L)
        buf[: len(w)] = w
        p = np.abs(np.fft.fft(buf)) ** 2 / (L * np.dot(w, w))
        u = 2 * np.pi * np.fft.fftfreq(L)
        x = S * np.sin(TH + u / 2) ** 2 - M_TRUE
        cdf = np.cumsum(p)
        cdf /= cdf[-1]
        trials = 400000
        xs = x[np.minimum(np.searchsorted(cdf, rng.random((trials, R))), L - 1)]
        m, s = xs.mean(1), xs.std(1, ddof=1)
        h = stats.t.ppf(0.995, R - 1) * s / math.sqrt(R)
        mc[R] = dict(
            n=n,
            trials=trials,
            coverage_of_t_interval=float((np.abs(m) <= h).mean()),
            P_abs_error_le_e=float((np.abs(m) <= E).mean()),
            halfwidth_median=float(np.median(h)),
            P_halfwidth_le_e=float((h <= E).mean()),
        )
        print("MC", R, mc[R], flush=True)
    out["C_monte_carlo"] = mc
    out["symmetric_guaranteed_M"] = M_of(N7, 1, N7)["M"] / DF_FACTOR
    json.dump(out, open(sys.argv[1], "w"), indent=1, default=float)


if __name__ == "__main__":
    main()
