"""Lever 2, Fourier route: extra amplitude-estimation work for g(A) = disc*max(A-K,0) on survival (A
in [0,H)).
Cosine series on [0,H] (even extension, so no jump at the ends): g = c0 + sum_k c_k cos(k pi A / H).
Each k>=1 term needs E[cos(.) 1_B] in [-1,1], loaded as (1+mu)/2, so twice the work per unit error;
c0 needs P(survive).
Optimal error split for total error eps (errors add linearly, worst case): work = (sum sqrt(w_k
|c_k|))^2 / eps.
Direct route (v4): amplitude = 211*Y/2^53, so one unit of amplitude error is P_norm = 2^13/211
dollars: work = P_norm/eps.
RSS split (errors independent): work = (sum (w_k |c_k|)^(2/3))^(3/2) / eps.
Run: python3 research/oracle_cost/lever2_fourier.py <out.json>"""

import json
import sys
import numpy as np

K, H, disc = 100.0, 140.0, 1067016148260 / 2**40
Pn = 2**13 / 211
x = np.linspace(0, H, 2_000_001)
g = disc * np.maximum(x - K, 0)
c0 = np.trapezoid(g, x) / H


def ck(k):  # closed form of (2/H) int_K^H disc (A-K) cos(k pi A/H) dA
    a = k * np.pi / H
    return 2 / H * disc * ((H - K) * np.sin(a * H) / a + (np.cos(a * H) - np.cos(a * K)) / a**2)


assert abs(ck(3) - 2 / H * np.trapezoid(g * np.cos(3 * np.pi * x / H), x)) < 1e-6
ks = np.arange(1, 2_000_001)
c = ck(ks)
ac = np.abs(c)
tail = np.cumsum(ac[::-1])[::-1]  # tail[n] = sum_{k>=n+1}
out = []
for bias in (1e-1, 1e-2, 1e-3, 1e-4):
    n = int(np.argmax(tail < bias))  # terms 1..n kept, bias of the rest < bias
    lin = (np.sqrt(abs(c0)) + np.sqrt(2 * ac[:n]).sum()) ** 2 / Pn
    rss = (abs(c0) ** (2 / 3) + ((2 * ac[:n]) ** (2 / 3)).sum()) ** 1.5 / Pn
    out.append(
        dict(truncation_bias_dollars=bias, terms=n, work_ratio_linear=lin, work_ratio_rss=rss)
    )
print(json.dumps(dict(c0=c0, P_norm=Pn, rows=out), indent=1))
json.dump(dict(c0=c0, P_norm=Pn, rows=out), open(sys.argv[1], "w"), indent=1)
