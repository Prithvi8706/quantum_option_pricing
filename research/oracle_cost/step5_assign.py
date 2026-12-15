"""Step 5, cuts 1-3 together (branch oracle-cost): fan-out leaves on chosen calls, critical-path
batches, CSA selector.

Starts from a step 4 narrow-word directory. lt calls always take the fan-out leaf of their class
(same Toffoli count,
lower depth). add/sub calls take it per --mode:
  all       every narrow add/sub call;
  critical  only calls within `margin` layers of the forward critical path, re-checked after each
  pass until stable,
            so the extra Toffolis (T supply) go only where they shorten the iterate;
  none      no fan-out leaf at all, lt included (cut 3 removed: cuts 1 and 2 only, every narrow leaf
  stays Brent-Kung).
Validation: the step 4 narrow validator, accepting either lowering of the same narrow spec (same
contract, proved on
bound_graph before storage), so step4_replay replays the result unchanged.
Run: python -m research.oracle_cost.step5_assign <step4_narrow_dir> <step5_selector_dir> <out_dir>
<mode> [cap] [margin]
"""

import contextlib
import json
import shutil
import sys
from collections import Counter
from pathlib import Path

import numpy as np

from research.claim_debts_20261022.c11 import iterate_compile as C  # noqa: N812
from research.limitation_program_20261001.constant_library import canonical
from research.oracle_cost.csum_ext import bound_graph  # csum-aware; interval_bounds.py stays pinned
from research.oracle_cost import step4_narrow as S4  # noqa: N812
from research.oracle_cost import step5_schedule as S5S  # noqa: N812
from research.oracle_cost.ledger import leaf_toffoli_depth
from research.oracle_cost.step2_integrate import window_m
from research.oracle_cost.step5_fanout import LOWERING as FANOUT, check_fanout, exhaustive_small
from research.oracle_cost.step5_selector import COEF, B, W, YB, build_csa_selector, rows


def fanout_spec(op, w):
    return dict(S4.narrow_spec(op, w), lowering=FANOUT, prefix="sklansky-fanout")


def validate_either(node, entry, bounds):
    """S4.validate_narrow, accepting the Brent-Kung or the fan-out lowering of the same narrow
    spec."""
    spec = entry.get("spec") or {}
    if spec.get("lowering") != FANOUT:
        return ORIGINAL_VALIDATE(node, entry, bounds)
    contract = entry.get("input_contract")
    if not isinstance(contract, dict) or set(contract) != {"signed_narrow_bits"}:
        raise ValueError("unsupported narrow contract")
    w = contract["signed_narrow_bits"]
    if (
        type(w) is not int
        or not 2 <= w < W
        or entry.get("op") not in S4.NARROW_OPS
        or entry["op"] != node["op"]
    ):
        raise ValueError("invalid narrow leaf")
    expected = fanout_spec(entry["op"], w)
    if canonical(spec) != canonical(expected) or entry.get("key") != S4.spec_key(expected):
        raise ValueError("fan-out leaf specification/key mismatch")
    need = S4.proved_bits(node, bounds)
    if need > w:
        raise ValueError(f"narrow contract not proved: needs {need} > {w} bits")
    return need


ORIGINAL_VALIDATE = S4.validate_narrow


@contextlib.contextmanager
def fanout_validators(mapping, leaf_dir):
    S4.validate_narrow = validate_either
    try:
        with S4.narrow_validators(mapping, leaf_dir) as V7:
            yield V7
    finally:
        S4.validate_narrow = ORIGINAL_VALIDATE


def chain(calls, dep):
    prod = {v: i for i, c in enumerate(calls) for v in c["out"]}
    preds = [[prod[v] for v in c["args"] if v in prod] for c in calls]
    head = [0] * len(calls)
    for i in range(len(calls)):
        head[i] = dep[i] + max((head[j] for j in preds[i]), default=0)
    succ = [[] for _ in calls]
    for i, ps in enumerate(preds):
        for j in ps:
            succ[j].append(i)
    tail = [0] * len(calls)
    for i in reversed(range(len(calls))):
        tail[i] = dep[i] + max((tail[j] for j in succ[i]), default=0)
    cp = max(tail)
    return cp, [cp - (head[i] + tail[i] - dep[i]) for i in range(len(calls))]


def main(step_dir, selector_dir, out, mode, cap=10_000_000, margin=0, n_check=300):
    sys.set_int_max_str_digits(0)
    step_dir, out, cap, margin = (
        Path(step_dir).resolve(),
        Path(out).resolve(),
        int(cap),
        int(margin),
    )
    assert mode in ("all", "critical", "none")
    out.mkdir(parents=True, exist_ok=False)
    target = json.loads((step_dir / "target.json").read_text())
    source = json.loads((step_dir / "source.json").read_text())
    mapping = json.loads((step_dir / "replacements.json").read_text())
    shutil.copytree(step_dir / "leaves", out / "leaves")
    leaves = out / "leaves"
    bounds, _ = bound_graph(target)
    nodes = [n for n in target["nodes"] if n["op"] != "input"]
    calls = [dict(c) for c in source["forward_calls"]]
    meta = {k: json.loads((leaves / f"{k}.json").read_text()) for k in {c["leaf"] for c in calls}}
    depth_of = {
        k: leaf_toffoli_depth(np.load(leaves / e["gate_file"]), e["resources"]["qubits"])
        for k, e in meta.items()
    }
    checks, built = {}, {}
    small = {f"{op}{w}": exhaustive_small(op, w) for op in S4.NARROW_OPS for w in (3, 4, 5, 6)}
    assert all(r["ok"] for r in small.values()), small

    def fanout_leaf(op, w):
        if (op, w) not in built:
            rep, objs = check_fanout(op, w, n_check, 7000 + 1000 * S4.NARROW_OPS.index(op) + w)
            assert rep["ok"], rep
            p, args, outs, gates = objs
            spec = fanout_spec(op, w)
            key = S4.spec_key(spec)
            S4._save(
                leaves,
                key,
                op,
                {},
                p,
                args,
                outs,
                gates,
                spec=spec,
                input_contract=spec["input_contract"],
                oracle_cost_check=rep,
            )
            checks[f"{op}{w}"] = rep
            built[op, w] = (key, rep["toffoli_depth"])
        return built[op, w]

    candidates = {}
    for i, (node, call) in enumerate(zip(nodes, calls)):
        e = meta[call["leaf"]]
        if S4.is_narrow_entry(e) and (e.get("spec") or {}).get("lowering") == S4.LOWERING:
            w = e["input_contract"]["signed_narrow_bits"]
            key, d = fanout_leaf(node["op"], w)
            if d < depth_of[call["leaf"]]:
                candidates[i] = key
    dep = [depth_of[c["leaf"]] for c in calls]
    chosen, passes = set(), 0
    if mode == "all":
        chosen = set(candidates)
    elif mode == "none":
        chosen = set()
    else:
        chosen = {i for i in candidates if nodes[i]["op"] == "lt"}
        while True:
            d = [
                built[
                    nodes[i]["op"], meta[calls[i]["leaf"]]["input_contract"]["signed_narrow_bits"]
                ][1]
                if i in chosen
                else dep[i]
                for i in range(len(calls))
            ]
            cp, slack = chain(calls, d)
            add = {i for i in candidates if i not in chosen and slack[i] <= margin}
            passes += 1
            if not add:
                break
            chosen |= add
    swaps = Counter()
    for i in chosen:
        swaps[nodes[i]["op"]] += 1
        calls[i]["leaf"] = candidates[i]
    new_source = dict(
        source,
        forward_calls=calls,
        library=str(leaves),
        library_workspace_relative=str(leaves),
        library_keys=sorted({c["leaf"] for c in calls}),
    )
    (out / "target.json").write_text(json.dumps(target))
    (out / "source.json").write_text(json.dumps(new_source))
    (out / "replacements.json").write_text(json.dumps(mapping, indent=1))
    (out / "fanout_checks.json").write_text(
        json.dumps(dict(exhaustive_small=small, full=checks), indent=1)
    )
    with fanout_validators(mapping, leaves) as V7:
        S5S.V7 = V7
        schedule, _ = S5S.make_schedule(target, new_source, cap, 0)
    (out / "schedule_capped.json").write_text(json.dumps(schedule))
    from research.oracle_cost.step2_reflection import make_tree_reflection

    C.make_reflection = make_tree_reflection
    fin, _, _ = C.financial(new_source, target, schedule)
    p, _ = build_csa_selector(W, YB, COEF, B)
    n_rand = sum(nd["params"]["bits"] for nd in target["nodes"] if nd["op"] == "input") + B
    it, parts = C.compose(fin, np.asarray(rows(p), dtype=np.int32), p.qubits, n_rand)
    supply = 4 * it["ccx"] / 1e5
    res = dict(
        schema="oracle-cost-step5-assign-v1",
        mode=mode,
        margin=margin,
        cap=cap,
        passes=passes,
        swaps=dict(swaps),
        candidates=len(candidates),
        checks=checks,
        critical_path_forward=schedule["critical_path_forward_toffoli_depth"],
        batches=len(schedule["groups"]),
        logical_qubits=schedule["resources"]["logical_qubits"],
        financial=fin,
        iterate=it,
        selector_toffoli_depth=parts["selector_toffoli_depth"],
        supply_depth=supply,
        window_m_depth_only=window_m(it["toffoli_depth"]),
        window_m=window_m(max(it["toffoli_depth"], supply)),
    )
    (out / "step5_assign.json").write_text(
        json.dumps(res, indent=1, sort_keys=True, default=int) + "\n"
    )
    print(
        json.dumps(
            {
                k: res[k]
                for k in (
                    "mode",
                    "margin",
                    "passes",
                    "swaps",
                    "candidates",
                    "critical_path_forward",
                    "batches",
                    "logical_qubits",
                    "supply_depth",
                    "window_m",
                    "window_m_depth_only",
                )
            }
            | dict(
                fin_tof=fin["toffoli_depth"],
                it_tof=it["toffoli_depth"],
                it_ccx=it["ccx"],
                it_t=it["t_count"],
            ),
            indent=1,
            default=int,
        )
    )


if __name__ == "__main__":
    main(*sys.argv[1:])
