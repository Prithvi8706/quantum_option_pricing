"""Step 2d (branch oracle-cost): swap checked low-depth leaves into a step-2 source and recount the
iterate.

Input is a directory written by step2_sqrt_integrate.py (or by this script). Every leaf listed in
check_lowdepth.REPLACEMENTS whose exactness row in <check.json> is ok is rebuilt, its gate hash
compared with
the checked one, written under a new key (old spec + this lowering), and every call on the old key
is
re-pointed. All other leaves are byte-copied.

Storage proofs: each new leaf keeps the archived leaf's op, params and input contract, so the
compiler's
invocation checks (range proofs, zero-low and signed-count contracts) are run on the archived entry
it
replaces, unchanged. The mapping new key -> archived key is written to replacements.json and carried
forward; it includes the prefix sqrt root from step 2c, which is validated against A11's entry the
same way.
Then: make_compact_schedule at the given cap, C11 financial() and compose() with the tree
reflection.
Run: python -m research.oracle_cost.step2_swap <step_dir> <check.json> <out_dir> <cap>
[keys,comma,separated]
"""

import hashlib
import json
import shutil
import sys
from pathlib import Path

import numpy as np

from research.claim_debts_20261022.c11 import iterate_compile as C  # noqa: N812
from research.controlled_source_completion.primitives import array_gates
from research.limitation_program_20261001.checkpoint_circuit import _native_cost
from research.limitation_program_20261001.constant_library import canonical
from research.oracle_cost.check_lowdepth import REPLACEMENTS
from research.oracle_cost.lowdepth_leaves import LOWERING
from research.oracle_cost.step2_integrate import A10, C11_OUT, window_m

SQRT_STEP = {
    "9675cb11f39c5031dac5": "160a18dba2e09b8e1ad2"
}  # step 2c prefix sqrt -> A11 ripple sqrt


def patched_validators(mapping, metadata_dir):
    """Context: run each compiler invocation check on the archived entry a new key replaces."""
    import contextlib

    import research.controlled_source_completion.compact_parallel_v7 as V7  # noqa: N812

    names = (
        "is_coefficient_entry",
        "validate_coefficient_entry",
        "is_narrow_shift_entry",
        "validate_shift_entry",
        "_is_unsigned_entry",
        "_validate_unsigned_entry",
        "is_range_entry",
        "validate_range_entry",
        "is_square_entry",
        "validate_square_entry",
    )
    archived = {
        new: json.loads((metadata_dir / f"{old}.json").read_text()) for new, old in mapping.items()
    }

    def swap(entry):
        return archived.get(entry.get("key"), entry)

    def wrap(fn, is_check):
        if is_check:
            return lambda entry: fn(swap(entry))
        return lambda target, node, entry, *rest, **kw: fn(target, node, swap(entry), *rest, **kw)

    @contextlib.contextmanager
    def ctx():
        saved = {n: getattr(V7, n) for n in names}
        saved_label = V7.LOOKUP_LOWERING
        try:
            for n in names:
                setattr(V7, n, wrap(saved[n], n.startswith("is_") or n == "_is_unsigned_entry"))
            V7.LOOKUP_LOWERING = (
                "shared-prefix-xor-v1"  # label the archived lookup leaves were keyed under
            )
            yield V7
        finally:
            for n, fn in saved.items():
                setattr(V7, n, fn)
            V7.LOOKUP_LOWERING = saved_label

    return ctx()


def main(step_dir, check_file, out, cap, keys=None):
    cap = int(cap)
    step_dir, out = Path(step_dir).resolve(), Path(out).resolve()
    out.mkdir(parents=True, exist_ok=False)
    checks = json.loads(Path(check_file).read_text())
    keys = keys.split(",") if keys else list(REPLACEMENTS)
    source = json.loads((step_dir / "source.json").read_text())
    target = json.loads((step_dir / "target.json").read_text())
    previous = step_dir / "replacements.json"
    mapping = json.loads(previous.read_text()) if previous.exists() else dict(SQRT_STEP)
    shutil.copytree(step_dir / "leaves", out / "leaves")
    used = {c["leaf"] for c in source["forward_calls"]}
    swapped = {}
    for old_key in keys:
        assert checks[old_key]["ok"], f"{old_key} is not checked exact"
        assert old_key in used, f"{old_key} is not called in this source"
        label, builder, _, _ = REPLACEMENTS[old_key]
        old = json.loads((out / "leaves" / f"{old_key}.json").read_text())
        p, args, outs = builder()
        gates = array_gates(p)
        assert hashlib.sha256(gates.tobytes()).hexdigest() == checks[old_key]["gate_sha256"], (
            "not the checked gates"
        )
        spec = dict(
            old.get("spec") or {},
            op=old["op"],
            params=old["params"],
            oracle_cost_lowering=LOWERING,
            oracle_cost_label=label,
            replaces=old_key,
        )
        key = hashlib.sha256(canonical(spec).encode()).hexdigest()[:20]
        cost = _native_cost(gates, p.qubits, False)
        resources = dict(
            old["resources"],
            qubits=p.qubits,
            **{k: v for k, v in cost.items() if k in old["resources"]},
        )
        np.save(out / "leaves" / f"{key}.npy", gates)
        sha = hashlib.sha256((out / "leaves" / f"{key}.npy").read_bytes()).hexdigest()
        entry = dict(
            old,
            key=key,
            spec=spec,
            resources=resources,
            gate_file=f"{key}.npy",
            sha256=sha,
            args=[list(a) for a in args],
            outs=[list(o) for o in outs],
        )
        (out / "leaves" / f"{key}.json").write_text(json.dumps(entry))
        mapping[key] = mapping.get(old_key, old_key)
        swapped[old_key] = dict(
            new_key=key,
            label=label,
            sites=0,
            toffoli_depth=checks[old_key]["toffoli_depth"],
            old_toffoli_depth=checks[old_key]["old_toffoli_depth"],
        )
        for call in source["forward_calls"]:
            if call["leaf"] == old_key:
                call["leaf"] = key
                swapped[old_key]["sites"] += 1
    source["library_keys"] = sorted(
        {c["leaf"] for c in source["forward_calls"]} | (set(source["library_keys"]) - set(swapped))
    )
    source["library"] = str(out / "leaves")
    source["library_workspace_relative"] = str(out / "leaves")
    (out / "source.json").write_text(json.dumps(source))
    (out / "replacements.json").write_text(json.dumps(mapping, indent=1))
    shutil.copy2(step_dir / "target.json", out / "target.json")
    with patched_validators(mapping, out / "leaves") as V7:
        schedule = V7.make_compact_schedule(target, source, cap)
    baseline = json.loads((A10 / "schedule_capped.json").read_text())
    for field in (
        "widths",
        "proof_masks",
        "proof_reasons",
        "argument_and_output_copy_cx",
        "baseline_argument_and_output_copy_cx",
    ):
        assert schedule[field] == baseline[field], f"storage/copy accounting changed: {field}"
    assert schedule["resources"]["logical_qubits"] <= cap, "schedule exceeds the cap"
    (out / "schedule_capped.json").write_text(json.dumps(schedule))
    from research.oracle_cost.step2_reflection import make_tree_reflection

    C.make_reflection = make_tree_reflection
    fin, costs, tof = C.financial(source, target, schedule)
    u2 = json.loads((C11_OUT / "u2_selector_gates.json").read_text())
    n_rand = source["resources"]["random_hadamards"] + 53
    it, parts = C.compose(fin, np.asarray(u2["gates"], dtype=np.int32), u2["qubits"], n_rand)
    res = dict(
        schema="oracle-cost-step2-swap-v1",
        cap=cap,
        reflection="tree",
        swapped=swapped,
        batches=len(schedule["groups"]),
        schedule_resources=schedule["resources"],
        financial=fin,
        iterate=it,
        window_m=window_m(it["toffoli_depth"]),
        leaf_toffoli_depth=tof,
    )
    (out / "step2_swap.json").write_text(json.dumps(res, indent=1, sort_keys=True, default=int))
    print(
        json.dumps(
            dict(
                cap=cap,
                swapped={k: v["sites"] for k, v in swapped.items()},
                fin_tof=fin["toffoli_depth"],
                it_tof=it["toffoli_depth"],
                it_t=it["t_count"],
                it_ccx=it["ccx"],
                qubits=schedule["resources"]["logical_qubits"],
                batches=len(schedule["groups"]),
                window_m=res["window_m"],
            ),
            indent=1,
            default=int,
        )
    )


if __name__ == "__main__":
    main(*sys.argv[1:])
