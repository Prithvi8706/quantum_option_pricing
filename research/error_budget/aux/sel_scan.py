import json, sys
from research.call_count.cap_selector import build
out = {}
for c in (211, 300, 308, 309, 310, 311, 312, 316, 320, 321):
    r = build(c); out[c] = r
    print(c, r["popcount"], r["depth"], r["ccx"], r["static_unproved"], r["lanes_ok"], flush=True)
json.dump(out, open(sys.argv[1], "w"), indent=1)
