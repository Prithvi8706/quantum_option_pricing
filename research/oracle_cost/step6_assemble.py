"""Step 6, assembly (branch oracle-cost): the measured-uncompute leaves in the step 5 circuit,
re-batched, and M.

Takes the step 5 directory and the step6_mbu output (rewritten leaves, same keys and contracts).
Writes a directory
that step6_replay replays unchanged: target, replacements and the step 5 forward calls, with the
library pointing at the
rewritten leaves, and a fresh critical-path schedule (step5_schedule) using the rewritten depths and
qubit counts
(pool wires included in each leaf's private scratch, so the cap packing sees them).

Iterate: financial forward + inverse (the executor runs each leaf's one gate list in both passes) +
2 x selector
+ CZ + reflection, as c11.iterate_compile.compose. The CSA selector and the tree reflection get the
same rewrite:
the selector is compute / flag / uncompute; the reflection's AND tree is uncomputed after its CZ.
Both are checked on
lanes (all inputs for the small selector cases, random branches for the production ones), with
random, all-0 and
all-1 measurement outcomes. Counting convention as before: CCX count x 4 / 1e5 is the T supply
depth, MBUs add no T.
Run: python -m research.oracle_cost.step6_assemble <step5_dir> <step6_mbu_dir> <out_dir> [cap]
"""

import json
import random
import sys
from pathlib import Path

import numpy as np

from research.claim_debts_20261022.c11 import iterate_compile as C  # noqa: N812
from research.oracle_cost import step5_schedule as S5S  # noqa: N812
from research.oracle_cost import step6_mbu as M  # noqa: N812
from research.oracle_cost.ledger import leaf_toffoli_depth
from research.oracle_cost.step2_integrate import window_m
from research.oracle_cost.step2_reflection import make_tree_reflection
from research.oracle_cost.step5_assign import fanout_validators
from research.oracle_cost.step5_selector import COEF, B, W, YB, build_csa_selector, rows


def financial(source, schedule, depth_of, ccx_of):
    """Per batch: 2 x the tallest leaf (forward pass and inverse pass); CCX: every call twice."""
    calls, d, c = source["forward_calls"], 0, 0
    for g in schedule["groups"]:
        d += 2 * max(depth_of[calls[i]["leaf"]] for i in g["call_indices"])
        c += sum(2 * ccx_of[calls[i]["leaf"]] for i in g["call_indices"])
    return dict(toffoli_depth=d, ccx=c)


def selector():
    """The production CSA selector rewritten, checked, plus every small exhaustive case of
    step5_selector rewritten
    and checked on all inputs at once."""
    small = []
    for args in [
        (6, 4, 3, 6),
        (6, 4, 13, 8),
        (7, 5, 11, 9),
        (5, 3, 211, 11),
        (6, 4, 5, 7),
        (5, 3, 1, 3),
        (6, 5, 211, 6),
    ]:
        p, regs = build_csa_selector(*args)
        g = np.asarray(rows(p), dtype=np.int32)
        io = list(regs["value"]) + list(regs["uniform"]) + [regs["flag"]]
        new, qn, st = M.transform(g, p.qubits, io)
        proof = M.static_check(new, qn, io, ref=(g, p.qubits))
        _, y_bits, c, b = args
        cases = [(y, s) for y in range(1 << y_bits) for s in range(1 << b)]
        full = (1 << len(cases)) - 1
        init = {}
        for j, w in enumerate(regs["value"]):
            init[w] = sum(((y >> j) & 1) << n for n, (y, _) in enumerate(cases))
        for j, w in enumerate(regs["uniform"]):
            init[w] = sum(((s >> j) & 1) << n for n, (_, s) in enumerate(cases))
        want = sum(int(s < c * y) << n for n, (y, s) in enumerate(cases))
        ok = proof["unproved_clean_wires"] == 0 and proof["io_wires_differing"] == 0
        rng = random.Random(len(small))
        for draw in (lambda: rng.getrandbits(1), lambda: 0, lambda: 1):
            bits, sign, bad = M.lanes([tuple(r) for r in new.tolist()], qn, init, draw, full=full)
            ok &= (
                bits[regs["flag"]] == want and sign == 0 and bad == 0 and not any(bits[p.qubits :])
            )
            ok &= all(bits[w] == init.get(w, 0) for w in range(p.qubits) if w != regs["flag"])
        small.append(
            dict(args=args, cases=len(cases), ok=bool(ok), ccx=st["ccx"], ccx_mbu=st["ccx_mbu"])
        )
    p, regs = build_csa_selector(W, YB, COEF, B)
    g = np.asarray(rows(p), dtype=np.int32)
    io = list(regs["value"]) + list(regs["uniform"]) + [regs["flag"]]
    new, qn, st = M.transform(g, p.qubits, io)
    proof = M.static_check(new, qn, io, ref=(g, p.qubits))
    lanes = [M.lane_check(g, new, p.qubits, qn, io, s) for s in (11, 12)]
    assert (
        all(s["ok"] for s in small)
        and all(x["ok"] for x in lanes)
        and proof["unproved_clean_wires"] == 0
    )
    assert proof["io_wires_differing"] == 0, proof
    return (
        new,
        qn,
        dict(
            stats=st,
            static=proof,
            lanes=lanes,
            exhaustive_small=small,
            depth=int(leaf_toffoli_depth(g, p.qubits)),
            depth_mbu=int(M.depth(new.tolist(), qn)),
        ),
    )


def reflection(n_random):
    """The tree reflection with its CCX/CZ core rewritten (H and X layers outside the core are
    unchanged)."""
    ref, spec = make_tree_reflection(n_random)
    k = ref[:, 0]
    idx = np.nonzero((k == 3) | (k == 5))[0]
    lo, hi = idx[0], idx[-1] + 1
    core = ref[lo:hi]
    io = list(spec["random"]) + [spec["control"]]
    new_core, qn, st = M.transform(core, spec["qubits"], io)
    proof = M.static_check(new_core, qn, io, ref=(core, spec["qubits"]))
    checks = [M.lane_check(core, new_core, spec["qubits"], qn, io, s) for s in (21, 22)]
    assert all(c["ok"] for c in checks) and proof["unproved_clean_wires"] == 0
    assert proof["io_wires_differing"] == 0, proof
    full = np.concatenate([ref[:lo], new_core, ref[hi:]])
    return (
        full,
        qn,
        dict(
            stats=st,
            static=proof,
            lanes=checks,
            depth=int(C.toffoli_depth(ref, spec["qubits"])),
            depth_mbu=int(M.depth(full.tolist(), qn)),
        ),
    )


def main(step_dir, mbu_dir, out, cap=10_000_000):
    sys.set_int_max_str_digits(0)
    step_dir, mbu_dir, out, cap = (
        Path(step_dir).resolve(),
        Path(mbu_dir).resolve(),
        Path(out).resolve(),
        int(cap),
    )
    out.mkdir(parents=True, exist_ok=False)
    leaves = mbu_dir / "leaves"
    target = json.loads((step_dir / "target.json").read_text())
    source5 = json.loads((step_dir / "source.json").read_text())
    mapping = json.loads((step_dir / "replacements.json").read_text())
    base = json.loads((step_dir / "step5_assign.json").read_text())
    meta5 = {
        k: json.loads((step_dir / "leaves" / f"{k}.json").read_text())
        for k in source5["library_keys"]
    }
    meta6 = {k: json.loads((leaves / f"{k}.json").read_text()) for k in source5["library_keys"]}

    # 1. reproduce the step 5 financial and iterate with this file's own counting
    d5 = {
        k: int(
            leaf_toffoli_depth(
                np.load(step_dir / "leaves" / e["gate_file"]), e["resources"]["qubits"]
            )
        )
        for k, e in meta5.items()
    }
    sched5 = json.loads((step_dir / "schedule_capped.json").read_text())
    fin5 = financial(source5, sched5, d5, {k: e["resources"]["ccx"] for k, e in meta5.items()})
    assert fin5 == {k: base["financial"][k] for k in fin5}, (fin5, base["financial"])

    # 2. the rewritten library, re-batched
    d6 = {
        k: int(M.depth(np.load(leaves / e["gate_file"]).tolist(), e["resources"]["qubits"]))
        for k, e in meta6.items()
    }
    for k, e in meta6.items():
        st = e["oracle_cost_step6"]
        assert (
            st["depth_mbu"] == d6[k]
            and st["original_sha256"] == meta5[k]["sha256"]
            and e["key"] == k
        )
    source = dict(source5, library=str(leaves), library_workspace_relative=str(leaves))
    (out / "leaves").symlink_to(leaves)  # step4_replay reads <dir>/leaves
    for name, obj in (
        ("target.json", target),
        ("source.json", source),
        ("replacements.json", mapping),
    ):
        (out / name).write_text(
            json.dumps(obj) if name != "replacements.json" else json.dumps(obj, indent=1)
        )
    original = S5S.toffoli_depths
    S5S.toffoli_depths = lambda src: d6
    try:
        with fanout_validators(mapping, leaves) as V7:
            S5S.V7 = V7
            schedule, _ = S5S.make_schedule(target, source, cap, 0)
    finally:
        S5S.toffoli_depths = original
    (out / "schedule_capped.json").write_text(json.dumps(schedule))
    fin = financial(source, schedule, d6, {k: e["resources"]["ccx"] for k, e in meta6.items()})

    # 3. selector, reflection, iterate
    sel, sel_q, sel_rep = selector()
    n_rand = sum(nd["params"]["bits"] for nd in target["nodes"] if nd["op"] == "input") + B
    ref, ref_q, ref_rep = reflection(n_rand)
    sel_ccx = int((sel[:, 0] == 3).sum())
    ref_ccx = int((ref[:, 0] == 3).sum())
    it_depth = fin["toffoli_depth"] + 2 * sel_rep["depth_mbu"] + 1 + ref_rep["depth_mbu"]
    it_ccx = fin["ccx"] + 2 * sel_ccx + ref_ccx
    # the same composition on the step 5 parts must reproduce step 5
    it5_depth = base["financial"]["toffoli_depth"] + 2 * sel_rep["depth"] + 1 + ref_rep["depth"]
    it5_ccx = base["financial"]["ccx"] + 2 * sel_rep["stats"]["ccx"] + ref_rep["stats"]["ccx"]
    assert (it5_depth, it5_ccx) == (base["iterate"]["toffoli_depth"], base["iterate"]["ccx"]), (
        it5_depth,
        it5_ccx,
    )
    supply = 4 * it_ccx / 1e5
    tot = {
        f: sum(e["oracle_cost_step6"][f] for e in meta6.values())
        for f in ("ccx", "ccx_mbu", "mbu", "mbu_direct", "mbu_pool", "noop_ccx", "pool_peak")
    }
    res = dict(
        schema="oracle-cost-step6-mbu-v1",
        cap=cap,
        step5=str(step_dir),
        leaves=str(leaves),
        library_totals=tot,
        batches=len(schedule["groups"]),
        critical_path_forward=schedule["critical_path_forward_toffoli_depth"],
        logical_qubits=schedule["resources"]["logical_qubits"],
        step5_logical_qubits=base["logical_qubits"],
        financial=fin,
        financial_step5={k: base["financial"][k] for k in ("toffoli_depth", "ccx")},
        selector=sel_rep,
        reflection=ref_rep,
        iterate=dict(toffoli_depth=it_depth, ccx=it_ccx, t_count=7 * it_ccx),
        iterate_step5=dict(toffoli_depth=it5_depth, ccx=it5_ccx),
        supply_depth=supply,
        window_m_depth_only=window_m(it_depth),
        window_m=window_m(max(it_depth, supply)),
        window_m_step5=base["window_m"],
    )
    np.save(out / "selector_mbu.npy", sel)
    np.save(out / "reflection_mbu.npy", ref)
    (out / "step6_assemble.json").write_text(
        json.dumps(res, indent=1, sort_keys=True, default=int) + "\n"
    )
    print(
        json.dumps(
            {
                k: res[k]
                for k in (
                    "library_totals",
                    "batches",
                    "critical_path_forward",
                    "logical_qubits",
                    "step5_logical_qubits",
                    "financial",
                    "financial_step5",
                    "iterate",
                    "iterate_step5",
                    "supply_depth",
                    "window_m",
                    "window_m_depth_only",
                    "window_m_step5",
                )
            }
            | dict(
                sel_depth=(sel_rep["depth"], sel_rep["depth_mbu"]),
                ref_depth=(ref_rep["depth"], ref_rep["depth_mbu"]),
            ),
            indent=1,
            default=int,
        )
    )


if __name__ == "__main__":
    main(*sys.argv[1:])
