"""Step 3 accounting: weight each leaf's measured T change by its forward-call count in the step 6
iterate.
Run: python3 zx_account.py <source.json> <leaves_dir> <results.jsonl>... (later files override
earlier for a key)"""

import json
import sys
from collections import Counter

src = json.load(open(sys.argv[1]))
L = sys.argv[2]
calls = Counter(c["leaf"] for c in src["forward_calls"])
ccx = {k: json.load(open(f"{L}/{k}.json"))["resources"]["ccx"] for k in src["library_keys"]}
fin = sum(calls[k] * ccx[k] for k in ccx)
res = {}
for f in sys.argv[3:]:
    for line in open(f):
        if not line.startswith("{"):
            continue
        d = json.loads(line)
        if "op" not in d or d.get("ccx", 0) == 0:
            continue
        tin = d.get("t_v4_covered", d.get("t_v4"))
        tout = d.get("t_out", d.get("t_full_reduce"))
        ands = d.get("ands_covered", d["ccx"])
        res[d["key"]] = dict(
            op=d["op"], ccx=d["ccx"], ands=ands, t_in=tin, t_out=tout, calls=calls[d["key"]]
        )
cov = sum(r["calls"] * r["ands"] for r in res.values())
saved_T = sum(r["calls"] * (r["t_in"] - r["t_out"]) for r in res.values())  # noqa: N816
rows = sorted(res.values(), key=lambda r: -r["calls"] * r["ccx"])
for r in rows:
    print(r)
print(
    json.dumps(
        dict(
            financial_ccx=fin,
            leaves_with_toffolis=sum(1 for k in ccx if ccx[k] > 0),
            leaves_measured=len(res),
            iterate_ands_covered=cov,
            fraction_covered=cov / fin,
            T_saved_on_covered=saved_T,
            ccx_equiv_saved=saved_T / 4,
        )
    )
)
