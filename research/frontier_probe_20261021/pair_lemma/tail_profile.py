"""Usage: python tail_profile.py OUT.json

Where does the 0.003 failure mass sit for the optimal window at the real size? Fraction of 1 - lambda0
lying beyond |u| > k*Delta, for DPSS and the v4 Kaiser window at N = 82,950."""
import sys, os, json
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pairlib import dpss_taps, kaiser_taps
from pair_worst_case import antideriv_eval
N = 82950
out = {}
for name, w, c in (("DPSS", None, 4.172980795569392), ("Kaiser_b3.87", kaiser_taps(N, 3.87), 4.179)):
    D = c / N
    if w is None:
        w = dpss_taps(N, D)
    L = 1 << int(np.ceil(np.log2(4 * len(w))))
    row = {}
    G0 = lambda s: antideriv_eval(w, L, s)[0]
    tot_fail = 1 - (G0(D) - G0(-D))
    for k in (1.5, 2, 5, 10, 100, 1000):
        inside = G0(k * D) - G0(-k * D)
        row[f"beyond_{k}Delta"] = (1 - inside) / tot_fail
    inside = G0(np.pi / 2) - G0(-np.pi / 2)
    row["beyond_pi_over_2"] = (1 - inside) / tot_fail
    row["fail"] = tot_fail
    out[name] = row
    print(name, json.dumps(row))
json.dump(out, open(sys.argv[1], "w"), indent=1)
