"""Step 2c: swap the A11 ripple-add root leaf for the prefix-add root (prefix_sqrt.py) in a step-2
source.

Takes a directory written by step2_integrate.py (coefficient leaves already in), byte-copies every
other
leaf, writes the new root leaf with its own key and recounted resources, points every sqrt call at
it,
re-packs the memory-capped batches and recounts the iterate with C11's financial() and compose().
The new leaf is checked exact first (same interface: argument unchanged, output XOR isqrt(x << 40),
every private wire back to zero) on edge, square, near-square and random 46-bit inputs.
Run: python -m research.oracle_cost.step2_sqrt_integrate <step2_dir> <out_dir> <cap> <ladder|tree>
[n_random]
"""

import hashlib
import json
import random
import shutil
import sys
from math import isqrt
from pathlib import Path

import numpy as np

from research.claim_debts_20261022.c11 import iterate_compile as C  # noqa: N812
from research.controlled_source_completion.compact_parallel_v7 import make_compact_schedule
from research.limitation_program_20261001.checkpoint_circuit import _native_cost
from research.limitation_program_20261001.constant_library import canonical
from research.oracle_cost.prefix_sqrt import build_prefix_sqrt, leaf_spec
from research.oracle_cost.step2_integrate import C11_OUT, window_m

OLD_KEY = "160a18dba2e09b8e1ad2"


def to_array(p):
    out = np.zeros((len(p.gates), 4), np.int32)
    for i, t in enumerate(p.gates):
        out[i, 0] = len(t)
        out[i, 1 : 1 + len(t)] = t
    return out


def check(p, args, outs, n_random):
    rng = random.Random(20261205)
    xs = [0, 1, 2, 3, (1 << 46) - 1, 1 << 45, (1 << 45) - 1]
    xs += [s * s for s in (1, 2, 3, 1000, 2**22, 2**23 - 1)] + [
        s * s - 1 for s in (2, 1000, 2**23 - 1)
    ]
    xs += [rng.getrandbits(46) for _ in range(n_random)]
    mask = sum(1 << b for b in list(args[0]) + list(outs[0]))
    for x in xs:
        d = rng.getrandbits(72)
        st = sum(((x >> i) & 1) << b for i, b in enumerate(args[0]))
        st |= sum(((d >> i) & 1) << b for i, b in enumerate(outs[0]))
        st = p.run(st)
        assert sum(((st >> b) & 1) << i for i, b in enumerate(args[0])) == x, "argument changed"
        assert sum(((st >> b) & 1) << i for i, b in enumerate(outs[0])) ^ d == isqrt(x << 40), (
            "wrong root"
        )
        assert st & ~mask == 0, "private wire left dirty"
    return len(xs)


def main(step2_dir, out, cap, reflection, n_random=200):
    cap, n_random = int(cap), int(n_random)
    step2_dir, out = Path(step2_dir).resolve(), Path(out).resolve()
    out.mkdir(parents=True, exist_ok=False)
    source = json.loads((step2_dir / "source.json").read_text())
    target = json.loads((step2_dir / "target.json").read_text())
    old = json.loads((step2_dir / "leaves" / f"{OLD_KEY}.json").read_text())
    p, args, outs = build_prefix_sqrt(variant="brent-kung")
    cases = check(p, args, outs, n_random)
    gates = to_array(p)
    spec = dict(
        leaf_spec(variant="brent-kung"), integration_lowering=old["spec"]["integration_lowering"]
    )
    key = hashlib.sha256(canonical(spec).encode()).hexdigest()[:20]
    cost = _native_cost(gates, p.qubits, False)
    resources = dict(
        old["resources"],
        qubits=p.qubits,
        **{k: v for k, v in cost.items() if k in old["resources"]},
    )
    assert list(args[0]) == old["args"][0] and list(outs[0]) == old["outs"][0], "interface differs"
    shutil.copytree(step2_dir / "leaves", out / "leaves")
    np.save(out / "leaves" / f"{key}.npy", gates)
    sha = hashlib.sha256((out / "leaves" / f"{key}.npy").read_bytes()).hexdigest()
    entry = dict(old, key=key, spec=spec, resources=resources, gate_file=f"{key}.npy", sha256=sha)
    (out / "leaves" / f"{key}.json").write_text(json.dumps(entry))
    n_sites = 0
    for call in source["forward_calls"]:
        if call["leaf"] == OLD_KEY:
            call["leaf"] = key
            n_sites += 1
    source["library_keys"] = sorted(
        {c["leaf"] for c in source["forward_calls"]} | (set(source["library_keys"]) - {OLD_KEY})
    )
    source["library"] = str(out / "leaves")
    source["library_workspace_relative"] = str(out / "leaves")
    (out / "source.json").write_text(json.dumps(source))
    shutil.copy2(step2_dir / "target.json", out / "target.json")
    import research.controlled_source_completion.compact_parallel_v7 as V7  # noqa: N812
    from research.limitation_program_20261001.prove_nonrestoring_input import (
        prove_nonrestoring_site,
    )

    a11_validate = V7.validate_nonrestoring_entry

    def validate(target_, node, entry_, bounds):
        """A11's checks for the new leaf: same range proof and interface, our own spec and key."""
        if entry_.get("key") != key:
            return a11_validate(target_, node, entry_, bounds)
        bits = entry_["input_contract"]["unsigned_input_bits"]
        proof = prove_nonrestoring_site(target_, node, bounds, bits)
        assert proof is not None, "unsigned input range not proved at this site"
        assert canonical(entry_["spec"]) == canonical(spec) and entry_["op"] == "sqrt"
        width = target_["width"]
        assert entry_["args"] == [list(range(width))] and entry_["outs"] == [
            list(range(width, 2 * width))
        ]
        return proof

    saved = V7.LOOKUP_LOWERING, V7.validate_nonrestoring_entry
    V7.LOOKUP_LOWERING, V7.validate_nonrestoring_entry = "shared-prefix-xor-v1", validate
    try:
        schedule = make_compact_schedule(target, source, cap)
    finally:
        V7.LOOKUP_LOWERING, V7.validate_nonrestoring_entry = saved
    assert schedule["resources"]["logical_qubits"] <= cap
    (out / "schedule_capped.json").write_text(json.dumps(schedule))
    if reflection == "tree":
        from research.oracle_cost.step2_reflection import make_tree_reflection

        C.make_reflection = make_tree_reflection
    fin, costs, tof = C.financial(source, target, schedule)
    u2 = json.loads((C11_OUT / "u2_selector_gates.json").read_text())
    n_rand = source["resources"]["random_hadamards"] + 53
    it, parts = C.compose(fin, np.asarray(u2["gates"], dtype=np.int32), u2["qubits"], n_rand)
    res = dict(
        schema="oracle-cost-step2-sqrt-v1",
        cap=cap,
        reflection=reflection,
        sqrt_key=key,
        sqrt_sites=n_sites,
        leaf_checked_inputs=cases,
        leaf_resources=resources,
        old_leaf_resources=old["resources"],
        leaf_toffoli_depth=dict(new=tof[key]),
        batches=len(schedule["groups"]),
        schedule_resources=schedule["resources"],
        financial=fin,
        iterate=it,
        window_m=window_m(it["toffoli_depth"]),
    )
    (out / "step2_sqrt.json").write_text(json.dumps(res, indent=1, sort_keys=True, default=int))
    print(
        json.dumps(
            dict(
                cap=cap,
                reflection=reflection,
                sites=n_sites,
                cases=cases,
                leaf_tof=tof[key],
                fin_tof=fin["toffoli_depth"],
                it_tof=it["toffoli_depth"],
                it_t=it["t_count"],
                it_ccx=it["ccx"],
                batches=len(schedule["groups"]),
                window_m=res["window_m"],
            ),
            indent=1,
            default=int,
        )
    )


if __name__ == "__main__":
    main(*sys.argv[1:])
