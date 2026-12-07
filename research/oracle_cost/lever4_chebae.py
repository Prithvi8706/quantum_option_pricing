"""Lever 4: ChebAE (Rall & Fuller, Quantum 7, 937 (2023), arXiv:2207.08628v3) under v4's
conventions.

v4's binding cell (P2 run002, B8x52, eps 0.001, e = 0.45 eps, span S = 8192/211, mean bound m =
price + L1, fail 3/1000)
uses the certified Kaiser window: N = ceil(4.179 / Delta) = 100,924 controlled iterate calls, a
DETERMINISTIC count
that is valid for every amplitude below the mean bound. This script asks what ChebAE needs for the
same job.

ChebAE is reimplemented from the paper (Sec. 3) and the authors' notebook (qiskit-community/ChebAE,
chebae.ipynb):
Clopper-Pearson intervals at delta / T with T = ceil(log_r(1 / (2 eps))), r = 2, Nshots = 100, nu =
8, degree chosen
by find_next_cheb with growth >= r, tallies reset only on a degree change, early rounds Nshots shots
and late rounds
one shot when err_max (a_max - a_min) / |T_d(a_max)^2 - T_d(a_min)^2| < nu eps, stop when a_max -
a_min <= 2 eps.
Its variable a is the argument of the Chebyshev polynomial: a shot at degree d returns 1 with
probability T_d(a)^2.
For a Grover iterate and odd d = 2k + 1 this is sin^2(d theta) with sin^2 theta = p, so a = sqrt(p).
Its eps is an
error on sqrt(p), so for v4's error on p we set eps_a from |p_hat - p| <= 2 sqrt(p_max) eps_a +
eps_a^2 <= e_p,
p_max = m / S (the same mean bound the window uses), e_p = (e - 2^-39) / S (the same readout term).

Cost per shot in iterate units: k = floor(d / 2) Grover iterates plus one state preparation A, which
is half an
iterate (the iterate holds A and A-dagger). The notebook counts only k; both are reported. ChebAE's
count is random,
so the mean, the 99.7th percentile and the largest run are reported, each as the worst over an
amplitude grid.
Coverage: the paper proves it only by reference to IQAE's proof and checks it numerically at a =
0.5, delta = 0.05.
The code below recomputes a delta / T interval after every round, including repeated looks at one
degree, so the
union bound over T intervals does not cover every look. Coverage at delta = 0.003 is therefore
MEASURED here, not
certified, and the row is labelled modelled.

Run (repo root): python3 research/oracle_cost/lever4_chebae.py <out.json> [runs_per_amplitude]
[seed]
"""

import json
import math
import sys
import time
from fractions import Fraction
from pathlib import Path

import numpy as np
from scipy.stats import beta as beta_dist

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "research" / "frontier_probe_20261021"))
import p2_window_constant as p2  # noqa: E402

T_C = 8.886479314695709
D_EFF = 972.27064  # step 7 iterate (supply binding), ledger_step7.json
OH_WINDOW = 597280  # step 7 window overhead layers (not needed by ChebAE)
N_WINDOW = 100924


def m_of(n_iter, oh):
    return 10 * (n_iter * D_EFF + oh) * 1e-7 / T_C


def cp(heads, flips, alpha):
    lo = 0.0 if heads == 0 else beta_dist.ppf(alpha / 2, heads, flips - heads + 1)
    hi = 1.0 if heads == flips else beta_dist.ppf(1 - alpha / 2, heads + 1, flips - heads)
    return lo, hi


def max_error_cp(alpha, n):
    return max((cp(c, n, alpha)[1] - cp(c, n, alpha)[0]) / 2 for c in range(n + 1))


def cheb(d, a):
    return math.cos(d * math.acos(a))


def invert(a_int, d, p):
    th = math.acos(a_int)
    c = math.pi / (2 * d)
    t = math.floor(th / c)
    root = math.acos(2 * p - 1) / (2 * d)
    th = root if t % 2 == 0 else 2 * c - root
    th += math.pi * (t // 2) / d
    return math.cos(th)


def find_next_cheb(a_min, a_max, min_deg, odd):
    lo, hi = math.acos(a_max), math.acos(a_min)
    if hi - lo <= 0:
        return None
    d = int((math.pi / 2) / (hi - lo))
    if odd and d % 2 == 0:
        d -= 1
    while d >= min_deg and d >= 1:
        if int(2 * d * lo / math.pi) == int(2 * d * hi / math.pi):
            return d
        d -= 2 if odd else 1
    return None


def chebae(a_true, eps, delta, rng, nu=8, r=2, nshots=100, odd=True, err_cache={}):
    T = int(math.ceil(math.log(1 / (2 * eps)) / math.log(r)))
    dT = delta / T
    key = (dT, nshots)
    if key not in err_cache:
        err_cache[key] = max_error_cp(dT, nshots)
    err_max = err_cache[key]
    a_min, a_max, heads, flips, d = 0.0, 1.0, 0, 0, 1
    k_iter, shots, rounds = 0, 0, 0
    while a_max - a_min > 2 * eps:
        dn = find_next_cheb(a_min, a_max, d * r, odd)
        if dn is not None:
            d, heads, flips = dn, 0, 0
        gap = abs(cheb(d, a_max) ** 2 - cheb(d, a_min) ** 2)
        n = 1 if gap > 0 and err_max * (a_max - a_min) / gap < nu * eps else nshots
        heads += int(rng.binomial(n, cheb(d, a_true) ** 2))
        flips += n
        shots += n
        k_iter += n * (d // 2)
        pl, ph = cp(heads, flips, dT)
        mid = (a_min + a_max) / 2
        x, y = sorted((invert(mid, d, pl), invert(mid, d, ph)))
        a_min, a_max = max(a_min, x - 1e-15), min(a_max, y + 1e-15)
        rounds += 1
        if rounds > 10**6:
            raise RuntimeError("no convergence")
    return dict(
        k_iter=k_iter,
        shots=shots,
        rounds=rounds,
        a_hat=(a_min + a_max) / 2,
        a_min=a_min,
        a_max=a_max,
        covered=a_min <= a_true <= a_max,
    )


def main():
    out = Path(sys.argv[1])
    runs = int(sys.argv[2]) if len(sys.argv) > 2 else 400
    seed = int(sys.argv[3]) if len(sys.argv) > 3 else 20261206
    sig = p2.load(p2.IN["sigma"])["cases"]
    price = Fraction(str(p2.load(p2.IN["c1"])["port_check"]["B8x52"]["price"]))
    S, m = Fraction(8192, 211), price + p2.L1
    e = Fraction(9, 20) * Fraction("0.001")
    Delta = p2.delta_phi(m, S, e)
    n_win = math.ceil(Fraction("4.179") / Delta)
    assert n_win == N_WINDOW, n_win
    p_max = float(m / S)
    e_p = float((e - p2.READOUT) / S)
    eps_a = -math.sqrt(p_max) + math.sqrt(p_max + e_p)  # 2 sqrt(p_max) eps_a + eps_a^2 = e_p
    se = float(Fraction(str(sig["B8x52"]["sigma_q"])) / e)
    res = dict(
        schema="oracle-cost-lever4-chebae-v1",
        seed=seed,
        runs_per_amplitude=runs,
        cell=dict(
            price=float(price),
            m=float(m),
            S=float(S),
            e=float(e),
            Delta=float(Delta),
            N_window=n_win,
            p_max=p_max,
            e_p=e_p,
            eps_a=eps_a,
            sigma_over_e=se,
        ),
        baseline=dict(N=n_win, M=m_of(n_win, OH_WINDOW), k=n_win / se),
        validation=[],
        rows=[],
    )
    rng = np.random.default_rng(seed)
    # 1) validation against the paper's Empirical Claim 18: a = 0.5, delta = 0.05, mean queries ~
    # 4.66 / eps (notebook
    # count k per shot, odd = False as in the notebook's defaults); the paper's fit is within ~20%
    # of the mean.
    for ev in (1e-3, 1e-4):
        t0 = time.time()
        q = [chebae(0.5, ev, 0.05, rng, odd=False) for _ in range(200)]
        mean = float(np.mean([x["k_iter"] for x in q]))
        res["validation"].append(
            dict(
                a=0.5,
                eps=ev,
                delta=0.05,
                odd=False,
                runs=200,
                mean_k=mean,
                C=mean * ev,
                paper_C=4.66,
                fail=sum(not x["covered"] for x in q),
                secs=round(time.time() - t0, 1),
            )
        )
        print("validation", res["validation"][-1], flush=True)
    # 2) v4 cell: delta = 0.003, amplitude a = sqrt(p) over p in (0, p_max]
    grid = [p_max * f for f in (1.0, 0.75, 0.5, 0.25, 0.1, 0.01)]
    for odd in (True, False):
        for p in grid:
            t0 = time.time()
            a = math.sqrt(p)
            q = [chebae(a, eps_a, 0.003, rng, odd=odd) for _ in range(runs)]
            it = np.array([x["k_iter"] + 0.5 * x["shots"] for x in q])
            kk = np.array([x["k_iter"] for x in q])
            perr = np.array([abs(x["a_hat"] ** 2 - p) for x in q])
            row = dict(
                odd=odd,
                p=p,
                a=a,
                runs=runs,
                fail_a=int(sum(not x["covered"] for x in q)),
                fail_p=int((perr > e_p).sum()),
                iter_mean=float(it.mean()),
                iter_p997=float(np.quantile(it, 0.997)),
                iter_max=float(it.max()),
                k_only_mean=float(kk.mean()),
                shots_mean=float(np.mean([x["shots"] for x in q])),
                secs=round(time.time() - t0, 1),
            )
            for lab in ("mean", "p997", "max"):
                n = row[f"iter_{lab}"]
                row[f"M_{lab}"] = m_of(n, 0)
                row[f"ratio_{lab}_vs_window"] = n / n_win
            res["rows"].append(row)
            print(json.dumps(row), flush=True)
    for odd in (True, False):
        rr = [x for x in res["rows"] if x["odd"] == odd]
        res[f"worst_over_a_odd_{odd}"] = {
            lab: max(x[f"iter_{lab}"] for x in rr) for lab in ("mean", "p997", "max")
        }
        res[f"worst_over_a_odd_{odd}"].update(
            {f"M_{lab}": m_of(v, 0) for lab, v in list(res[f"worst_over_a_odd_{odd}"].items())}
        )
        res[f"worst_over_a_odd_{odd}"]["fail_p_total"] = sum(x["fail_p"] for x in rr)
        res[f"worst_over_a_odd_{odd}"]["runs_total"] = sum(x["runs"] for x in rr)
    res["thresholds"] = dict(
        N_for_M10_no_overhead=10 * T_C / (10 * 1e-7 * D_EFF),
        N_for_M1_no_overhead=1 * T_C / (10 * 1e-7 * D_EFF),
    )
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(res, indent=1) + "\n")
    print("baseline", res["baseline"], "worst odd", res["worst_over_a_odd_True"], flush=True)


if __name__ == "__main__":
    main()
