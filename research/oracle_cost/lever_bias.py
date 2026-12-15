"""Bias certificate for a lever build (base-2 exponential and its successors), via
bias_scan.certify.

Reads the lever's proofs (step4_splice.json: proofs.constants with natural-log-domain literal
errors, proofs.error
with the exponential's relative error alpha) and rebuilds the log-prefix envelope outward:
    per_increment = (e_common + e_idio) * B + e_drift + (2 + extra) * ln2_hi * EPS
    initial       = e_initial
B is the pinned Box-Muller internal radius (as in the archived per-increment record), EPS = 2^-40
the raw floor.
In base 2 one raw unit of the log register is ln2 * 2^-40 in natural log, so each floor costs ln2 *
EPS < EPS;
ln2_hi = 0.6931471805599454 (above ln2) keeps it outward.
Lower clamp: base 2 clips at exactly -16 log2 units = -16 ln2 = -12193974156572.967 raw natural Q40
units; the
certificate takes an integer raw clamp and a higher clamp only shortens the margin above it, so
-12193974156572 is outward.
Run: python3 -m research.oracle_cost.lever_bias <step4_splice.json> <out.json> [alpha_override]
"""

import json
import sys
from fractions import Fraction as F  # noqa: N817
from pathlib import Path

from research.claim_debts_20261022.a2a import clip_split_certificate as A2A  # noqa: N812
from research.oracle_cost import alias_law as AL  # noqa: N812
from research.oracle_cost import bias_scan as BS  # noqa: N812

LN2_HI = F("0.6931471805599454")
LOWER_CLAMP_BASE2 = -12193974156572


def floor_units(proofs):
    """Current C3+S1+E3+A1 splice requires two extra raw units. Fail closed on drift."""
    extra = proofs.get("extra_floor_units_per_increment", 0)
    expected = 2 if "combo_e3" in proofs["error"] else 0
    if type(extra) is not int or extra != expected:
        raise ValueError(f"expected {expected} extra floor units per increment, got {extra!r}")
    return 2 + extra


def envelope(proofs):
    sys.set_int_max_str_digits(0)
    radius = json.loads(A2A.INPUTS["radius"].read_text())
    B = A2A.ex(radius["internal_radius_upper"])
    c = proofs["constants"]
    e = {k: F(c[k]["log_domain_error_upper_text"]) for k in ("common", "idio", "drift", "initial")}
    per = (e["common"] + e["idio"]) * B + e["drift"] + floor_units(proofs) * LN2_HI * A2A.EPS
    return per, e["initial"], B


def main(splice, out, alpha=None):
    sys.set_int_max_str_digits(0)
    res = json.loads(Path(splice).read_text())
    proofs = res["proofs"]
    combo = res.get("combo_cuts")
    if combo is not None or "combo_e3" in proofs["error"]:
        if not combo or combo["cuts"] != ["C3", "S1", "E3", "A1"] or floor_units(proofs) != 4:
            raise ValueError("unsupported or incomplete combination splice")
    per, init, B = envelope(proofs)
    alpha = F(alpha) if alpha is not None else F(proofs["error"]["alpha_upper_text"])
    law = AL.build_law(18, 22, 14, 27)
    d = AL.ks_bound(law)["d"]
    data = BS.archived()
    old = A2A.ex(data["prefixes"]["cases"]["B8x52"]["per_increment_error_upper"])
    cert = BS.certify(
        law,
        d,
        data,
        alpha=alpha,
        per={c: per for c in BS.CASES},
        init={c: init for c in BS.CASES},
        lower_clamp_raw=LOWER_CLAMP_BASE2,
    )
    rep = dict(
        schema="oracle-cost-lever-bias-v1",
        splice=str(splice),
        alpha=float(alpha),
        per_increment=float(per),
        per_increment_archived=float(old),
        initial=float(init),
        radius=float(B),
        lower_clamp_raw=LOWER_CLAMP_BASE2,
        target=float(A2A.TARGET),
        cert=cert,
    )
    Path(out).write_text(json.dumps(rep, indent=1, default=float) + "\n")
    print(
        json.dumps(
            dict(
                alpha=float(alpha),
                per=float(per),
                old_per=float(old),
                init=float(init),
                B8x52=cert["B8x52"]["total"],
                B4x12=cert["B4x12"]["total"],
                meets=cert["B8x52"]["meets_target"],
            ),
            indent=1,
            default=float,
        )
    )


if __name__ == "__main__":
    main(*sys.argv[1:])
