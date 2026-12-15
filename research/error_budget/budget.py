"""Error-budget levers (Dec 7): how far M moves when the spare bias reserve is spent, under v4's own rules.

Facts this script takes as inputs (each read from the repo, not retyped where a file exists):
  * e = 0.45 eps is a convention, not a lemma: P2 (docs/frontier_probe_20261021/P2_DERIVATION.md) takes any e;
    the classical comparator uses the same share (research/frontier_classical_20261001/fit.py SHARE = 0.45,
    c2_timing.t_c); r2_scope44/PREREGISTRATION.md fixes e = 0.45 eps; headline_m_probe.py lists e = eps as the
    named departure "zero_bias_e_eq_eps" (quantum side only, classical T_C unchanged).
  * bias used: oracle 2.9015348537607025e-4 (lever 5 d = 14, results/oracle_cost/dec7_levers/.../bias.json) plus the
    $27.31 cap tail certificate 5.208246679587651e-5 (results/call_count/tail_cert/r1). The ln2 term 1.25857e-4 comes
    from an outside code review of 77d0b0e4 and is NOT reproduced here; every table is given with and without it.

Option A (sampling gets the spare): e = eps - bias_used.
  A1 one-sided: quantum e grows, classical T_C stays at 0.45 eps (the shape of v4's zero_bias departure).
  A2 symmetric: each side spends its own leftover; classical bias is taken as eps/10 (the float32 admission check),
                so e_C = 0.9 eps and T_C scales as (0.45 / 0.9)^(1/r), r = 0.600 (preint fitted rate, c10 STATUS.md).
                Pure power law; the fixed part of T_C is ignored, which favours quantum. Label: modelled.
Cap (bias spent as clipping tail, e fixed at 0.45 eps): c' grid on an exploration sample (seed 20261207, 2^24,
  payoff_sample.py), with the EB bound the fresh certificate would give predicted by plugging the exploration
  mean and variance into tail_cert's formula at n = 2^23. A prediction, not a certificate.
Mix: cap and A1 together (bias = arith + tail(c'), e = eps - bias), best c'.

M uses n_levers.m_of with the $27.31 cap build's iterate depths (cap_selector.json: multi 825) for every c' near 300;
other c' were not rebuilt (selector depth for other constants: assm equal).
Run (repo root): python3 -B -m research.error_budget.budget <exploration.npz> <out.json>
"""
import json
import math
import sys
from fractions import Fraction as F

import numpy as np

from research.call_count import n_levers as nl

EPS = 1e-3
ARITH = 2.9015348537607025e-4
LN2_REVIEW = 1.25857e-4
CERT300 = json.load(open("results/call_count/tail_cert/r1/tail_cert.json"))
SEL = json.load(open("results/call_count/cap_selector.json"))
DEPTHS = {k: d + SEL["iterate_delta_per_model"].get(k, 0) for k, d in nl.DEPTHS.items()}
R_CLASSICAL = 0.600
Y_MAX = 40.0 * math.exp(-0.03)
N_CERT, DELTA_T = 2 ** 23, 1e-4
C = nl.c_cert(nl.DELTA)


def M(n):
    return {k: round(nl.m_of([n], d), 3) for k, d in DEPTHS.items()}


def N(S, e):
    return nl.n_calls(C, nl.M_U_V4, F(S).limit_denominator(10 ** 9), F(e).limit_denominator(10 ** 15))


def eb_predict(mean, var, S):
    R = Y_MAX - S
    lg = math.log(2.0 / DELTA_T)
    return R * (mean / R + math.sqrt(2 * var / R ** 2 * lg / N_CERT) + 7 * lg / (3 * (N_CERT - 1)))


def main(npz, out):
    x = np.load(npz)["X"]
    S300 = 8192 / 300
    rec = dict(inputs=dict(arith=ARITH, cap300_tail_cert=CERT300["ucb_tail"], ln2_review=LN2_REVIEW, depths=DEPTHS,
                           c=C, r_classical=R_CLASSICAL))
    # ---- baseline (the built $27.31 cap) ----
    n0 = N(S300, 0.45 * EPS)
    rec["baseline"] = dict(N=n0, M=M(n0))
    # ---- option A ----
    A = []
    for ln2 in (False, True):
        used = ARITH + CERT300["ucb_tail"] + (LN2_REVIEW if ln2 else 0)
        e = EPS - used
        n = N(S300, e)
        m1 = M(n)
        tc_scale = (0.45 / 0.9) ** (1 / R_CLASSICAL)
        m2 = {k: round(v / tc_scale, 3) for k, v in m1.items()}
        A.append(dict(ln2_counted=ln2, bias_used=used, e_over_eps=e / EPS, N=n, A1_M=m1, A2_classical_scale=tc_scale,
                      A2_M=m2))
    rec["option_A"] = A
    # ---- cap grid ----
    rows = []
    for c in range(300, 341):
        S = 8192 / c
        t = np.maximum(x - S, 0.0)
        mean, var = float(t.mean()), float(t.var(ddof=1))
        pred = eb_predict(mean, var, S)
        n = N(S, 0.45 * EPS)
        rows.append(dict(c=c, S=S, tail_mean=mean, tail_eb_pred=pred, n_clipped=int((t > 0).sum()), N=n, M=M(n),
                         total_no_ln2=ARITH + pred, total_ln2=ARITH + pred + LN2_REVIEW))
    rec["cap_grid"] = rows
    for tag, key in (("no_ln2", "total_no_ln2"), ("ln2", "total_ln2")):
        ok = [r for r in rows if r[key] <= 5.5e-4]
        rec[f"cap_best_{tag}"] = ok[-1] if ok else None
    # ---- mix: cap + A1 ----
    mix = {}
    for ln2 in (False, True):
        best = None
        for r in rows:
            used = ARITH + r["tail_eb_pred"] + (LN2_REVIEW if ln2 else 0)
            if used > 5.5e-4:
                continue
            n = N(r["S"], EPS - used)
            if best is None or n < best["N"]:
                best = dict(c=r["c"], bias_used=used, e_over_eps=(EPS - used) / EPS, N=n, M=M(n))
        mix["ln2" if ln2 else "no_ln2"] = best
    rec["mix_cap_A1"] = mix
    json.dump(rec, open(out, "x"), indent=1)
    print(json.dumps({k: rec[k] for k in ("baseline", "option_A", "cap_best_no_ln2", "cap_best_ln2", "mix_cap_A1")},
                     indent=1))
    for r in rows[::4]:
        print(r["c"], round(r["S"], 3), "%.3e %.3e" % (r["tail_mean"], r["tail_eb_pred"]), r["N"], r["M"])


if __name__ == "__main__":
    main(*sys.argv[1:])
