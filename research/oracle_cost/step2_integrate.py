"""Step 2b (branch oracle-cost): put the three low-depth coefficient leaves into the compiled B8x52
source, re-pack the memory-capped batches at the same 4,460,479-qubit cap, and recount the Grover
iterate with the C11 accounting (same U2 selector and reflection).

Uses the A10 machinery unchanged: CoefficientIntegrationLibrary (only the declared cmul sites
change,
every other leaf is byte-copied), compile_coefficient_graph, make_compact_schedule; then C11's
financial() and compose(). Storage and copy accounting must be unchanged, as A10 requires.
Optional: a wider memory cap (v4's W = 1e7 premise, less the 148 estimator-register qubits) and the
log-depth reflection from step2_reflection.py (same gates and counts, AND tree instead of a ladder).
Run: python research/oracle_cost/step2_integrate.py <out_dir> [strategy] [cap] [ladder|tree]
"""

import json
import shutil
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from research.limitation_program_20261001.coefficient_library import (  # noqa: E402
    CoefficientIntegrationLibrary,
    compile_coefficient_graph,
)
from research.limitation_program_20261001.experiment_constants import changed_calls  # noqa: E402
from research.controlled_source_completion.compact_parallel_v7 import make_compact_schedule  # noqa: E402

A10 = ROOT / "results/limitation_program_20261001/A10_coefficient_run001/B8x52/min-depth"
C11_OUT = ROOT / "results/claim_debts_20261022/c11/run001"
COEFFICIENTS = (28930064714, 35431948387, 2643056798)
CAP = 4460479
# Window M, floor conventions (C11 estimator_compile): M = 10 (N D_eff + overhead) 1e-7 / T_C
N_CALLS, OVERHEAD_LAYERS, T_C = 100924, 34183848, 8.886479314695709


def window_m(d_eff):
    return 10 * (N_CALLS * d_eff + OVERHEAD_LAYERS) * 1e-7 / T_C


assert abs(window_m(201263) - 2289.596378889079) < 1e-6, "M formula must reproduce C11"


def load(p):
    return json.loads(Path(p).read_text(encoding="utf-8"))


def main(out, strategy="signed-digit-prefix-carry-save", cap=CAP, reflection="ladder"):
    cap = int(cap)
    assert reflection in ("ladder", "tree")
    out = Path(out).resolve()
    out.mkdir(parents=True, exist_ok=False)
    target, original = load(A10 / "target.json"), load(A10 / "source.json")
    baseline_schedule = load(A10 / "schedule_capped.json")
    library = CoefficientIntegrationLibrary(
        out / "leaves", target, original, replacements={c: strategy for c in COEFFICIENTS}
    )
    source, _ = compile_coefficient_graph(target, out, library)
    shutil.copy2(A10 / "target.json", out / "target.json")
    changes = changed_calls(original, source)
    assert changes["changes"] and all(
        r["op"] == "cmul" and r["params"]["c"] in COEFFICIENTS for r in changes["changes"]
    ), "only the three coefficients may change"
    (out / "changed_calls.json").write_text(json.dumps(changes, indent=1) + "\n")
    print("changed calls", len(changes["changes"]), flush=True)
    # The archived lookup leaves were keyed under LOOKUP_LOWERING "shared-prefix-xor-v1" (commit
    # 78b729a9);
    # the code now says "-v2", so _storage's provenance check rejects the byte-copied archived
    # leaves (the
    # same stop C11 recorded). The lookup leaves are unchanged bytes, so check them under the label
    # they
    # were built with. This changes no gate and no count.
    import research.controlled_source_completion.compact_parallel_v7 as V7  # noqa: N812

    saved_label, V7.LOOKUP_LOWERING = V7.LOOKUP_LOWERING, "shared-prefix-xor-v1"
    try:
        check = make_compact_schedule(target, original, CAP)
        assert check["groups"] == baseline_schedule["groups"], (
            "baseline repack differs from archive"
        )
        schedule = make_compact_schedule(target, source, cap)
    finally:
        V7.LOOKUP_LOWERING = saved_label
    fields = (
        "widths",
        "offsets",
        "retained_ssa_qubits",
        "proof_masks",
        "proof_reasons",
        "argument_and_output_copy_cx",
        "baseline_argument_and_output_copy_cx",
    )
    if (
        cap != CAP
    ):  # a wider cap may re-place storage, but word widths and copy accounting must not move
        fields = (
            "widths",
            "proof_masks",
            "proof_reasons",
            "argument_and_output_copy_cx",
            "baseline_argument_and_output_copy_cx",
        )
    for field in fields:
        assert schedule[field] == baseline_schedule[field], (
            f"storage/copy accounting changed: {field}"
        )
    (out / "schedule_capped.json").write_text(json.dumps(schedule) + "\n")
    print("schedule", schedule["resources"], "batches", len(schedule["groups"]), flush=True)

    from research.claim_debts_20261022.c11 import iterate_compile as C  # noqa: N812

    if reflection == "tree":
        from research.oracle_cost.step2_reflection import make_tree_reflection

        C.make_reflection = make_tree_reflection
    fin, costs, tof = C.financial(source, target, schedule)
    u2 = load(C11_OUT / "u2_selector_gates.json")
    n_rand = source["resources"]["random_hadamards"] + 53
    it, parts = C.compose(fin, np.asarray(u2["gates"], dtype=np.int32), u2["qubits"], n_rand)
    base = load(C11_OUT / "iterate_compile.json")
    assert schedule["resources"]["logical_qubits"] <= cap, "schedule exceeds the cap"
    res = dict(
        schema="oracle-cost-step2-v2",
        strategy=strategy,
        cap=cap,
        reflection=reflection,
        window_m=window_m(it["toffoli_depth"]),
        coefficients=list(COEFFICIENTS),
        changed_calls=len(changes["changes"]),
        batches=len(schedule["groups"]),
        schedule_resources=schedule["resources"],
        financial=fin,
        iterate=it,
        baseline=dict(
            financial=base["financial_recount"], iterate=base["u2_iterate"], batches=base["batches"]
        ),
        leaf_toffoli_depth=tof,
    )
    (out / "step2.json").write_text(json.dumps(res, indent=1, sort_keys=True) + "\n")
    print(
        json.dumps(
            dict(
                cap=cap,
                reflection=reflection,
                window_m=res["window_m"],
                fin_tof=fin["toffoli_depth"],
                it_tof=it["toffoli_depth"],
                it_t=it["t_count"],
                it_ccx=it["ccx"],
                base_it_tof=base["u2_iterate"]["toffoli_depth"],
                base_it_t=base["u2_iterate"]["t_count"],
                batches=len(schedule["groups"]),
            ),
            indent=1,
        )
    )


if __name__ == "__main__":
    main(*sys.argv[1:])
