"""Verify the capped comparison. Stored evidence and a fresh rebuild are separate gates."""
import argparse
import hashlib
import json
import math
import subprocess
from fractions import Fraction as F
from pathlib import Path

from research.call_count import n_levers
from research.oracle_cost import react_price as price

ROOT = Path(__file__).resolve().parents[2]
LOCK = ROOT / "results/oracle_cost/m_lock"
REACT = LOCK / "react"
TAIL = ROOT / "results/call_count/tail_cert/r1/tail_cert.json"
U1 = ROOT / "results/claim_debts_20261022/u1/run001/summary.json"
P2 = ROOT / "results/frontier_probe_20261021/p2/run002/p2_window.json"
BASE = "df7c6f2cf99a8c9279f8694f1f3f5fa82237c044"
REVISED = {"research/oracle_cost/" + n + ".py" for n in ("lever_bias", "lock_m", "price_fixed")}


def read(path):
    return json.loads(path.read_bytes())


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verify_pins():
    pins = read(LOCK / "LOCKED.json")["sha256"]
    require(len(pins) == 91 and REVISED <= pins.keys(), "unexpected historical manifest")
    for manifest in (pins, read(LOCK / "bias_lock.json")["sha256"],
                     read(LOCK / "combo/bias_lock.json")["sha256"]):
        for name, expected in manifest.items():
            if name in REVISED:
                original = subprocess.check_output(["git", "show", BASE + ":" + name], cwd=ROOT)
                actual = hashlib.sha256(original).hexdigest()
            else:
                actual = digest(ROOT / name)
            require(actual == expected, f"historical hash mismatch for {name}")
    current = read(LOCK / "candidate.sha256.json")
    require(REVISED <= current.keys(), "missing replacement pins")
    for name, expected in current.items():
        require(digest(ROOT / name) == expected, f"candidate hash mismatch for {name}")
    print(f"91 historical pins (3 at {BASE[:8]}), both bias manifests, {len(current)} candidate pins")


def confidence(hardware=F("0.0068")):
    p2, u1, tail = read(P2), read(U1), read(TAIL)
    cert = p2["certified"]["delta=3/1000|gamma=0|with_impl_budget"]
    estimator = F(cert["delta"])
    require(F(cert["delta_target"]) + F(p2["parts34"]["delta_34_used"]) == estimator,
            "implementation reserve must be inside estimator share")
    require(u1["all_checks_pass"] and u1["p2_assumption_covered"], "U1 premise missing")
    require(tail["n"] == tail["protocol"]["n"] and tail["delta"] == tail["protocol"]["delta"],
            "tail protocol mismatch")
    shares = dict(estimator=estimator, u1=F(u1["delta_U"]), cap=F(str(tail["delta"])),
                  hardware_assumed=hardware)
    total = sum(shares.values())
    require(min(shares.values()) >= 0 and total <= F("0.01"), f"failure budget {total}")
    return {k: float(v) for k, v in dict(**shares, total=total).items()}


def check_bias(path):
    bias, tail = read(path), read(TAIL)
    require(bias["tail_delta"] == tail["delta"] and bias["tail_paths"] == tail["n"]
            and bias["terms"]["tail"] == tail["ucb_tail"], "tail mismatch")
    terms = bias["terms"]
    require(set(terms) == {"lever", "fold", "tail"} and min(terms.values()) >= 0
            and terms["lever"] + terms["fold"] + terms["tail"] == bias["total"]
            and bias["total"] <= bias["target"] == 0.00055, "bias budget")
    return bias["total"]


def projection(n, depth, ccx, overhead):
    supply_seconds = 4 * ccx / 1e12

    def metric(t):
        return 10 * (n * max(depth * t, supply_seconds) + overhead * t) / price.T_C

    crossover = min(price.T_C / (n * depth + overhead),
                    (price.T_C - n * supply_seconds) / overhead)
    require(crossover > 0 and math.isclose(metric(crossover), 10), "no positive parity time")
    return dict(d=depth, overhead=overhead, m_100ns=metric(1e-7), m_1us=metric(1e-6),
                parity_ns=crossover * 1e9)


def check_build(label, folder, n, window):
    root = LOCK / folder
    r = read(REACT / f"react_{label}.json")
    lock, pf = read(root / "lock_m.json"), read(root / "price_fixed.json")
    require(n == lock["n_calls"] == r["n_calls"] and r["fused"] and lock["fused"], "call count")
    require(r["selector"]["sha256"] == lock["selector"]["sha256"], "selector hash")
    require(len(r["leaves"]) == 37 and r["leaves"].keys() == pf["leaves"].keys(), "leaf set")
    for key, leaf in r["leaves"].items():
        for part in ("depth", "unlookup_depth"):
            depths = leaf[part]
            expected = pf["leaves"][key].get(part, pf["leaves"][key]["depth"])
            require(depths["mbu"] == depths["all"], f"{key} changed MX sensitivity")
            for model in price.MODELS:
                require(expected[model] == depths["off"][model] <= depths["mbu"][model],
                        f"{key} {part} {model}")
    selector = read(root / "step6_assemble.json")["selector"]["stats"]["ccx_mbu"]
    require(selector == r["selector"]["ccx_mbu"], "selector count")
    # price_fixed uses two selectors. The phase-form iterate retains one and adds the fuse pair.
    counts = {round(s["by_model"]["multi"]["supply_depth"] * 1e5 / 4)
              for s in pf["schedules"].values()}
    require(len(counts) == 1 and len(pf["schedules"]) == 10, "inconsistent two-selector count")
    pre = counts.pop()
    ccx = pre - selector + 2
    checked = 0
    for name, modes in r["schedules"].items():
        require(modes["mbu"] == modes["all"], f"{name} changed MX sensitivity")
        for mode in ("off", "mbu", "all"):
            for variant, models in modes[mode].items():
                for model in price.MODELS:
                    row = models[model]
                    d = row["financial"] + r["selector"]["depth"][mode][model] + 2
                    d += r["reflection"][mode][model]
                    require(d == row["iterate"] and math.isclose(row["supply_depth"], 4*ccx/1e5,
                            rel_tol=1e-14), f"{label} {mode} {model} composition")
                    require(row["m"] == price.m_of(n, max(d, row["supply_depth"])), "historical M")
                    if mode == "off":
                        require(row == lock["schedules"][name][variant][model], "off differs")
                        checked += 1
    require(checked == r["rows_off_equal_to_lock_m"] == 40, "missing prices")
    results = {}
    for mode in ("all", "mbu", "off"):
        results[mode] = {}
        for model in price.MODELS:
            _, name, variant = min((v[model]["m"], s, k) for s, modes in r["schedules"].items()
                                   for k, v in modes[mode].items())
            row = r["schedules"][name][mode][variant][model]
            best = r["best"][mode][model]
            require(best["schedule"] == name and best["variant"] == variant
                    and all(best[k] == v for k, v in row.items()), "best row")
            old = projection(n, row["iterate"], ccx, window["historical"])
            require(math.isclose(old["m_100ns"], best["m"], rel_tol=1e-14)
                    and math.isclose(old["parity_ns"], best["break_even_ns"], rel_tol=1e-14),
                    "price with supply")
            results[mode][model] = dict(schedule=name, variant=variant,
                financial_peak=row["peak_qubits"], historical_window=old,
                scalar_window=projection(n, row["iterate"], ccx, window["scalar"]))
    return dict(phase_ccx=ccx, two_selector_ccx=pre, off_rows=checked,
                bias=check_bias((root if label == "combo" else LOCK) / "bias_lock.json"),
                results=results)


def summary():
    window = read(REACT / "window_feedback.json")
    cert = read(P2)["certified"]["delta=3/1000|gamma=0|with_impl_budget"]
    n = n_levers.n_calls(cert["c_certified"], n_levers.M_U_V4,
                        F(8192, read(TAIL)["protocol"]["c_new"]), n_levers.E_STAT)
    require(read(U1)["m_cert_float"] <= float(n_levers.M_U_V4), "uncertified mean")
    from research.oracle_cost.step7_window import budget

    require(budget(n, str(cert["c_certified"]), window["bits"])["within_reserve"],
            "step-7 implementation reserve exceeded")
    require(n == window["n"] == 82950 and window["beta"] == cert["beta"], "window parameters")
    require(window["historical"] == price.STEP7_OVERHEAD == window["other"] + window["prep_off"]
            and window["scalar"] == window["other"] + window["prep_scalar"], "overhead")
    return dict(schema="capped-conditional-v1", n=n, classical_seconds=price.T_C,
                failure=confidence(), primary_feedback="all",
                combo=check_build("combo", "combo", n, window),
                lock=check_build("lock", "f300", n, window))


def verify_phase(fresh):
    old = read(LOCK / "combo/phase_check.json")
    require(fresh["fused"] == old["fused"] and fresh["fused"]["failures"] == 0,
            "phase cases changed")
    verify_toy(fresh["toy"], old["toy"])


def verify_toy(toy, archived):
    for field in ("ok", "trials", "k_max"):
        require(toy[field] == archived[field], f"toy {field}")
    # phase_oracle.toy uses a strict 1e-9 absolute bound on the statevector residual.
    require(toy["ok"] and 0 <= toy["max_abs_difference"] < 1e-9, "toy residual")
    print("Toy max error, rebuilt and archived", toy["max_abs_difference"],
          archived["max_abs_difference"])


def verify_lock_phase(path):
    fresh, old = ([json.loads(line) for line in p.read_text().splitlines()]
                  for p in (path, LOCK / "phase_check.jsonl"))
    require(len(fresh) == 5 and fresh[1:] == old[1:]
            and all(row["failures"] == 0 for row in fresh[1:]), "lock phase cases changed")
    verify_toy(fresh[0]["toy"], old[0]["toy"])


def verify_schedule_pair(directory, archived_build, source_pin, schedule_pin):
    """Check exact bytes after relocating just the two path fields and their digest."""
    from research.controlled_source_completion.compact_parallel_v7 import fingerprint

    source_path = directory / "source.json"
    schedule_path = directory / "schedule_capped.json"
    source, schedule = read(source_path), read(schedule_path)
    for field in ("library", "library_workspace_relative"):
        require(Path(source[field]).resolve(strict=True) == (directory / "leaves").resolve(strict=True),
                f"incorrect library binding in {source_path}")
    require(schedule["source_fingerprint"] == fingerprint(source),
            f"wrong local source fingerprint in {schedule_path}")

    # The pinned price file supplies the old prefix. Never read that filesystem.
    library = str(Path(archived_build) / "leaves")
    old_source = dict(source, library=library, library_workspace_relative=library)
    old_schedule = dict(schedule, source_fingerprint=fingerprint(old_source))
    for path, actual, reconstructed, expected in (
        (source_path, source, old_source, source_pin),
        (schedule_path, schedule, old_schedule, schedule_pin),
    ):
        # Require the original writer's encoding, including key order. Reject
        # duplicate keys and extraneous bytes before comparing relocated bytes.
        require(path.read_bytes() == json.dumps(actual).encode(), f"unexpected encoding in {path}")
        restored = hashlib.sha256(json.dumps(reconstructed).encode()).hexdigest()
        print("Path-dependent", path, digest(path), "archive", expected, "reconstructed", restored)
        require(restored == expected, f"scratch hash mismatch {path}: {restored} vs {expected}")


def verify_inputs(s, name, folder):
    manifest = LOCK / ("combo" if folder == "combo" else "") / "uncommitted_inputs_sha256.json"
    pins = read(manifest)
    prices = read(LOCK / folder / "price_fixed.json")
    for relative, expected in pins.items():
        if not relative.startswith("$S/" + name):
            continue
        path = s / relative.removeprefix("$S/")
        if path.name == "source.json":
            require(relative.removesuffix("source.json") + "schedule_capped.json" in pins,
                    f"missing paired schedule for {relative}")
        elif path.name == "schedule_capped.json":
            source_pin = pins[relative.removesuffix("schedule_capped.json") + "source.json"]
            build = prices["s5" if path.parent == s / name else "copy_redesign"]
            verify_schedule_pair(path.parent, build, source_pin, expected)
        else:
            actual = digest(path)
            require(actual == expected, f"scratch hash mismatch {relative}: {actual} vs {expected}")


def verify_f300_selector(asm, fresh, archived):
    """Reproduce both exact f300 records on the same pinned circuit.

    The archive is reproducible with a zero flag. The assembled XOR selector
    exposes flag as IO, so its first flag CX need not be a copy. Keep the
    archive immutable and check the full accounting under each convention.
    """
    import numpy as np

    from research.oracle_cost import step6_mbu
    from research.oracle_cost.price_fixed import leaf_models
    from research.oracle_cost.selector_ip import build_csa_selector_ip
    from research.oracle_cost.step5_selector import W, rows

    spec = read(LOCK / "f300/lock_m.json")["selector"]
    require(spec["builder"] == "ip", "unexpected f300 selector builder")
    program, regs = build_csa_selector_ip(W, spec["yb"], spec["c"], spec["b"])
    inputs = sorted([*regs["value"], *regs["uniform"]])
    interface = sorted([*inputs, regs["flag"]])
    gates, width, stats = step6_mbu.transform(
        np.asarray(rows(program), dtype=np.int32), program.qubits, interface
    )
    saved = np.load(asm / "selector_mbu.npy", allow_pickle=False)
    require(saved.dtype == gates.dtype and np.array_equal(saved, gates)
            and hashlib.sha256(gates.tobytes()).hexdigest() == spec["sha256"]
            and stats["ccx_mbu"] == spec["ccx_mbu"], "f300 selector circuit mismatch")

    def record(io):
        depth, counts = leaf_models(gates.tolist(), width, io)
        return {"depth": depth, "charged_all": counts}

    require(archived == record(inputs), "f300 archived selector (zero flag)")
    require(fresh == record(interface), "f300 rebuilt selector (IO flag)")
    require(fresh["depth"] == archived["depth"] == spec["depth"], "f300 selector depths")
    print("f300 selector verified under distinct flag conventions, raw equality", fresh == archived)
    for label, value in (("archive, zero flag", archived), ("rebuilt, IO flag", fresh)):
        print(label, value["charged_all"])


def verify_price_fixed(name, asm, fresh, ref):
    for key in ("schedules", "leaves", "best", "best_schedule_per_model", "reflection"):
        require(fresh[key] == ref[key], f"{name} price_fixed {key}")
    if name == "f300":
        verify_f300_selector(asm, fresh["selector"], ref["selector"])
    else:
        require(fresh["selector"] == ref["selector"], f"{name} price_fixed selector")


FOLDERS = {"f300": "f300", "fc": "combo"}
SCHEDULES = ("wv4_s0", "wtree_s0")


def verify_replay_rows(replay, archived, context):
    rows = replay.get("rows")
    require(replay.get("all_ok") is True, f"{context} all_ok")
    require(isinstance(rows, list) and len(rows) == len(archived["rows"]) == 8,
            f"{context} incomplete replay")
    for seed, (row, reference) in enumerate(zip(rows, archived["rows"], strict=True)):
        label = f"{context} seed {seed}"
        require(type(row.get("seed")) is int and row["seed"] == reference["seed"] == seed,
                f"{label} seed index")
        for flag in ("restored", "circuit_equals_graph", "exp_words_match_direct"):
            require(row.get(flag) is True, f"{label} {flag}")
        calls = row.get("calls")
        require(calls == reference["calls"] and all(type(v) is int for v in calls.values()),
                f"{label} call counts")


def verify_replay(s, name, key):
    from research.controlled_source_completion.compact_parallel_v7 import fingerprint

    require(key in SCHEDULES, "unknown replay schedule")
    root = LOCK / FOLDERS[name]
    context = f"{name} {key}"
    cr = s / f"{name}_cr"
    step = cr / f"step_{key}"
    replay = read(s / f"{name}_{key}.json")
    # The producer resolves step_dir but records the unlookup argument literally.
    for field, path in (("step_dir", step), ("unlookup", cr / "unlookup")):
        expected = s.resolve() / path.relative_to(s)
        require(path.is_dir() and path.resolve() == expected, f"{context} redirected {field}")
        require(replay.get(field) == str(expected if field == "step_dir" else path),
                f"{context} wrong {field}")
    verify_replay_rows(replay, read(root / f"replay8_{key}.json"), context)

    # Both schedules use the same graph and library. The historical lock manifest
    # pins only the wv4 pair, so check local bindings on both schedules as well.
    source = step / "source.json"
    target = step / "target.json"
    require(digest(source) == digest(cr / "step_wv4_s0/source.json")
            and digest(target) == digest(s / name / "target.json"), f"{context} graph inputs")
    leaves = cr / "leaves"
    require(leaves.is_dir() and leaves.resolve() == s.resolve() / f"{name}_cr/leaves"
            and (step / "leaves").resolve(strict=True) == leaves.resolve(),
            f"{context} replay library")
    schedule = read(step / "schedule_capped.json")
    require(schedule["source_fingerprint"] == fingerprint(read(source))
            and schedule["target_fingerprint"] == fingerprint(read(target)),
            f"{context} schedule fingerprints")
    batches = read(root / "price_fixed.json")["schedules"][key]["batches"]
    require(len(schedule["groups"]) == batches, f"{context} batch count")
    if key == "wtree_s0":
        require(schedule != read(cr / "step_wv4_s0/schedule_capped.json"),
                f"{context} duplicate schedule")


def verify_bias(s, name):
    root = LOCK / "combo" if name == "fc" else LOCK
    bias = read(s / f"{name}_bias.json")
    archived = read(root / "bias_lock.json")
    base_splice = s / "s4_l145d14/step4_splice.json"
    splice = s / "fc_splice.json" if name == "fc" else base_splice
    lever = s / f"{name}_bias_lever.json"
    paths = (splice, s / "f300/fold.json", TAIL.relative_to(ROOT), lever)
    # Only open known inputs. The report cannot choose paths or omit an input.
    hashes = {str(p): digest(ROOT / p) for p in paths}
    require(bias.get("sha256") == hashes, f"{name} bias input hashes")
    require(bias == dict(archived, sha256=hashes), f"{name} bias rebuild")

    # A self-consistent rehash alone would allow changed proofs. Restore only
    # the recorded path strings and compare every other byte, including the
    # lever certificate's large integers, without parsing or rounding them.
    ref_splice = root / "step4_splice.json"
    fields = [(s / "s4_l14", read(ref_splice)["base"])]
    if name == "fc":
        fields.append((base_splice, LOCK.relative_to(ROOT) / "step4_splice.json"))
    for live, ref, replacements in (
        (splice, ref_splice, fields),
        (lever, root / "bias_lock_lever.json", [(splice, ref_splice.relative_to(ROOT))]),
    ):
        data = live.read_bytes()
        for current, historical in replacements:
            token = json.dumps(str(current)).encode()
            require(data.count(token) == 1, f"{live} provenance")
            data = data.replace(token, json.dumps(str(historical)).encode(), 1)
        require(data == ref.read_bytes(), f"{live} differs from {ref}")


def verify_stage(s, name, stage):
    require(name in FOLDERS, "unknown build")
    if stage == "bias":
        verify_bias(s, name)
    else:
        verify_replay(s, name, stage)


def verify_rebuilt(s):
    s = s.absolute()
    require(read(s / "window_feedback.json") == read(REACT / "window_feedback.json"), "window")
    verify_phase(read(s / "phase_check.json"))
    verify_lock_phase(s / "phase_check.jsonl")
    for name, label, folder in (("f300", "lock", "f300"), ("fc", "combo", "combo")):
        root = LOCK / folder
        verify_inputs(s, name, folder)
        for src, ref in [(s / "reaction" / f"react_{label}.json", REACT / f"react_{label}.json"),
                         (s / f"{name}_lock_m.json", root / "lock_m.json"),
                         (s / "f300/fold.json", LOCK / "f300/fold.json")]:
            require(read(src) == read(ref), f"rebuild differs at {src}")
        fresh, ref = read(s / f"{name}_pf/price_fixed.json"), read(root / "price_fixed.json")
        verify_price_fixed(name, s / f"{name}_asm", fresh, ref)
        verify_bias(s, name)
        for key in SCHEDULES:
            verify_replay(s, name, key)
    print("Rebuilt both schedules and prices, three feedback settings, window, bias and four replays")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--rebuilt", type=Path)
    mode.add_argument("--check-stage", nargs=3, metavar=("SCRATCH", "BUILD", "STAGE"))
    args = parser.parse_args()
    verify_pins()
    if args.check_stage:
        scratch, name, stage = args.check_stage
        verify_stage(Path(scratch).absolute(), name, stage)
        print("Verified", name, stage)
        raise SystemExit(0)
    ledger = summary()
    require(ledger == read(LOCK / "candidate.json"), "candidate ledger changed")
    print("Stored evidence only. Failure allocation", ledger["failure"])
    for label in ("combo", "lock"):
        print(label, ledger[label]["results"]["all"]["multi"])
    if args.rebuilt:
        verify_rebuilt(args.rebuilt)
