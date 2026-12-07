"""The $25.60 cap (c' = 320): selector checks, N, M and total bias.

Selector: research/call_count/cap_selector.build / exhaustive_lanes / full_width with c = 320 (same code path as the
c' = 300 build: CSA selector, step6_mbu transform, static proof, lane checks, copy_charged pricing). c = 211 must
reproduce the 77d0b0e4 selector depths. Bias: oracle 2.9015348537607025e-4 plus the pre-registered tail certificate
results/error_budget/tail_cert/r1. M uses n_levers.m_of with the 77d0b0e4 iterate depths plus 2 x (selector change).
Run (repo root): python3 -B -m research.error_budget.cap320_final <out.json>
"""
import json
import sys
from fractions import Fraction as F

from research.call_count import cap_selector as CS
from research.call_count import n_levers as nl

C_NEW = 320
ARITH = 2.9015348537607025e-4


def main(out):
    s211, snew = CS.build(211), CS.build(C_NEW)
    assert {k: s211["depth"][k] for k in CS.REF_211} == CS.REF_211
    small = [CS.exhaustive_lanes(a) for a in [(5, 3, 320, 9), (6, 4, 320, 10), (6, 5, 320, 11), (6, 5, 320, 12),
                                              (5, 4, 25, 6), (6, 4, 37, 7)]]
    fw = CS.full_width(C_NEW)
    ok = (all(x["ok"] for x in small) and fw["failures"] == 0 and snew["static_unproved"] == 0 and snew["lanes_ok"])
    delta = {k: 2 * (snew["depth"][k] - s211["depth"][k]) for k in ("v4", "free", "multi", "tree")}
    depths = {k: d + delta[k] for k, d in nl.DEPTHS.items()}
    cert = json.load(open("results/error_budget/tail_cert/r1/tail_cert.json"))
    c = nl.c_cert(nl.DELTA)
    n_old = nl.n_calls(c, nl.M_U_V4, F(8192, 211), nl.E_STAT)
    n_new = nl.n_calls(c, nl.M_U_V4, F(8192, C_NEW), nl.E_STAT)
    total = ARITH + cert["ucb_tail"]
    rec = dict(c_new=C_NEW, cap=8192 / C_NEW, selector_211=s211, selector_new=snew, exhaustive_small=small,
               full_width=fw, selector_checks_pass=bool(ok), iterate_delta_per_model=delta, depths_new=depths,
               N_v4=n_old, N_new=n_new, M_new={k: round(nl.m_of([n_new], d), 3) for k, d in depths.items()},
               tail_ucb=cert["ucb_tail"], tail_mean=cert["mean_tail"], tail_delta=cert["delta"], bias_oracle=ARITH,
               bias_total=total, bias_cap=5.5e-4, spare_after=5.5e-4 - total, fits=total <= 5.5e-4)
    json.dump(rec, open(out, "x"), indent=1)
    print(json.dumps({k: rec[k] for k in ("selector_checks_pass", "iterate_delta_per_model", "depths_new", "N_new",
                                         "M_new", "tail_ucb", "bias_total", "spare_after", "fits")}, indent=1))
    print("full width", fw, "small", [x["ok"] for x in small])


if __name__ == "__main__":
    main(sys.argv[1])
