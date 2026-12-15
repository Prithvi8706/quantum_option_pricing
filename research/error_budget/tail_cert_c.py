"""Certificate for the clipping bias of a payoff cap S' = 8192/c' (copy of research/call_count/tail_cert.py with c' and the
seed taken from the environment, CAP_C and CAP_SEED, and output under results/error_budget/tail_cert/RUN).
Error-budget run (Dec 7): c' = 320 ($25.60), seed [2026120732, 8, 52], chosen on the exploration sample (seed 20261207)
before this draw; the protocol below is written before any draw.

Original docstring follows.

The capped oracle estimates E[min(Y, S')], so its bias is E[(Y - S')^+] >= 0 (one-sided). This script bounds
it from above with an iid raw-payoff sample of FIXED size and the one-sided empirical-Bernstein bound of
Maurer & Pontil (2009, Thm 4), the same pattern as research/claim_debts_20261022/u1/eb_sample.py:

    UCB = mean + sqrt(2 V ln(2/delta) / n) + 7 R ln(2/delta) / (3 (n - 1))     (one-sided, prob >= 1 - delta)

with V the unbiased sample variance of T = (Y - S')^+ / R scaled to [0, 1], then multiplied back by R.
Range: on survival A <= max_j B_j < 140, so Y < 40 e^{-rT} and T lies in [0, R], R = 40 e^{-rT} - S'.

Pre-registration (fixed before any draw, recorded in protocol.json which is written FIRST, exclusive create):
  n = 2^23, no pilot, no stopping rule; seed [2026120731, 8, 52] (not used in any earlier run); delta_T = 1e-4.
  The exploration samples behind cap_table.json used other seeds (payoff_sample.py, 20261207) and are not reused.

Run (repo root):  CAP_C=320 CAP_SEED=2026120732 python3 -B research/error_budget/tail_cert_c.py RUN
Writes results/call_count/tail_cert/RUN/{protocol.json, tail_cert.json}.
"""
import hashlib
import json
import math
import os
import sys
import time

sys.path.insert(0, os.getcwd())
import numpy as np  # noqa: E402

RUN = sys.argv[1]
OUT = os.path.join("results", "error_budget", "tail_cert", RUN)
NA, NT = 8, 52
S0, K, H, SIG, RHO, R, T = 100.0, 100.0, 140.0, 0.3, 0.4, 0.03, 1.0
C_NEW = int(os.environ["CAP_C"])
S_CAP = 8192.0 / C_NEW
Y_MAX = 40.0 * math.exp(-R * T)
RANGE = Y_MAX - S_CAP
N_TOTAL = 2 ** 23
CHUNK = 2 ** 15
SEED = [int(os.environ["CAP_SEED"]), 8, 52]
DELTA_T = 1e-4


def chunk_payoffs(rng, m):
    dt = T / NT
    t = dt * np.arange(1, NT + 1)
    w0 = np.cumsum(rng.standard_normal((m, NT)), axis=1) * math.sqrt(dt)
    wi = np.cumsum(rng.standard_normal((m, NA, NT)), axis=2) * math.sqrt(dt)
    x = math.log(S0) + (R - 0.5 * SIG * SIG) * t + SIG * (math.sqrt(RHO) * w0[:, None, :] + math.sqrt(1 - RHO) * wi)
    b = np.exp(x).mean(axis=1)
    alive = (b < H).all(axis=1)
    return math.exp(-R * T) * np.maximum(b.mean(axis=1) - K, 0.0) * alive


def main():
    os.makedirs(OUT, exist_ok=False)
    proto = dict(script="research/error_budget/tail_cert_c.py",
                 script_sha256=hashlib.sha256(open(__file__, "rb").read()).hexdigest(),
                 n=N_TOTAL, seed=SEED, delta=DELTA_T, cap=S_CAP, c_new=C_NEW, range=RANGE, y_max=Y_MAX,
                 bound="Maurer-Pontil 2009 Thm 4, one-sided, on T/R in [0,1]",
                 written_utc=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
    with open(os.path.join(OUT, "protocol.json"), "x", encoding="utf-8") as f:
        json.dump(proto, f, indent=1)
    rng = np.random.default_rng(SEED)
    t0 = time.perf_counter()
    n, s1, s2, ymax, nclip = 0, [], [], -math.inf, 0
    while n < N_TOTAL:
        y = chunk_payoffs(rng, min(CHUNK, N_TOTAL - n))
        tl = np.maximum(y - S_CAP, 0.0)
        s1.append(math.fsum(tl.tolist()))
        s2.append(math.fsum((tl * tl).tolist()))
        ymax = max(ymax, float(y.max()))
        nclip += int((tl > 0).sum())
        n += y.size
    S1, S2 = math.fsum(s1), math.fsum(s2)
    mean = S1 / n
    var = (S2 - S1 * S1 / n) / (n - 1)
    lg = math.log(2.0 / DELTA_T)
    v01 = var / RANGE ** 2
    ucb01 = mean / RANGE + math.sqrt(2 * v01 * lg / n) + 7 * lg / (3 * (n - 1))
    rec = dict(protocol=proto, n=n, mean_tail=mean, var_tail=var, n_clipped=nclip, max_payoff=ymax,
               ucb_tail=ucb01 * RANGE, delta=DELTA_T, wall_s=time.perf_counter() - t0, numpy=np.__version__,
               label="meas; iid-ness of the PRNG stream is assm (as in U1)")
    with open(os.path.join(OUT, "tail_cert.json"), "x", encoding="utf-8") as f:
        json.dump(rec, f, indent=1)
    print(json.dumps({k: rec[k] for k in ("n", "mean_tail", "ucb_tail", "n_clipped", "max_payoff", "wall_s")}))


if __name__ == "__main__":
    main()
