"""Hash-tied bias certificate for the locked M build.

Sums three terms, each tied by sha256 to the file it came from:
    lever  : log-prefix envelope bias of the lever build (lever_bias via bias_scan.certify on
    step4_splice.json),
             which already carries the base-2 floor term 2 * ln2_hi * EPS per increment
    fold   : the selector fold literal 40 * rho dollars, read from the final build's fold.json
    tail   : the payoff-cap clipping bias, Maurer-Pontil upper bound from tail_cert.json (delta adds
    to the
             failure probability, the PRNG independence is an assumption as in U1)
and checks the total against the 5.5e-4 dollar target.
Run: python3 -m research.oracle_cost.bias_lock <step4_splice.json> <fold.json> <tail_cert.json>
<out.json> [files...]
Extra files are hashed into the record (scripts, target json) so a reviewer can see what the numbers
belong to.
"""

import hashlib
import json
import sys
from pathlib import Path

from research.oracle_cost import lever_bias as LB  # noqa: N812

TARGET = 5.5e-4


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def main(splice, fold, tail, out, *extra):
    lever_out = Path(out).with_name(Path(out).stem + "_lever.json")
    LB.main(splice, str(lever_out))
    lev = json.loads(lever_out.read_text())
    lever = float(lev["cert"]["B8x52"]["total"])
    fd = json.loads(Path(fold).read_text())
    rho = fd.get("rho")
    if rho is None:
        rho = fd["selector"]["rho"]
    fold_bias = 40.0 * float(rho)
    td = json.loads(Path(tail).read_text())
    tail_bias = float(td["ucb_tail"])
    total = lever + fold_bias + tail_bias
    files = [splice, fold, tail, str(lever_out)] + list(extra)
    rep = dict(
        schema="oracle-cost-bias-lock-v1",
        target=TARGET,
        terms=dict(lever=lever, fold=fold_bias, tail=tail_bias),
        rho=float(rho),
        tail_delta=td.get("delta"),
        tail_paths=td.get("n"),
        total=total,
        headroom=TARGET - total,
        meets_target=total <= TARGET,
        labels=dict(
            lever="computed (exact rational certificate)",
            fold="computed from fold.json rho",
            tail="measured (Maurer-Pontil UCB; PRNG independence assumed)",
        ),
        sha256={str(f): sha(f) for f in files},
    )
    Path(out).write_text(json.dumps(rep, indent=1) + "\n")
    print(json.dumps({k: rep[k] for k in ("terms", "total", "headroom", "meets_target")}, indent=1))


if __name__ == "__main__":
    main(*sys.argv[1:])
