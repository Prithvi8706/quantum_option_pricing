"""N, M and total bias for the built $27.31 cap (c' = 300), from the selector check and the tail certificate.

Inputs: results/call_count/cap_selector.json (iterate depth change per copy model),
        results/call_count/tail_cert/r1/tail_cert.json (pre-registered EB upper bound on E[(Y - S')^+]).
Run (repo root): python3 -m research.call_count.cap_final results/call_count/cap_final.json
"""
import json
import sys
from fractions import Fraction as F

from research.call_count import n_levers as nl

C_NEW = 300


def main(out):
    sel = json.load(open("results/call_count/cap_selector.json"))
    cert = json.load(open("results/call_count/tail_cert/r1/tail_cert.json"))
    delta = sel["iterate_delta_per_model"]
    depths = {k: d + delta.get(k, 0) for k, d in nl.DEPTHS.items()}
    S_old, S_new = F(8192, 211), F(8192, C_NEW)
    c = nl.c_cert(nl.DELTA)
    n_old = nl.n_calls(c, nl.M_U_V4, S_old, nl.E_STAT)
    n_new = nl.n_calls(c, nl.M_U_V4, S_new, nl.E_STAT)
    m_old = {k: round(nl.m_of([n_old], d), 3) for k, d in nl.DEPTHS.items()}
    m_new = {k: round(nl.m_of([n_new], d), 3) for k, d in depths.items()}
    total = nl.BIAS_NOW + cert["ucb_tail"]
    rec = dict(c_new=C_NEW, cap=float(S_new), N_old=n_old, N_new=n_new, depths_new=depths,
               M_old=m_old, M_new=m_new, tail_ucb=cert["ucb_tail"], tail_mean=cert["mean_tail"],
               tail_delta=cert["delta"], bias_oracle_cost=nl.BIAS_NOW, bias_total=total, bias_cap=nl.BIAS_CAP,
               bias_spare_after=nl.BIAS_CAP - total, fits=total <= nl.BIAS_CAP)
    json.dump(rec, open(out, "x"), indent=1)
    print(json.dumps(rec, indent=1))


if __name__ == "__main__":
    main(sys.argv[1])
