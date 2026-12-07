"""Step 3 (branch oracle-cost): the alias loader's law, its exact table and its bias certificate (R1
desk).

The loader replaces Box-Muller. Each normal Z is drawn from its own fresh uniform registers:
    idx  : Q_BITS uniform bits (alias table entry)
    coin : P_BITS uniform bits (keep/alias choice)
    fine : FINE_BITS uniform bits (position inside the bin)
and Z = X0 + h * bin + fine * 2^-40, bin = own[idx] if coin < keep[idx] else alias[idx].
h = 2^-H_EXP, X0 = -RANGE. Bins cover [-RANGE, RANGE). Bin masses are differences of the normal CDF
at
the bin edges rounded to 2^-(Q_BITS + P_BITS); Walker's alias construction on those integers is
exact, so
the loaded law is the rounded histogram law with a uniform 2^-40 grid inside each bin (verified
below by
rebuilding every bin's mass from the table).

Bias certificate (B8x52 and B4x12), reusing the A2a clip-split structure and the run002 records:

    |E Y_N - E Y| <= H'_price + zeta0 + 40 * min(1, P_fin(C') + sum_j min(1, g0_j + A'_j))

  * d: Kolmogorov distance between one loaded normal and N(0,1) (sup over closed and open
    half-lines),
       d <= max edge CDF rounding error + h^2/(8 sqrt(2 pi e)) + max bin mass * 2^-FINE_BITS,
       with the tails beyond +-RANGE counted in the edge errors.
  * H'_price = n_normals * 2 * CAP * d. The ideal payoff disc*1{all baskets < 140}*(A - 100)^+ is,
    in each
       single normal (all other normals fixed), zero or increasing and then zero after knock-out,
       because every
       basket and the average are increasing in every normal (positive coefficients). Its total
       variation is at
       most 2 * CAP (payoffs lie in [0, 40], run002 fixed_both_payoffs_safe_cap). Jordan
       decomposition plus the
       layer-cake formula give |E_F f - E_G f| <= TV(f) * d per coordinate; a
       coordinate-by-coordinate hybrid
       over independent normals sums the terms.
  * A'_j = 2 * d * (na + 1) * j. The ideal basket at elapsed date j is strictly increasing and
    continuous in
       each of its (na+1)*j normals, so {B in band} is an interval in each coordinate and its
       probability moves
       by at most 2*d per coordinate.
  * zeta0, g0_j: the A2a chains, unchanged. They depend on the native-to-ideal log envelope lambda_j
    only
       through monotone envelopes. With exact loaded normals the per-increment error drops from
       (|a|+|b|)*delta + (e_a+e_b)*B + e_mu + 2*eps to (e_a+e_b)*RANGE + e_mu + 2*eps (delta = 0,
       RANGE <= B), so lambda'_j <= lambda_j and the archived a_j, b_j, g0_j, zeta0 stay valid upper
       bounds.
  * P_fin(C'): Bernstein under the loaded law with the exact loaded mean and second moment and |Z|
    <= RANGE,
       union over the run002 clipable sites (a superset, since the loaded normals have a smaller
       range).

Rigour: R1 desk. Normal CDF values from mpmath at 60 digits, with a stated 1e-40 margin and an
assertion that
no rounding decision is within 1e-30 of a tie. Every other number is an exact rational or rounded
outward.
Run: python -m research.oracle_cost.alias_law <out_dir> [q_bits] [p_bits] [h_exp] [range_times_4]
"""

import hashlib
import json
import sys
from fractions import Fraction as F  # noqa: N817
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from research.claim_debts_20261022.a2a import clip_split_certificate as A2A  # noqa: E402, N812

Q40 = 1 << 40
CAP = 40
TARGET = F(11, 20000)  # 0.55 * eps at eps = $0.001
MARGIN = F(1, 10**40)


def phi_table(edges, dps=60):
    import mpmath as mp

    mp.mp.dps = dps
    return [mp.ncdf(mp.mpf(x.numerator) / x.denominator) for x in edges]


def build_law(q_bits=18, p_bits=22, h_exp=14, range4=27):
    """Return the exact table and law. range4: RANGE in quarters (27 -> 6.75)."""
    import mpmath as mp

    total_bits = q_bits + p_bits
    unit = 1 << total_bits
    h = F(1, 1 << h_exp)
    rng = F(range4, 4)
    nbins = int(2 * rng / h)
    assert 2 * rng / h == nbins and nbins <= (1 << q_bits)
    edges = [-rng + i * h for i in range(nbins + 1)]
    cdf = phi_table(edges)
    C = [0] * (nbins + 1)
    worst_tie = mp.mpf(1)
    for i in range(1, nbins):
        scaled = cdf[i] * unit
        C[i] = int(mp.nint(scaled))
        worst_tie = min(worst_tie, abs(abs(scaled - mp.floor(scaled)) - mp.mpf(0.5)))
    C[nbins] = unit
    assert worst_tie > mp.mpf(10) ** -30, "a rounding decision is too close to a tie"
    masses = [C[i + 1] - C[i] for i in range(nbins)]
    assert min(masses) >= 0 and sum(masses) == unit
    # Walker/Vose on integers: entry capacity 2^p_bits, 2^q_bits entries, padding entries carry zero
    # own mass.
    cap = 1 << p_bits
    n = 1 << q_bits
    work = masses + [0] * (n - nbins)
    keep, own, alias = [0] * n, list(range(n)), [0] * n
    small = [i for i in range(n) if work[i] < cap]
    large = [i for i in range(n) if work[i] >= cap]
    while small and large:
        s, g = small.pop(), large[-1]
        keep[s], alias[s] = work[s], g
        work[g] -= cap - work[s]
        if work[g] < cap:
            large.pop()
            small.append(g)
    for i in large + small:
        assert work[i] == cap, "alias construction left an unbalanced entry"
        keep[i], alias[i] = cap, i
    for i in range(n):
        if keep[i] == cap:  # always own: store as keep 0 with alias = own, so keep fits in p_bits
            keep[i], alias[i] = 0, own[i]
    for i in range(nbins, n):
        if keep[i] == 0:
            own[i] = alias[i]  # never selected (keep = 0); keeps every table value a valid bin
    # Rebuild every bin's mass from the table.
    rebuilt = [0] * n
    for i in range(n):
        rebuilt[own[i]] += keep[i]
        rebuilt[alias[i]] += cap - keep[i]
    assert rebuilt[:nbins] == masses and not any(rebuilt[nbins:]), (
        "table does not reproduce the law"
    )
    assert all(0 <= keep[i] < cap for i in range(n))
    assert all(0 <= own[i] < nbins and 0 <= alias[i] < nbins for i in range(n))
    return dict(
        q_bits=q_bits,
        p_bits=p_bits,
        h_exp=h_exp,
        range=rng,
        h=h,
        nbins=nbins,
        edges=edges,
        cdf=cdf,
        C=C,
        masses=masses,
        unit=unit,
        keep=keep,
        own=own,
        alias=alias,
        worst_tie=float(worst_tie),
    )


def ks_bound(law):
    """Kolmogorov distance upper bound between the loaded normal and N(0,1)."""
    import mpmath as mp

    unit, C, cdf, h = law["unit"], law["C"], law["cdf"], law["h"]
    fine_bits = 40 - law["h_exp"]
    edge = mp.mpf(0)
    for i, (c, p) in enumerate(zip(C, cdf)):
        edge = max(edge, abs(mp.mpf(c) / unit - p))
    edge_hi = F(str(mp.nstr(edge, 50, min_fixed=-mp.inf, max_fixed=mp.inf))) + MARGIN
    # tails: F_A = 0 below -RANGE (Phi <= Phi(-RANGE) = cdf[0]) and 1 above RANGE: both covered by
    # edge
    # errors at the end edges, where C[0] = 0 and C[n] = unit.
    # interpolation: |phi'| <= 1/sqrt(2 pi e); 1/sqrt(2 pi e) < 0.24198
    interp = h * h / 8 * F(24198, 100000)
    grid = F(max(law["masses"]), unit) / (1 << fine_bits)
    d = edge_hi + interp + grid
    return dict(edge_cdf_error_upper=edge_hi, interpolation_upper=interp, fine_grid_upper=grid, d=d)


def moments(law):
    """Exact E Z and E Z^2 of the loaded law (rationals)."""
    fine_bits = 40 - law["h_exp"]
    m = 1 << fine_bits
    step = F(1, Q40)
    mean_t = F(m - 1, 2) * step
    sq_t = F((m - 1) * (2 * m - 1), 6) * step * step
    e1 = e2 = F(0)
    for x, mass in zip(law["edges"], law["masses"]):
        if mass:
            w = F(mass, law["unit"])
            e1 += w * (x + mean_t)
            e2 += w * (x * x + 2 * x * mean_t + sq_t)
    return e1, e2


def certificate(law, d):
    sys.set_int_max_str_digits(0)
    data = {k: json.loads(p.read_text()) for k, p in A2A.INPUTS.items()}
    pi_lo, _ = A2A.pi_bounds()
    log100_lo = F(46051, 10000)
    assert A2A.exp_upper(log100_lo) <= 100
    rng = law["range"]
    B = A2A.ex(data["radius"]["internal_radius_upper"])
    assert rng <= B, "loaded range must sit inside the pinned Box-Muller radius bound"
    e1, e2 = moments(law)
    var_hi = e2  # Var <= E Z^2
    out = {}
    eps = A2A.EPS
    for case, (na, nt, pairs) in A2A.CASES.items():
        bands = data["bands"]["cases"][case]
        smooth = data["smooth"]["cases"][case]
        stock = data["stocks"]["cases"][case]
        pref = data["prefixes"]["cases"][case]
        beta = A2A.ex(bands["beta_upper"])
        L = F(stock["lower_clamp_raw"], Q40)
        normals = nt * (na + 1)
        assert normals == 2 * pairs or normals == 2 * pairs - 1
        # lambda' <= lambda: recompute the per-increment error with delta = 0 and |Z| <= RANGE.
        per_old = A2A.ex(pref["per_increment_error_upper"])
        e_a, e_b = (
            A2A.ex(pref["common_literal_error_upper"]),
            A2A.ex(pref["idio_literal_error_upper"]),
        )
        e_mu = A2A.ex(pref["drift_literal_error_upper"])
        per_new = (e_a + e_b) * rng + e_mu + 2 * eps
        assert per_new <= per_old
        # zeta0 (ell -> beta), as in A2a
        d_hat = F(smooth["actual_discount_literal"], Q40)
        avg_lit_err = A2A.ex(smooth["exact_average_literal_error"])
        disc_err = A2A.ex(smooth["discount_literal_error_upper"])
        errs = [
            140 * max(1 - A2A.ex(r["a_lower"]), A2A.ex(r["b_upper"]) - 1) + beta
            for r in bands["dates"]
        ]
        zeta0 = (
            d_hat * (sum(errs, F(0)) / nt + na * nt * 140 * avg_lit_err + eps) + 40 * disc_err + eps
        )
        assert d_hat <= 1
        # bands: Gaussian anti-concentration (A2a primary path) plus the per-coordinate KS transport
        sw, rows = F(0), []
        for r in bands["dates"]:
            a, b = A2A.ex(r["a_lower"]), A2A.ex(r["b_upper"])
            lo_b, up_b = F(140 - beta) / b, F(140 + beta + eps) / a
            var = F(9 * r["elapsed_dates"], 250 * nt)
            g0 = min(F(1), (up_b / lo_b - 1) / A2A.sqrt_lo(2 * pi_lo * var))
            allow = 2 * d * (na + 1) * r["elapsed_dates"]
            sw += min(F(1), g0 + allow)
            rows.append(
                dict(date=r["date"], gaussian_noclip=float(g0), loaded_law_allowance=float(allow))
            )
        sw = min(F(1), sw)
        H = normals * 2 * CAP * d
        # clip: Bernstein under the loaded law
        a2b2 = F(9, 100 * nt)
        amax = A2A.sqrt_hi(F(27, 500 * nt))
        asum_hi = A2A.sqrt_hi(F(9, 250 * nt)) + amax
        M_hi = amax * (rng + abs(e1))
        mu = F(-3, 200 * nt)
        PC, sites = F(0), 0
        for p in pref["prefixes"]:
            j, lam = p["elapsed_dates"], A2A.ex(p["lambda_upper"])
            clipable = [
                k
                for k, bd in enumerate(p["actual_raw_log_bounds"])
                if bd[0] < stock["lower_clamp_raw"]
            ]
            if not clipable:
                continue
            s_lo = log100_lo + j * mu - L - lam - j * asum_hi * abs(e1)
            assert s_lo > 0
            V_hi = j * a2b2 * var_hi
            E_lo = A2A.round_down(s_lo * s_lo / (2 * (V_hi + M_hi * s_lo / 3)))
            PC += len(clipable) * A2A.round_up(1 / A2A.exp_lower(E_lo), 400)
            sites += len(clipable)
        PC = min(F(1), A2A.round_up(PC, 400))
        total = H + zeta0 + CAP * min(F(1), PC + sw)
        a2a_total = A2A.ex(
            json.loads(
                (ROOT / "results/claim_debts_20261022/a2a/run001/certificate.json").read_text()
            )["cases"][case]["total_clip_split"]["exact"]
        )
        out[case] = dict(
            normals=normals,
            H_price_loaded=float(H),
            zeta0=float(zeta0),
            switch=float(sw),
            gaussian_band_sum=float(sum(F(x["gaussian_noclip"]) for x in rows)),
            loaded_law_allowance_sum=float(sum(F(x["loaded_law_allowance"]) for x in rows)),
            P_fin_C_upper_log10_approx=(len(str(PC.numerator)) - len(str(PC.denominator)))
            if PC
            else None,
            clipable_sites=sites,
            per_increment_old=float(per_old),
            per_increment_loaded=float(per_new),
            total=float(total),
            total_exact=[total.numerator, total.denominator],
            box_muller_clip_split_total=float(a2a_total),
            target=float(TARGET),
            meets_target=total <= TARGET,
            headroom_left=float(TARGET - total),
        )
    return out, dict(mean=float(e1), second_moment=float(e2))


def main(out_dir, q_bits=18, p_bits=22, h_exp=14, range4=27):
    q_bits, p_bits, h_exp, range4 = int(q_bits), int(p_bits), int(h_exp), int(range4)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=False)
    law = build_law(q_bits, p_bits, h_exp, range4)
    ks = ks_bound(law)
    cert, mom = certificate(law, ks["d"])
    table = [[k, o, a] for k, o, a in zip(law["keep"], law["own"], law["alias"])]
    blob = json.dumps(table, separators=(",", ":")).encode()
    (out / "alias_table.json").write_bytes(blob)
    doc = dict(
        schema="oracle-cost-alias-law-v1",
        rigour="R1 desk (mpmath 60-digit CDF with margin; all else exact or outward)",
        loader=dict(
            q_bits=q_bits,
            p_bits=p_bits,
            fine_bits=40 - h_exp,
            h=f"2^-{h_exp}",
            range=float(law["range"]),
            bins=law["nbins"],
            table_entries=1 << q_bits,
            probability_unit=f"2^-{q_bits + p_bits}",
            uniform_bits_per_normal=q_bits + p_bits + 40 - h_exp,
            worst_rounding_tie_distance=law["worst_tie"],
        ),
        table_sha256=hashlib.sha256(blob).hexdigest(),
        ks={k: float(v) for k, v in ks.items()},
        ks_d_exact=[ks["d"].numerator, ks["d"].denominator],
        loaded_moments=mom,
        cases=cert,
    )
    (out / "alias_law.json").write_text(json.dumps(doc, indent=1))
    print(
        json.dumps(
            dict(
                ks=doc["ks"],
                moments=mom,
                cases={
                    c: {k: v for k, v in r.items() if k != "total_exact"} for c, r in cert.items()
                },
            ),
            indent=1,
        )
    )


if __name__ == "__main__":
    main(*sys.argv[1:])
