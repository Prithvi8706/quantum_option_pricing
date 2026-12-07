"""Call-count levers for the v4 binding cell (B8x52, eps $0.001): how far N and M move under v4's window rule.

v4 rule (P2 run002, reproduced here): N = ceil(c(delta) / Delta), Delta the largest phase half-width with
sqrt(m_U (S - m_U)) Delta + S Delta^2 / 4 + 2^-39 <= e, e = 0.45 eps, S = 8192/211, m_U = price + L1, c(0.003) = 4.179.
M = 10 (N D + OH) 1e-7 / T_C, D the iterate depth (599 copies free / 827 multi-target CNOT / 1,410 CX tree, commit
77d0b0e4), OH the window overhead (524,782 2^(g - 18) + 72,498, the practice_ci.py model; g = ceil(log2(2N + 1))).

Levers measured on an iid payoff sample (payoff_sample.py; estimates, not certificates):
  cap      clip the payoff at S' = 8192/c' (c' integer, so the U2 comparator keeps its form); the clipped tail
           E[(X - S')^+] is new bias and must fit the spare bias 0.55 eps - 2.9015e-4.
  layers   layer-cake split X = sum_l clip(X - b_{l-1}, 0, w_l), each layer its own window run with its own e_l,
           delta_l (union bound, certified c(delta_l)), m_U,l; top layer capped as above.
  cv       control variate: R = Y - beta (Zg - E Zg), Zg the geometric-average basket call (closed form, no barrier);
           R is signed, so its positive and negative parts are estimated as two runs (Montanaro's signed split).
  is       importance sampling: common-factor increments drawn from N(mu, 1), payoff X = Y L, L the likelihood ratio.
Per-layer mean bounds m_U,l = m_l (1 + L1 / price): the same relative credit v4 takes, not a certificate.
Run: python3 research/call_count/n_levers.py <scratch_dir> <out.json>
"""
import json
import math
import sys
from fractions import Fraction as F
from functools import lru_cache
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "research" / "frontier_probe_20261021"))
import p2_window_constant as p2  # noqa: E402
import p2c_self_mean as sm  # noqa: E402

EPS = F(1, 1000)
E_STAT = F(9, 20) * EPS
S_V4 = F(8192, 211)
PRICE = F(str(json.load(open(p2.IN["c1"]))["port_check"]["B8x52"]["price"]))
M_U_V4 = PRICE + p2.L1
CREDIT = float(p2.L1 / PRICE)
BIAS_NOW, BIAS_CAP = 2.9015e-4, 5.5e-4
SPARE = BIAS_CAP - BIAS_NOW
DELTA = F(3, 1000)
T_C = 8.886479314695709
DEPTHS = dict(free=599, multi=827, tree=1410)


@lru_cache(None)
def c_cert(delta):
    if delta == DELTA:
        return 4.179
    return sm.certified_c(delta)[0]


def n_calls(c, m_u, S, e):
    D = p2.delta_phi(F(m_u).limit_denominator(10 ** 12), F(S), F(e).limit_denominator(10 ** 15))
    return math.ceil(F(str(c)) / D)


def overhead(N):
    g = math.ceil(math.log2(2 * N + 1))
    return 524782 * 2.0 ** (g - 18) + 72498


def m_of(runs, depth):
    calls = sum(runs)
    oh = sum(overhead(n) for n in runs)
    return 10 * (calls * depth + oh) * 1e-7 / T_C


def ms(runs):
    return {k: round(m_of(runs, d), 3) for k, d in DEPTHS.items()}


def tail(x, k):
    """E[(X - k)^+] and its one-sided 99.9% upper bound (normal approx.; an estimate)."""
    t = np.maximum(x - k, 0.0)
    return float(t.mean()), float(t.mean() + 3.09 * t.std(ddof=1) / math.sqrt(len(t)))


def cap_grid(x, bias_room):
    """Smallest S' = 8192/c' whose tail upper bound fits bias_room."""
    best = None
    for c in range(211, 8192):
        S = 8192 / c
        if S < 2 * float(M_U_V4):
            break
        tb = tail(x, S)
        if tb[1] <= bias_room:
            best = (c, S, tb)
        else:
            break
    return best


def layered(x, bounds, delta_total=DELTA, e_total=E_STAT, mean_scale=1.0):
    """Layer-cake schedule; bounds = [b1, ..., bL] (bL = top cap). Optimised e split, equal delta split."""
    L = len(bounds)
    edges = [0.0] + list(bounds)
    dl = delta_total / L
    c = c_cert(dl)
    lay = []
    for lo, hi in zip(edges[:-1], edges[1:]):
        w = hi - lo
        m = float(np.clip(x - lo, 0.0, w).mean()) * mean_scale
        mu = m * (1 + CREDIT)
        lay.append(dict(lo=lo, hi=hi, w=w, m=m, m_u=min(mu, w / 2)))
    # e_l proportional to sqrt(c sqrt(m_u (w - m_u))) minimises sum c sqrt(v_l)/e_l
    wts = [math.sqrt(c * math.sqrt(l["m_u"] * (l["w"] - l["m_u"]))) for l in lay]
    runs = []
    for l, wt in zip(lay, wts):
        e = float(e_total) * wt / sum(wts)
        l["e"] = e
        l["N"] = n_calls(c, l["m_u"], l["w"], e) if l["m"] > 0 else 0
        runs.append(l["N"])
    return dict(c=c, delta_each=float(dl), layers=lay, N=sum(runs), runs=runs, M=ms(runs))


def main():
    sd, out = Path(sys.argv[1]), sys.argv[2]
    res = dict(inputs=dict(price=float(PRICE), m_u_v4=float(M_U_V4), S_v4=float(S_V4), e=float(E_STAT),
                           bias_now=BIAS_NOW, bias_cap=BIAS_CAP, spare_bias=SPARE, depths=DEPTHS, T_C=T_C))
    # baseline
    n0 = n_calls(4.179, M_U_V4, S_V4, E_STAT)
    res["baseline"] = dict(N=n0, M=ms([n0]), sqrt_v=math.sqrt(float(M_U_V4 * (S_V4 - M_U_V4))))
    d0 = np.load(sd / "mu0.npz")
    x = d0["X"]
    res["sample"] = dict(n=int(len(x)), mean=float(x.mean()), sd=float(x.std(ddof=1)), max=float(x.max()),
                         p_zero=float((x == 0).mean()), quantiles={str(q): float(np.quantile(x, q))
                                                                    for q in (0.9, 0.99, 0.999, 0.9999)})
    res["sample"]["tail"] = {str(k): tail(x, k) for k in (10, 12, 14, 16, 18, 20, 22, 24, 26, 28)}
    # 1. cap on Y (spare bias)
    cg = cap_grid(x, SPARE)
    nc = n_calls(4.179, M_U_V4, cg[1], E_STAT)
    res["cap"] = dict(c_prime=cg[0], S=cg[1], tail_bias=cg[2], N=nc, M=ms([nc]),
                      half_spare=None)
    cg2 = cap_grid(x, SPARE / 2)
    res["cap"]["half_spare"] = dict(c_prime=cg2[0], S=cg2[1], N=n_calls(4.179, M_U_V4, cg2[1], E_STAT))
    # sensitivity of N to S (no bias accounting)
    res["N_vs_S"] = {str(s): n_calls(4.179, M_U_V4, s, E_STAT) for s in (38.82, 34, 30, 26, 22, 18, 14, 10)}
    # 2. layer cake on Y, top capped at cg[1]
    top = cg[1]
    lays = {}
    for name, b in {"2:[6]": [6, top], "2:[8]": [8, top], "2:[10]": [10, top], "2:[4]": [4, top],
                    "3:[4,10]": [4, 10, top], "3:[3,8]": [3, 8, top], "4:[2,5,10]": [2, 5, 10, top],
                    "2:[8] uncapped": [8, float(S_V4)]}.items():
        lays[name] = layered(x, b)
    res["layers"] = lays
    # 3. control variate
    zg = d0["Zg"]
    cov = np.cov(x, zg)
    beta = cov[0, 1] / cov[1, 1]
    ezg = float(zg.mean())
    cv = {}
    for bname, b in (("beta_opt", beta), ("beta_1", 1.0)):
        r = x - b * (zg - ezg)
        pos, neg = np.maximum(r, 0), np.maximum(-r, 0)
        cv[bname] = dict(beta=float(b), sd=float(r.std(ddof=1)), var_ratio=float(r.var() / x.var()),
                         pos_mean=float(pos.mean()), neg_mean=float(neg.mean()), pos_max=float(pos.max()),
                         neg_max=float(neg.max()), corr=float(np.corrcoef(x, zg)[0, 1]))
        # each part capped with half the spare bias, two runs, delta split, e split optimised by layered()
        cp_, cn_ = cap_grid(pos, SPARE / 2), cap_grid(neg, SPARE / 2)
        if cp_ and cn_:
            a = layered(pos, [cp_[1]], delta_total=DELTA / 2, e_total=E_STAT)  # placeholder e, re-split below
            bpart = layered(neg, [cn_[1]], delta_total=DELTA / 2, e_total=E_STAT)
            # joint e split across the two runs
            c = c_cert(DELTA / 2)
            ls = [a["layers"][0], bpart["layers"][0]]
            wts = [math.sqrt(c * math.sqrt(l["m_u"] * (l["w"] - l["m_u"]))) for l in ls]
            runs = [n_calls(c, l["m_u"], l["w"], float(E_STAT) * w / sum(wts)) for l, w in zip(ls, wts)]
            cv[bname].update(cap_pos=cp_[1], cap_neg=cn_[1], N_runs=runs, N=sum(runs), M=ms(runs))
        else:
            cv[bname].update(note="no cap fits the bias room", cap_pos=cp_, cap_neg=cn_)
        # single-run shifted form: X' = R + shift >= 0 needs shift >= neg_max (capped)
        shift = cn_[1] if cn_ else float(neg.max())
        xs = np.maximum(r + shift, 0)
        cs = cap_grid(xs, SPARE / 2) if cn_ else None
        if cs:
            mu = float(xs.mean()) * (1 + CREDIT)
            n1 = n_calls(c_cert(DELTA), mu, cs[1], E_STAT)
            cv[bname]["shifted_single"] = dict(shift=shift, S=cs[1], m=float(xs.mean()), N=n1, M=ms([n1]))
    res["control_variate"] = cv
    # 4. importance sampling (common-factor drift mu)
    isr = {}
    for f in sorted(sd.glob("mu0.*.npz")):
        d = np.load(f)
        xi = d["X"]
        cgi = cap_grid(xi, SPARE)
        row = dict(mu=float(d["mu"]), n=int(len(xi)), mean=float(xi.mean()), sd=float(xi.std(ddof=1)),
                   max=float(xi.max()))
        if cgi:
            ni = n_calls(4.179, M_U_V4, cgi[1], E_STAT)
            row.update(cap=cgi[1], tail_bias=cgi[2], N=ni, M=ms([ni]))
            row["layers_2:[6]"] = {k: v for k, v in layered(xi, [6, cgi[1]]).items() if k in ("N", "M", "runs")}
        isr[str(float(d["mu"]))] = row
    # same-size plain subsample for a like-for-like cap
    xs4 = x[: 2 ** 22]
    cg4 = cap_grid(xs4, SPARE)
    isr["0.0 (first 2^22)"] = dict(cap=cg4[1], N=n_calls(4.179, M_U_V4, cg4[1], E_STAT))
    res["importance_sampling"] = isr
    # 5. estimator constant: certified c table and the DPSS optimum (computed separately)
    res["c_table"] = {str(d): c_cert(d) for d in (F(3, 1000), F(3, 2000), F(1, 1000), F(3, 4000))}
    with open(out, "w") as fh:
        json.dump(res, fh, indent=1, default=str)
    print(json.dumps(res, indent=1, default=str)[:6000])


if __name__ == "__main__":
    main()
