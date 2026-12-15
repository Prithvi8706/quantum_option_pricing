"""Number check for FRONTIER_NEGATIVE_RESULT_DRAFT_v5.md.

Recomputes every derived number in the v5 draft from the source files and checks it against the value printed in
the draft (to the digits printed). Inputs: candidate.json, window_feedback.json, bias files, tail_cert.json,
overrides_run006.json and results/v5_departures/run001/departures.json. It also checks that each printed value
occurs in the draft text. Run from the repo root: python3 -m research.v5_departures.v5_check
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DRAFT = (ROOT / "manuscript/advantage-frontier-2026-09-23/FRONTIER_NEGATIVE_RESULT_DRAFT_v5.md").read_text()


def load(rel):
    return json.loads((ROOT / rel).read_text())


cand = load("results/oracle_cost/m_lock/candidate.json")
win = load("results/oracle_cost/m_lock/react/window_feedback.json")
tail = load("results/call_count/tail_cert/r1/tail_cert.json")
ov = load("results/c10_challengers_20261022/overrides_run006.json")["overrides"]
dep = load("results/v5_departures/run001/departures.json")["summary"]
cbias = load("results/oracle_cost/m_lock/combo/bias_lock.json")

T_C = cand["classical_seconds"]
N = cand["n"]
CCX = cand["combo"]["phase_ccx"]
R = 1e12
s = 4 * CCX / R
fails = []


def check(name, value, printed, fmt):
    got = fmt.format(value).replace("e-0", "e-")
    ok = got == printed and printed in DRAFT
    if not ok:
        fails.append((name, got, printed, printed in DRAFT))
    print(("ok  " if ok else "BAD ") + f"{name}: computed {got}, printed {printed}")


def row(build, mode, model):
    return cand[build]["results"][mode][model]


# section 4.1 table and abstract
for build, mode, model, d, m100, m1, par in (
        ("combo", "all", "multi", "671", "6.331", "63.31", "158.0"),
        ("combo", "all", "free", "573", "5.416", "54.16", "184.6"),
        ("combo", "all", "tree", "879", "8.272", "82.72", "120.9"),
        ("combo", "off", "multi", "406", "3.857", "38.57", "259.3"),
        ("lock", "all", "multi", "873", "8.216", "82.16", "121.7"),
        ("lock", "off", "multi", "524", "4.958", "49.58", "201.7")):
    h = row(build, mode, model)["historical_window"]
    tag = f"{build}/{mode}/{model}"
    check(tag + " d", h["d"], d, "{}")
    check(tag + " M100", h["m_100ns"], m100, "{:.3f}")
    check(tag + " M1us", h["m_1us"], m1, "{:.2f}")
    check(tag + " parity", h["parity_ns"], par, "{:.1f}")
sc = row("combo", "all", "multi")["scalar_window"]
check("scalar M100", sc["m_100ns"], "6.390", "{:.3f}")
check("scalar M1us", sc["m_1us"], "63.90", "{:.2f}")
check("scalar parity", sc["parity_ns"], "156.5", "{:.1f}")
check("H historical", win["historical"], "597,280", "{:,}")
check("H scalar", win["scalar"], "1,122,062", "{:,}")
check("N", N, "82,950", "{:,}")
check("CCX", CCX, "8,421,154", "{:,}")
check("T per call", 4 * CCX, "33,684,616", "{:,}")
check("peak", row("combo", "all", "multi")["financial_peak"], "9,484,129", "{:,}")
check("supply layers", s / 1e-7, "336.85", "{:.2f}")
check("T_C", T_C, "8.886", "{:.3f}")

# section 3 thresholds
check("supply floor", 10 * N * s / T_C, "3.144", "{:.3f}")
check("parity dmax 1us hist", (T_C / 1e-6 - win["historical"]) / N, "99.9", "{:.1f}")
check("parity dmax 1us scalar", (T_C / 1e-6 - win["scalar"]) / N, "93.6", "{:.1f}")
check("parity CCX max 1us", (T_C - win["historical"] * 1e-6) / N * R / 4 / 1e7, "2.5", "{:.1f}")
check("tenfold CCX max 100ns", (T_C / 10 - win["historical"] * 1e-7) / N * R / 4 / 1e6, "2.5", "{:.1f}")
check("tenfold T max 100ns", (T_C / 10 - win["historical"] * 1e-7) / N * R / 1e7, "1.0", "{:.1f}")
check("tenfold t unlimited supply", T_C / 10 / (N * 671 + win["historical"]) * 1e9, "15.8", "{:.1f}")
check("supply-bound below", s / 671 * 1e9, "50", "{:.0f}")
check("speedup at 100 ns", 10 / row("combo", "all", "multi")["historical_window"]["m_100ns"], "1.6", "{:.1f}")
check("depth ratio vs parity", 671 / ((T_C / 1e-6 - win["historical"]) / N), "6.7", "{:.1f}")

# bias and failure
check("bias total", cand["combo"]["bias"], "3.507e-4", "{:.3e}")
check("bias lever", cbias["terms"]["lever"], "2.97704e-4", "{:.5e}")
check("bias fold", cbias["terms"]["fold"], "9.518e-7", "{:.3e}")
check("bias tail", cbias["terms"]["tail"], "5.208e-5", "{:.3e}")
check("cap S", 8192 / tail["protocol"]["c_new"], "27.307", "{:.3f}")
f = cand["failure"]
check("failure total", f["total"], "0.0100", "{:.4f}")
check("hardware", f["hardware_assumed"], "0.0068", "{:.4f}")
check("T per estimate", N * 4 * CCX / 1e12, "2.79", "{:.2f}")
check("per-T bound", f["hardware_assumed"] / (N * 4 * CCX) * 1e15, "2.4", "{:.1f}")
check("k units", N / (5.18340 / (0.45 * 0.001)), "7.20", "{:.2f}")
check("Stage C M100", row("combo", "all", "multi")["historical_window"]["m_100ns"] * T_C / 22.529, "2.497", "{:.3f}")
check("Stage C M1us", row("combo", "all", "multi")["historical_window"]["m_1us"] * T_C / 22.529, "24.97", "{:.2f}")

# classical factors and departures
cell = "B8x52_H140|0.001"
check("symmetric factor", ov["distfree_factor"][cell], "17.35", "{:.2f}")
check("one-core ratio", ov["h16_ratio"][cell], "9.62", "{:.2f}")
sg = dep["single"]
for k, vals in (("symmetric", ("0.365", "3.650", "36.50")), ("one_lane_one_core", ("0.658", "6.580", "65.80")),
                ("zero_bias_e_eq_eps", ("2.856", "28.56", "285.6")), ("feedback_off", ("3.857", "38.57", "385.7")),
                ("estimator_fail_001", ("5.328", "53.28", "532.8")), ("copy_free", ("5.416", "54.16", "541.6")),
                ("supply_1e13", ("6.331", "63.31", "633.1"))):
    for tn, p in zip(("100ns", "1us", "10us"), vals):
        dec = len(p.split(".")[1])
        check(f"dep {k} {tn}", sg[k][tn], p, "{:.%df}" % dec)
check("baseline 10ns", dep["baseline"]["10ns"]["historical"], "3.151", "{:.3f}")
check("baseline 10ns scalar", dep["baseline"]["10ns"]["scalar"], "3.157", "{:.3f}")
check("baseline 10us", dep["baseline"]["10us"]["historical"], "633.1", "{:.1f}")
check("baseline 10us scalar", dep["baseline"]["10us"]["scalar"], "639.0", "{:.1f}")
check("off 10ns", sg["feedback_off"]["10ns"], "3.151", "{:.3f}")
check("sym 10ns", sg["symmetric"]["10ns"], "0.182", "{:.3f}")
check("lane 10ns", sg["one_lane_one_core"]["10ns"], "0.327", "{:.3f}")
check("supply13 10ns", sg["supply_1e13"]["10ns"], "0.633", "{:.3f}")
check("both 1us", dep["both_classical"]["1us"], "0.379", "{:.3f}")
check("both 10us", dep["both_classical"]["10us"], "3.79", "{:.2f}")
check("10us five", dep["to_tenfold"]["10us"]["sets"][0][1], "0.783", "{:.3f}")
assert dep["to_tenfold"]["10us"]["size"] == 5 and dep["to_tenfold"]["1us"]["size"] == 2
assert dep["to_tenfold"]["100ns"]["size"] == 1 and dep["to_parity"]["1us"]["size"] == 1
check("N zero bias", dep["n"]["zero_bias"], "37,330", "{:,}")
check("N fail 0.01", dep["n"]["fail_001"], "69,671", "{:,}")

print(f"\n{len(fails)} failures")
for x in fails:
    print("  ", x)
raise SystemExit(1 if fails else 0)
