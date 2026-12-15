"""Bias certificate (alias_law via bias_scan.certify) for coarser loader / fewer fraction bits, on the d=14 lever stack.
Reproduces 2.9015348537607025e-4 at (q18 p22 h14, per 4.6287e-12, init 8.78e-14, alpha 1.0330e-8) first."""
import sys, json
sys.path.insert(0, sys.argv[1]); sys.set_int_max_str_digits(0)
from fractions import Fraction as F
from research.oracle_cost import alias_law as AL, bias_scan as BS
d14 = json.load(open(sys.argv[1] + "/results/oracle_cost/dec7_levers/lever5_narrow_exp/d14_on_levers124/bias.json"))
alpha, per, init = F(str(d14["alpha"])), F(str(d14["per_increment"])), F(str(d14["initial"]))
data = BS.archived()
rows = []
def run(tag, q=18, p=22, h=14, r4=27, a=alpha, pscale=1, iscale=1):
    law = AL.build_law(q, p, h, r4); d = AL.ks_bound(law)["d"]
    c = BS.certify(law, d, data, alpha=a, per={k: per * pscale for k in BS.CASES},
                   init={k: init * iscale for k in BS.CASES}, lower_clamp_raw=d14["lower_clamp_raw"])
    t = float(c["B8x52"]["total"]); rows.append(dict(tag=tag, q=q, p=p, h=h, alpha=float(a), pscale=pscale, d=float(d), total=t))
    print(tag, "%.6e" % t, flush=True)
run("base d14 (reproduce 2.9015e-4)")
for p in (20, 18, 17, 16):
    run(f"coin bits {p}", p=p)
run("h 2^-13, q17", q=17, h=13)
for s, tag in ((4, "F 38 (per x4)"), (16, "F 36 (per x16)"), (256, "F 32 (per x256)")):
    run(tag + " per only", pscale=s, iscale=s)
json.dump(rows, open(sys.argv[2], "w"), indent=1)
