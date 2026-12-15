"""Bias certificate of the alias-loader oracle as a function of the exponential's relative error (R1
desk).

alias_law.certificate (step 3) bounds |E Y_N - E Y| from the archived A02 bridge records. Two of
those records
depend on how the stock price is computed from the log price:
  * the closed-barrier bands: per date, a_j <= native/ideal stock ratio <= b_j, built from the
    log-prefix envelope
    lambda_j and the exponential's relative error alpha (archived: alpha 1.1136e-11, the
    Box-Muller-era Taylor exp);
  * the log-prefix envelopes lambda_j = initial + j * per_increment (used again in the clip tail
    P_fin).
This module rebuilds both for a given (alpha, per_increment, initial, lower clamp) and reruns
alias_law.certificate
unchanged on the patched records (written to a temporary directory; the archived files are only
read).

Outward choices: a_j = (1 - alpha)(1 - lambda_j) <= (1 - alpha) exp(-lambda_j);
                 b_j = (1 + alpha)(1 + lambda_j + lambda_j^2) >= (1 + alpha) exp(lambda_j)
                 (lambda_j < 1).
Check (main): with the archived alpha and lambda this must give a total >= the archived-band total
(outward), and
within 1e-9 relative of it.
Run: python3 research/oracle_cost/bias_scan.py <out.json> [alpha ...]
"""

import json
import sys
import tempfile
from fractions import Fraction as F  # noqa: N817
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from research.claim_debts_20261022.a2a import clip_split_certificate as A2A  # noqa: E402, N812
from research.oracle_cost import alias_law as AL  # noqa: E402, N812

CASES = ("B4x12", "B8x52")


def enc(x):
    x = F(x)
    return [x.numerator, x.denominator]


def archived():
    sys.set_int_max_str_digits(0)
    return {k: json.loads(p.read_text()) for k, p in A2A.INPUTS.items()}


def bands_for(data, alpha, per, init):
    """Patched copies of the bands and prefixes records for the given exp error and log-prefix
    envelope."""
    bands = json.loads(json.dumps(data["bands"]))
    pref = json.loads(json.dumps(data["prefixes"]))
    alpha = F(alpha)
    for case in CASES:
        lam_of = {}
        for p in pref["cases"][case]["prefixes"]:
            if per is not None:
                lam = F(init[case]) + p["elapsed_dates"] * F(per[case])
                p["lambda_upper"] = enc(lam)
            lam_of[p["elapsed_dates"]] = A2A.ex(p["lambda_upper"])
        for r in bands["cases"][case]["dates"]:
            lam = lam_of[r["elapsed_dates"]]
            assert lam < 1
            r["lambda_upper"] = enc(lam)
            r["a_lower"] = enc((1 - alpha) * (1 - lam))
            r["b_upper"] = enc((1 + alpha) * (1 + lam + lam * lam))
        bands["cases"][case]["alpha_upper"] = enc(alpha)
    return bands, pref


def certify(law, d, data, alpha=None, per=None, init=None, lower_clamp_raw=None):
    """alias_law.certificate on patched records. alpha None: the archived bands untouched."""
    saved = dict(A2A.INPUTS)
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        try:
            if alpha is not None:
                bands, pref = bands_for(data, alpha, per, init)
                (tmp / "bands.json").write_text(json.dumps(bands))
                (tmp / "prefixes.json").write_text(json.dumps(pref))
                A2A.INPUTS["bands"], A2A.INPUTS["prefixes"] = (
                    tmp / "bands.json",
                    tmp / "prefixes.json",
                )
            if lower_clamp_raw is not None:
                stocks = json.loads(json.dumps(data["stocks"]))
                for case in CASES:
                    stocks["cases"][case]["lower_clamp_raw"] = int(lower_clamp_raw)
                (tmp / "stocks.json").write_text(json.dumps(stocks))
                A2A.INPUTS["stocks"] = tmp / "stocks.json"
            cert, _ = AL.certificate(law, d)
        finally:
            A2A.INPUTS.clear()
            A2A.INPUTS.update(saved)
    return {
        c: dict(
            total=cert[c]["total"],
            total_exact=cert[c]["total_exact"],
            H_price=cert[c]["H_price_loaded"],
            zeta0=cert[c]["zeta0"],
            switch=cert[c]["switch"],
            gaussian_band_sum=cert[c]["gaussian_band_sum"],
            meets_target=cert[c]["meets_target"],
            headroom=cert[c]["headroom_left"],
        )
        for c in CASES
    }


def archived_alpha_and_lambda(data):
    b = data["bands"]["cases"]["B8x52"]
    return A2A.ex(b["alpha_upper"])


def main(out, *alphas):
    sys.set_int_max_str_digits(0)
    law = AL.build_law(18, 22, 14, 27)
    d = AL.ks_bound(law)["d"]
    data = archived()
    a0 = archived_alpha_and_lambda(data)
    base = certify(law, d, data)
    rebuilt = certify(law, d, data, alpha=a0)
    for c in CASES:
        t_base, t_re = F(*base[c]["total_exact"]), F(*rebuilt[c]["total_exact"])
        assert t_re >= t_base, ("rebuilt bands must be outward", c)
        assert (t_re - t_base) / t_base < F(1, 10**9), (
            "rebuilt bands drift",
            c,
            float(t_re),
            float(t_base),
        )
    rows = []
    for a in alphas:
        rows.append(
            dict(
                alpha=float(F(a)),
                alpha_text=a,
                **{c: v for c, v in certify(law, d, data, alpha=F(a)).items()},
            )
        )
        print(
            json.dumps(
                dict(alpha=a, B8x52=rows[-1]["B8x52"]["total"], B4x12=rows[-1]["B4x12"]["total"])
            ),
            flush=True,
        )
    res = dict(
        schema="oracle-cost-bias-scan-v1",
        law="alias q18 p22 h 2^-14 range 6.75",
        archived_alpha=float(a0),
        archived_bands=base,
        rebuilt_bands_archived_alpha=rebuilt,
        scan=rows,
        target=float(A2A.TARGET),
    )
    Path(out).write_text(json.dumps(res, indent=1, default=float) + "\n")
    print(
        json.dumps(dict(archived=base["B8x52"]["total"], rebuilt=rebuilt["B8x52"]["total"])),
        flush=True,
    )


if __name__ == "__main__":
    main(*sys.argv[1:])
