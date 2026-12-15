"""Step 5, depth cut 2 (branch oracle-cost): group leaf calls by critical path instead of by
call-count wave.

compact_parallel_v7.make_compact_schedule puts every call whose inputs are ready after the same
number of calls into
one wave, and the reaction depth charges each batch its tallest leaf. A 2-layer select on the
critical path then
waits behind a 30-layer add in the same wave, and the financial forward pass costs 2,020 layers
where its longest
dependency chain is 1,333.

This builder keeps everything else of v7 (same leaves, same bindings, same storage proof, same
first-fit packing under
the qubit cap, same reader): it only chooses the batches differently. Repeatedly, among the calls
whose inputs are
ready, it takes the one with the longest remaining chain (its own Toffoli depth plus its longest
successor chain),
sets D to its depth (the tallest of those tied within `slack` layers), and runs every ready call of
depth <= D in that
batch; taller ready calls wait for a later batch. Batches stay ordered, so every argument is
produced in an earlier
batch, which the full replay (step4_replay) checks on every gate.
Run: python -m research.oracle_cost.step5_schedule <step4_narrow_dir> <step5_selector_dir> <out_dir>
[cap] [slack]
"""

import json
import os
import shutil
import sys
from collections import Counter
from pathlib import Path

import numpy as np

from research.claim_debts_20261022.c11 import iterate_compile as C  # noqa: N812
from research.controlled_priority_completion.parallel_source import entries
from research.controlled_source_completion.compiler import resolve_library
from research.oracle_cost.ledger import leaf_toffoli_depth
from research.oracle_cost.step2_integrate import window_m
from research.oracle_cost.step4_narrow import narrow_validators
from research.oracle_cost.step5_selector import COEF, B, W, YB, build_csa_selector, rows

PACKING = "oracle-cost-critical-path-batches-v1"


def toffoli_depths(source):
    meta, lib = entries(source), resolve_library(source)
    return {
        k: int(leaf_toffoli_depth(np.load(lib / e["gate_file"]), e["resources"]["qubits"]))
        for k, e in meta.items()
    }


def critical_batches(source, tof, slack=0):
    """Ordered batches of call indices (before the qubit cap splits them)."""
    calls = source["forward_calls"]
    n = len(calls)
    dep = [tof[c["leaf"]] for c in calls]
    prod = {v: i for i, c in enumerate(calls) for v in c["out"]}
    preds = [sorted({prod[v] for v in c["args"] if v in prod}) for c in calls]
    succ = [[] for _ in range(n)]
    for i, ps in enumerate(preds):
        for j in ps:
            succ[j].append(i)
    tail = [0] * n
    for i in reversed(range(n)):  # forward_calls are in a topological order (checked below)
        assert all(j < i for j in preds[i]), "calls are not topologically ordered"
        tail[i] = dep[i] + max((tail[j] for j in succ[i]), default=0)
    waiting = [len(p) for p in preds]
    ready = {i for i in range(n) if not waiting[i]}
    batches = []
    while ready:
        top = max(tail[i] for i in ready)
        limit = max(dep[i] for i in ready if tail[i] >= top - slack)
        batch = sorted(i for i in ready if dep[i] <= limit)
        batches.append(batch)
        for i in batch:
            ready.discard(i)
            for j in succ[i]:
                waiting[j] -= 1
                if not waiting[j]:
                    ready.add(j)
    assert sorted(i for b in batches for i in b) == list(range(n))
    return batches, max(tail)


def make_schedule(target, source, cap, slack=0):
    base = V7.make_compact_schedule(
        target, source, cap
    )  # storage proof, fingerprints, copies, resources
    metadata = entries(source)
    widths = base["widths"]
    retained = base["retained_ssa_qubits"] + len(source["outputs"]) * source["word_width"]
    capacity = cap - retained
    tof = toffoli_depths(source)
    order, chain = critical_batches(source, tof, slack)
    calls, groups = source["forward_calls"], []
    for number, indices in enumerate(order, 1):
        indices = sorted(
            indices, key=lambda i: (-metadata[calls[i]["leaf"]]["resources"]["t_depth"], i)
        )
        packed = []
        for index in indices:
            call = calls[index]
            scratch = metadata[call["leaf"]]["resources"]["qubits"] - sum(
                widths[v] for v in call["out"]
            )
            batch = next((b for b in packed if b["scratch"] + scratch <= capacity), None)
            if batch is None:
                batch = dict(indices=[], scratch=0)
                packed.append(batch)
            batch["indices"].append(index)
            batch["scratch"] += scratch
        for batch in packed:
            rs = [metadata[calls[i]["leaf"]]["resources"] for i in batch["indices"]]
            copies = max(
                Counter(v for i in batch["indices"] for v in calls[i]["args"]).values(), default=0
            )
            groups.append(
                dict(
                    wave=number,
                    call_indices=batch["indices"],
                    private_scratch_qubits=batch["scratch"],
                    copy_rounds=copies,
                    t_depth=max(r["t_depth"] for r in rs),
                    clifford_t_depth=max(r["clifford_t_depth"] for r in rs) + 2 * copies,
                )
            )
    scratch = max(g["private_scratch_qubits"] for g in groups)
    resources = dict(base["resources"])
    output_depth = max(Counter(source["outputs"].values()).values(), default=0)
    resources.update(
        logical_qubits=base["retained_ssa_qubits"]
        + len(source["outputs"]) * source["word_width"]
        + scratch,
        max_reused_scratch_qubits=scratch,
        t_depth=2 * sum(g["t_depth"] for g in groups),
        clifford_t_depth=2 * sum(g["clifford_t_depth"] for g in groups) + output_depth,
        t_depth_schedule="Compact exact SSA; memory-capped critical-path leaf batches",
    )
    return dict(
        base,
        groups=groups,
        resources=resources,
        packing=PACKING + f" (slack {slack})",
        critical_path_forward_toffoli_depth=chain,
    ), base


V7 = None


def main(step_dir, selector_dir, out, cap=10_000_000, slack=0):
    global V7
    step_dir, out, cap, slack = Path(step_dir).resolve(), Path(out), int(cap), int(slack)
    out.mkdir(parents=True, exist_ok=False)
    target = json.loads((step_dir / "target.json").read_text())
    source = json.loads((step_dir / "source.json").read_text())
    mapping = json.loads((step_dir / "replacements.json").read_text())
    for name in ("target.json", "source.json", "replacements.json"):
        shutil.copy(step_dir / name, out / name)
    os.symlink(step_dir / "leaves", out / "leaves")
    with narrow_validators(mapping, step_dir / "leaves") as V:
        V7 = V
        schedule, wave_schedule = make_schedule(target, source, cap, slack)
    (out / "schedule_capped.json").write_text(json.dumps(schedule))
    from research.oracle_cost.step2_reflection import make_tree_reflection

    C.make_reflection = make_tree_reflection
    fin, _, _ = C.financial(source, target, schedule)
    fin_wave, _, _ = C.financial(source, target, wave_schedule)
    p, _ = build_csa_selector(W, YB, COEF, B)
    sel = np.asarray(rows(p), dtype=np.int32)
    n_rand = sum(nd["params"]["bits"] for nd in target["nodes"] if nd["op"] == "input") + B
    it, parts = C.compose(fin, sel, p.qubits, n_rand)
    it_wave, _ = C.compose(fin_wave, sel, p.qubits, n_rand)
    sel_check = json.loads((Path(selector_dir) / "step5_selector.json").read_text())
    assert it_wave["toffoli_depth"] == sel_check["iterate"]["toffoli_depth"], (
        "wave baseline does not reproduce"
    )
    supply = 4 * it["ccx"] / 1e5
    res = dict(
        schema="oracle-cost-step5-schedule-v1",
        packing=PACKING,
        slack=slack,
        cap=cap,
        batches=len(schedule["groups"]),
        wave_batches=len(wave_schedule["groups"]),
        critical_path_forward=schedule["critical_path_forward_toffoli_depth"],
        logical_qubits=schedule["resources"]["logical_qubits"],
        wave_logical_qubits=wave_schedule["resources"]["logical_qubits"],
        financial=fin,
        financial_wave=fin_wave,
        iterate=it,
        iterate_wave=it_wave,
        selector_toffoli_depth=parts["selector_toffoli_depth"],
        supply_depth=supply,
        window_m_depth_only=window_m(it["toffoli_depth"]),
        window_m=window_m(max(it["toffoli_depth"], supply)),
        window_m_wave=window_m(max(it_wave["toffoli_depth"], 4 * it_wave["ccx"] / 1e5)),
    )
    (out / "step5_schedule.json").write_text(
        json.dumps(res, indent=1, sort_keys=True, default=int) + "\n"
    )
    print(
        json.dumps(
            {
                k: res[k]
                for k in (
                    "batches",
                    "wave_batches",
                    "critical_path_forward",
                    "logical_qubits",
                    "selector_toffoli_depth",
                    "supply_depth",
                    "window_m",
                    "window_m_wave",
                )
            }
            | dict(
                fin_tof=fin["toffoli_depth"],
                fin_wave_tof=fin_wave["toffoli_depth"],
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
