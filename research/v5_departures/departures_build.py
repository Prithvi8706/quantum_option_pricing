"""Favourable departures applied to the built charged oracle (v5 draft, binding cell B8x52, eps $0.001).

v4 section 5.2-5.3 applied one or more quantum-favourable departures to the W0 floor (headline run006). This script
applies the same departures to the build that main now carries, priced the way release_check.projection prices it:

    M(t) = 10 (N max(d t, 4 CCX / supply) + H t) / T_C          (M <= 10 parity, M <= 1 tenfold)

Inputs (read only, no other script is run):
  results/oracle_cost/m_lock/candidate.json               d per feedback/copy model, CCX per call, N, T_C, H
  results/oracle_cost/m_lock/react/window_feedback.json   window overhead (historical and scalar)
  results/c10_challengers_20261022/overrides_run006.json  measured classical factors at B8x52 $0.001 (v4 [HT6]):
        distfree_factor 17.35 (symmetric 99% classical, C09), h16_ratio 9.62 (1 worker / 16 workers, H16)
  results/frontier_probe_20261021/p2/run002/p2_window.json  certified window constant at estimator failure 0.01
  results/call_count/tail_cert/r1/tail_cert.json           cap c' = 300

Departures (each quantum-favourable; names follow v4 headline_m_probe.py where one exists):
  symmetric           T_C x 17.35: the classical side also certified distribution-free at 99% (C09, measured)
  one_lane_one_core   T_C x 9.62: one quantum processor against one classical core (H16, measured)
  zero_bias_e_eq_eps  estimator error e = eps instead of 0.45 eps (bias taken as zero); N recomputed
  estimator_fail_001  estimator failure 0.01 instead of 0.003 (c = 3.51); N recomputed; total budget then > 0.01
  feedback_off        measurement-based fix-ups free (d = 406 instead of 671)
  copy_free           fan-out copies free (d = 573 instead of 671)
  supply_1e13         T supply 1e13 T/s instead of 1e12
  t_layer_10ns        layer (reaction) time 10 ns
When N changes, H uses n_levers.overhead(N) (the historical window rule); the scalar window is reported only at the
unchanged N. Run from the repo root: python3 -m research.v5_departures.departures_build <out_dir>
"""
import itertools
import json
import sys
from fractions import Fraction as F
from pathlib import Path

from research.call_count import n_levers

ROOT = Path(__file__).resolve().parents[2]
IN = dict(
    candidate=ROOT / "results/oracle_cost/m_lock/candidate.json",
    window=ROOT / "results/oracle_cost/m_lock/react/window_feedback.json",
    overrides=ROOT / "results/c10_challengers_20261022/overrides_run006.json",
    p2=ROOT / "results/frontier_probe_20261021/p2/run002/p2_window.json",
    tail=ROOT / "results/call_count/tail_cert/r1/tail_cert.json",
)
CELL = "B8x52_H140|0.001"
TIMES = {"10ns": 1e-8, "100ns": 1e-7, "1us": 1e-6, "10us": 1e-5}
DEPS = ("symmetric", "one_lane_one_core", "zero_bias_e_eq_eps", "estimator_fail_001",
        "feedback_off", "copy_free", "supply_1e13")


def load(p):
    return json.loads(Path(p).read_text())


def main(out_dir):
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=False)
    cand, win, ov = load(IN["candidate"]), load(IN["window"]), load(IN["overrides"])["overrides"]
    p2, tail = load(IN["p2"])["certified"], load(IN["tail"])
    T_C = cand["classical_seconds"]
    combo = cand["combo"]
    ccx = combo["phase_ccx"]
    d = {m: {k: v["historical_window"]["d"] for k, v in combo["results"][m].items()} for m in combo["results"]}
    S = F(8192, tail["protocol"]["c_new"])
    c003 = p2["delta=3/1000|gamma=0|with_impl_budget"]["c_certified"]
    c001 = p2["delta=1/100|gamma=0|with_impl_budget"]["c_certified"]
    sym, lane = ov["distfree_factor"][CELL], ov["h16_ratio"][CELL]

    def n_of(c, e):
        return n_levers.n_calls(c, n_levers.M_U_V4, S, e)

    N0 = n_of(c003, n_levers.E_STAT)
    assert N0 == cand["n"] == win["n"], (N0, cand["n"])
    assert n_levers.overhead(N0) == win["historical"]

    def M(deps, t, window="historical"):
        deps = set(deps)
        c = c001 if "estimator_fail_001" in deps else c003
        e = n_levers.EPS if "zero_bias_e_eq_eps" in deps else n_levers.E_STAT
        n = n_of(c, e)
        mode = "off" if "feedback_off" in deps else "all"
        depth = d[mode]["free" if "copy_free" in deps else "multi"]
        supply = 1e13 if "supply_1e13" in deps else 1e12
        if window == "historical":
            H = n_levers.overhead(n)
        else:
            if n != N0:
                return None
            H = win["scalar"]
        tc = T_C * (sym if "symmetric" in deps else 1.0) * (lane if "one_lane_one_core" in deps else 1.0)
        m = 10 * (n * max(depth * t, 4 * ccx / supply) + H * t) / tc
        return dict(m=m, n=n, d=depth, H=H, c=float(F(str(c))), T_C_used=tc)

    # check: no departure reproduces candidate.json
    base = combo["results"]["all"]["multi"]
    for w, key in (("historical", "historical_window"), ("scalar", "scalar_window")):
        for t, field in ((1e-7, "m_100ns"), (1e-6, "m_1us")):
            got, want = M((), t, w)["m"], base[key][field]
            assert abs(got - want) <= 1e-12 * want, (w, t, got, want)

    rows = []
    for size in range(len(DEPS) + 1):
        for combo_ in itertools.combinations(DEPS, size):
            for tn, t in TIMES.items():
                r = M(combo_, t)
                rows.append(dict(departures=list(combo_), size=size, t_layer=tn, **r))
    single = {dep: {tn: M((dep,), t)["m"] for tn, t in TIMES.items()} for dep in DEPS}
    baseline = {tn: dict(historical=M((), t)["m"], scalar=M((), t, "scalar")["m"]) for tn, t in TIMES.items()}

    def minimal(tn, bound):
        hits = [r for r in rows if r["t_layer"] == tn and r["m"] <= bound]
        if not hits:
            return dict(size=None, sets=[])
        s = min(r["size"] for r in hits)
        return dict(size=s, sets=sorted(([r["departures"], r["m"]] for r in hits if r["size"] == s),
                                        key=lambda x: x[1]))

    summary = dict(
        baseline=baseline, single=single,
        to_tenfold={tn: minimal(tn, 1.0) for tn in TIMES},
        to_parity={tn: minimal(tn, 10.0) for tn in TIMES},
        both_classical={tn: M(("symmetric", "one_lane_one_core"), t)["m"] for tn, t in TIMES.items()},
        all_departures={tn: M(DEPS, t)["m"] for tn, t in TIMES.items()},
        n=dict(base=N0, zero_bias=n_of(c003, n_levers.EPS), fail_001=n_of(c001, n_levers.E_STAT),
               both=n_of(c001, n_levers.EPS)),
        factors=dict(symmetric=sym, one_lane_one_core=lane, c003=float(F(str(c003))), c001=float(F(str(c001)))),
    )
    import hashlib
    meta = dict(script="research/v5_departures/departures_build.py", python=sys.version,
                inputs_sha256={k: hashlib.sha256(Path(v).read_bytes()).hexdigest() for k, v in IN.items()},
                check="no-departure rows equal candidate.json m_100ns and m_1us (both windows) to 1e-12",
                label="mod: measured classical factors (meas) composed with the built charged d (mod); "
                      "ratio invariance across machine states and between departures assumed (assm)")
    (out / "departures.json").write_text(json.dumps(dict(meta=meta, summary=summary, rows=rows), indent=1))
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "results/v5_departures/run001")
