"""Lever 5: census of the carry-over levers not yet measured on the step 7 circuit (branch
oracle-cost).

Reads the step 6 library (the iterate step 7 uses) and the step 7 ledger, and records, for each
remaining lever on the
"Carry-over to your oracle" list, the measured fact that decides it:

1. Select-swap / QROAM lookups (papers 12, 61): for each lookup leaf, the Toffoli count of the
forward lookup
   (2^m - 2) + (2^s - 1) b at every split s, from the leaf's own q and b; reports whether the built
   s is the minimum.
2. Carry runways / coset representation (paper 56): census of add/sub/lt leaves (72-bit words,
prefix carries); the
   Toffoli total if every one of them were a ripple adder of n - 1 = 71 Toffolis with no depth
   limit, and M at that
   count. Runways only trade depth for Toffolis, so this is a ceiling, not a design.
3. The floor shared by every Toffoli-only lever: M with the 940-layer Toffoli depth binding (supply
below depth).
4. What M 10 and M 1 need at this N (both a Toffoli cut and a depth cut).

Run (repo root): python3 research/oracle_cost/lever5_census.py <s6_asm_dir> <s6_mbu_leaves_dir>
<ledger_step7.json> <out.json>
"""

import json
import sys
from collections import Counter
from pathlib import Path

T_C = 8.886479314695709
N = 100924
OH = 597280
WORD = 72


def m_of(ccx, depth):
    d_eff = max(depth, 4 * ccx / 1e5)
    return 10 * (N * d_eff + OH) * 1e-7 / T_C


def main():
    asm, leaves, ledger_p, out = (
        Path(sys.argv[1]),
        Path(sys.argv[2]),
        Path(sys.argv[3]),
        Path(sys.argv[4]),
    )
    src = json.loads((asm / "source.json").read_text())
    led = json.loads(ledger_p.read_text())
    calls = Counter(c["leaf"] for c in src["forward_calls"])
    lib = {k: json.loads((leaves / f"{k}.json").read_text()) for k in src["library_keys"]}
    it = led["iterate"]
    ccx0, depth0 = it["ccx"], it["toffoli_depth"]
    assert abs(m_of(ccx0, depth0) - led["M"]) < 1e-9, (m_of(ccx0, depth0), led["M"])
    res = dict(
        schema="oracle-cost-lever5-census-v1", baseline=dict(ccx=ccx0, depth=depth0, M=led["M"])
    )

    # 1. lookups
    rows = []
    for k, d in lib.items():
        if d["op"] != "lookup":
            continue
        s6 = d["oracle_cost_step6"]
        s6 = (
            s6 if isinstance(s6, dict) else eval(s6, {"__builtins__": {}})
        )  # stored as a repr string in some leaves
        q = d["params"]["bits"]
        fwd = d["resources"]["ccx"]
        decoder, swap = s6["mbu_direct"], s6["mbu_pool"]
        # recover the built split from decoder = 2^m - 2 and swap = (2^s - 1) b
        m = (decoder + 2).bit_length() - 1
        assert (1 << m) - 2 == decoder, (k, decoder)
        s = q - m
        noop = s6.get("noop_ccx", 0) // 2  # forward swaps on all-zero table bits, dropped by step 6
        b = (swap + noop) // ((1 << s) - 1)
        assert b * ((1 << s) - 1) == swap + noop and decoder + swap == fwd, (
            k,
            decoder,
            swap,
            noop,
            fwd,
        )
        cost = {ss: (1 << (q - ss)) - 2 + ((1 << ss) - 1) * b for ss in range(0, q)}
        best = min(cost, key=cost.get)
        rows.append(
            dict(
                key=k,
                table=d["params"]["table"],
                q=q,
                s_built=s,
                data_bits=b,
                forward_ccx=fwd,
                forward_ccx_formula=cost[s],
                noop_dropped=noop,
                best_s=best,
                best_ccx=cost[best],
                calls=calls[k],
                iterate_ccx=2 * calls[k] * fwd,
                at_optimum=best == s,
            )
        )
    res["lookups"] = rows
    res["lookup_share"] = sum(r["iterate_ccx"] for r in rows) / ccx0

    # 2. adders and comparators
    arith = []
    for k, d in lib.items():
        if d["op"] in ("add", "sub", "lt") and d["resources"]["ccx"] > 0:
            arith.append(
                dict(
                    key=k,
                    op=d["op"],
                    ccx=d["resources"]["ccx"],
                    calls=calls[k],
                    iterate_ccx=2 * calls[k] * d["resources"]["ccx"],
                )
            )
    a_tot = sum(r["iterate_ccx"] for r in arith)
    ripple = sum(2 * r["calls"] * (WORD - 1) for r in arith)
    ccx_ripple = ccx0 - a_tot + ripple
    res["adders"] = dict(
        rows=arith,
        iterate_ccx=a_tot,
        share=a_tot / ccx0,
        ripple_ceiling_ccx=ccx_ripple,
        M_ripple_ceiling_depth_unchanged=m_of(ccx_ripple, depth0),
        note="ceiling: ripple adders have Toffoli depth about 71 each, so depth would rise far "
        "above 940; runways sit between ripple and prefix on both axes",
    )

    # 3. floor of every Toffoli-only lever
    res["toffoli_only_floor"] = dict(
        M=m_of(0, depth0),
        depth=depth0,
        ccx_where_depth_binds=depth0 * 1e5 / 4,
        cut_needed_to_reach_floor=1 - depth0 * 1e5 / 4 / ccx0,
    )
    # 4. targets
    d10 = 10 * T_C / (10 * 1e-7) - OH
    d1 = 1 * T_C / (10 * 1e-7) - OH
    res["targets"] = dict(
        M10=dict(D_eff=d10 / N, ccx_max=d10 / N * 1e5 / 4, depth_max=int(d10 / N)),
        M1=dict(D_eff=d1 / N, ccx_max=d1 / N * 1e5 / 4, depth_max=int(d1 / N)),
    )
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(res, indent=1) + "\n")
    for r in rows:
        print(
            r["table"],
            "q",
            r["q"],
            "s",
            r["s_built"],
            "b",
            r["data_bits"],
            "fwd",
            r["forward_ccx"],
            "best s",
            r["best_s"],
            r["best_ccx"],
            "optimum",
            r["at_optimum"],
        )
    print(
        "lookup share",
        res["lookup_share"],
        "adders",
        res["adders"]["share"],
        "ripple ceiling M",
        res["adders"]["M_ripple_ceiling_depth_unchanged"],
        "floor",
        res["toffoli_only_floor"],
        res["targets"],
    )


if __name__ == "__main__":
    main()
