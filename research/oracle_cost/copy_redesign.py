"""Copies charged, redesign and regroup (branch oracle-cost, Dec 7): rebuild the binding leaves,
re-batch, price M.

Input: the cut-3-removed lever 1+2+4+5 build (step 5 plain leaves, step 6 measured-uncompute library
and assembly).
  1. Leaves: each add, sub, lt, mul, Wallace cmul, shift and lookup leaf of the build is first
  rebuilt with its
     original builder, and the rebuild must equal the stored step 5 gate list exactly (so the
     builder and its
     parameters are known). The copy_leaves builder then makes the new list on the same argument and
     output wires.
     Check, old against new, on lanes: random words (and, for lookups, every address at once) with
     dirty outputs;
     arguments and outputs equal, every private wire of both lists back to 0. Then the step 6
     measured-uncompute
     rewrite, its static proof and its lane check, exactly as step6_mbu.rewrite_library.
  2. Unlookup leaves (lever 2) rebuilt with the in-place decoder; unlookup's static proof and
  exhaustive lane proof.
  3. Batches: the step 5 critical-path batching (step5_schedule.make_schedule, same qubit cap, same
  validators),
     run with each pricing model's own leaf weights (forward + inverse depth). Every schedule is
     priced under every
     model with copy_charged's per-leaf schedules, batch argument fan-out and selector / reflection,
     and M follows
     from max(iterate depth, T supply depth) as before.
Writes a step-6-style directory per schedule (lever_replay reads it) and copy_redesign.json.
Run: python -m research.oracle_cost.copy_redesign <step5_dir> <step6_mbu_dir> <step6_asm_dir>
<unlookup_dir> <out_dir>
"""

import hashlib
import json
import random
import sys
import time
from pathlib import Path

import numpy as np

from research.controlled_source_completion.primitives import array_gates
from research.limitation_program_20261001.checkpoint_circuit import _native_cost
from research.oracle_cost import alias_leaf as AL  # noqa: N812
from research.oracle_cost import copy_leaves as CL  # noqa: N812
from research.oracle_cost import lowdepth_leaves as LD  # noqa: N812
from research.oracle_cost import step4_narrow as S4  # noqa: N812
from research.oracle_cost import step5_schedule as S5S  # noqa: N812
from research.oracle_cost import step6_mbu as M  # noqa: N812
from research.oracle_cost import unlookup as UL  # noqa: N812
from research.oracle_cost.copy_charged import MODES, all_modes, fanout_layers
from research.oracle_cost.lever_replay import CZC, MX
from research.oracle_cost.step2_reflection import make_tree_reflection
from research.oracle_cost.step5_assign import fanout_validators
from research.oracle_cost.step5_selector import COEF, B, W, YB, build_csa_selector

F = 40
SHOTS = 256


def plain(p):
    return np.asarray(array_gates(p), dtype=np.int32)


def builders(entry, target, stored):
    """(label, old gates, new gates, new qubits, new args, new outs) or None when the leaf is not
    redesigned."""
    op, contract = entry["op"], entry.get("input_contract") or {}
    if (entry.get("spec") or {}).get("lowering") in (
        "oracle-cost-topbit-lt-v1",
        "oracle-cost-allflags-v1",
        "oracle-cost-clip-v1",
    ):
        # tail_cuts leaves: built in place already (copy_leaves.build_prefix_lt_ip, AND tree)
        return None
    if op in ("add", "sub", "lt") and "signed_narrow_bits" in contract:
        w = contract["signed_narrow_bits"]
        if op == "lt":
            old, new = S4.build_narrow_lt(w), CL.build_narrow_lt_ip(w)
        else:
            old, new = S4.build_narrow_addsub(op, w), CL.build_narrow_addsub_ip(op, w)
        label = f"narrow-{op}-{w}"
    elif op == "mul":
        act = contract["signed_operand_bits"]
        old, new = LD.build_wallace_multiplier(W, F, act), CL.build_wallace_multiplier_ip(W, F, act)
        label = f"mul-wallace-{act[0]}x{act[1]}"
    elif op == "cmul":
        c = entry["params"]["c"]
        old = LD.build_wallace_constant_multiplier(W, F, c)
        if not np.array_equal(plain(old[0]), stored):
            return None  # the power-of-two shift cmul: CX only, nothing to redesign
        new, label = CL.build_wallace_constant_multiplier_ip(W, F, c), f"cmul-wallace-{c}"
    elif op == "shift":
        old, new, label = LD.build_fanout_shift(), CL.build_fanout_shift_ip(), "shift-fanout"
    elif op == "lookup":
        rows, col_bits = UL.lookup_table(target, entry)
        q = entry["params"]["bits"]
        chk = entry.get("oracle_cost_check")
        s_list = [chk["s_bits"]] if isinstance(chk, dict) and "s_bits" in chk else list(range(2, 9))
        for s in s_list:
            g_old = AL.build_select_swap_lookup(rows, q, s, tuple(col_bits))[0]
            if np.array_equal(g_old, stored):
                break
        else:
            raise AssertionError(
                f"lookup {entry['key']}: no select-swap build reproduces the stored leaf"
            )
        g_new, qn, args, outs, _ = CL.build_select_swap_lookup_ip(rows, q, s, tuple(col_bits))
        return (
            f"lookup-{entry['params']['table']}-q{q}-s{s}",
            g_old,
            g_new.astype(np.int32),
            int(qn),
            [list(map(int, a)) for a in args],
            [list(map(int, o)) for o in outs],
        )
    else:
        return None
    (po, _, _), (pn, args, outs) = old, new
    return (
        label,
        plain(po),
        plain(pn),
        int(pn.qubits),
        [list(map(int, a)) for a in args],
        [list(map(int, o)) for o in outs],
    )


def run_lanes(gates, qubits, init, full):
    st = [0] * qubits
    for w, v in init.items():
        st[w] = v
    for k, a, b, c in gates:
        if k == 1:
            st[a] ^= full
        elif k == 2:
            st[b] ^= st[a]
        elif k == 3:
            st[c] ^= st[a] & st[b]
        else:
            raise ValueError(k)
    return st


def equivalence(entry, g_old, q_old, g_new, q_new, seed):
    """Old and new plain lists on the same lanes: arguments and outputs equal, every private wire of
    both back to 0.
    Lookups: one lane per address (all 2^q at once), higher address bits random. Others: SHOTS
    random lanes, lane 0
    all zero, lane 1 all one, outputs dirty random."""
    rng = random.Random(seed)
    io = sorted({w for reg in entry["args"] + entry["outs"] for w in reg})
    if entry["op"] == "lookup":
        q = entry["params"]["bits"]
        lanes = 1 << q
        full = (1 << lanes) - 1
        init = {}
        index = np.arange(lanes)
        for t, w in enumerate(entry["args"][0]):
            if t < q:  # lane n holds address n: bit t of lane n is (n >> t) & 1
                bits = np.packbits(((index >> t) & 1).astype(np.uint8), bitorder="little")
                init[w] = int.from_bytes(bits.tobytes(), "little")
            else:
                init[w] = rng.getrandbits(lanes)
        for reg in entry["outs"]:
            for w in reg:
                init[w] = rng.getrandbits(lanes)
    else:
        lanes, full = SHOTS, (1 << SHOTS) - 1
        init = {w: (rng.getrandbits(lanes) & ~1) | 2 for w in io}
    a = run_lanes(g_old.tolist(), q_old, init, full)
    b = run_lanes(g_new.tolist(), q_new, init, full)
    ok_io = all(a[w] == b[w] for w in io)
    io_set = set(io)
    clean_old = not any(v for w, v in enumerate(a) if w not in io_set)
    clean_new = not any(v for w, v in enumerate(b) if w not in io_set)
    args_back = all(b[w] == init[w] for reg in entry["args"] for w in reg)
    return dict(
        lanes=lanes,
        io_equal=ok_io,
        old_private_clean=clean_old,
        new_private_clean=clean_new,
        args_restored=args_back,
        ok=ok_io and clean_old and clean_new and args_back,
    )


def mbu_leaf(entry, gates, qubits, dst, extra):
    """step6_mbu.rewrite_library for one leaf (same proofs, same resource fields)."""
    io = M.leaf_io(entry)
    new, qn, stats = M.transform(gates, qubits, io)
    proof = M.static_check(new, qn, io, ref=(gates, qubits))
    assert proof["mbu_proved"] == stats["mbu"] and proof["unproved_clean_wires"] == 0, (
        entry["key"],
        proof,
    )
    assert proof["io_wires_differing"] == 0, (entry["key"], proof)
    checks = [M.lane_check(gates, new, qubits, qn, io, 1000 * s + 7) for s in (1, 2)]
    assert all(c["ok"] for c in checks), (entry["key"], checks)
    np.save(dst / entry["gate_file"], new)
    r = dict(_native_cost(gates, qubits, False), qubits=int(qubits))
    r.update(
        qubits=qn,
        source_gates=len(new),
        x=int((new[:, 0] == 1).sum()),
        cx=int((new[:, 0] == 2).sum()),
        ccx=stats["ccx_mbu"],
        t_count=7 * stats["ccx_mbu"],
        clifford_cx=int((new[:, 0] == 2).sum()) + 6 * stats["ccx_mbu"],
        clifford_h=2 * stats["ccx_mbu"],
        mbu=stats["mbu"],
    )
    if stats["mbu"]:
        from research.controlled_source_completion.primitives import gate_resources

        _, td, cd = gate_resources(new[new[:, 0] != M.MBU], qn)
        r.update(
            t_depth=int(td),
            clifford_t_depth=int(cd),
            schedule="exact seven-T Toffoli; measured uncompute (kind 7, zero T); all-to-all ASAP",
        )
    plain_sha = hashlib.sha256(gates.tobytes()).hexdigest()
    out = dict(
        entry,
        resources=r,
        sha256=hashlib.sha256((dst / entry["gate_file"]).read_bytes()).hexdigest(),
        oracle_cost_step6=dict(stats, static=proof, lanes=checks, original_sha256=plain_sha),
        oracle_cost_copies=extra,
    )
    (dst / f"{entry['key']}.json").write_text(json.dumps(out))
    return out


def unlookup_leaf(entry, target, dst):
    rows, col_bits = UL.lookup_table(target, entry)
    with CL.unlookup_ip():
        gates, qn, info = UL.build_unlookup(entry, rows, col_bits)
    proof = M.static_check(gates, qn, info["io"], passthrough=(4, 5, 6, MX, CZC))
    assert proof["unproved_clean_wires"] == 0 and proof["mbu_proved"] == info["stats"]["mbu"], proof
    lanes_rep = [UL.lane_proof(gates, qn, info, entry, col_bits, s) for s in (31, 32)]
    assert all(x["ok"] for x in lanes_rep), lanes_rep
    assert qn <= entry["resources"]["qubits"], (entry["key"], qn, entry["resources"]["qubits"])
    k = entry["key"]
    np.save(dst / f"{k}.npy", gates)
    e = dict(
        key=k,
        forward_leaf=k,
        op="unlookup",
        params=entry["params"],
        args=entry["args"],
        outs=entry["outs"],
        col_bits=col_bits,
        qubits=int(qn),
        ccx=int((gates[:, 0] == 3).sum()),
        toffoli_depth=int(UL.depth(gates.tolist(), qn)),
        mbu=int((gates[:, 0] == M.MBU).sum()),
        mx=int((gates[:, 0] == MX).sum()),
        czc=int((gates[:, 0] == CZC).sum()),
        h=info["h"],
        l=info["l"],
        sha256=hashlib.sha256((dst / f"{k}.npy").read_bytes()).hexdigest(),
        static=proof,
        lanes=lanes_rep,
        decoder="copy_leaves.decoder_rows_ip (low child in place)",
    )
    (dst / f"{k}.json").write_text(json.dumps(e, default=int))
    return e, gates


def regroup(target, source, mapping, leaves, cap, weights, slack):
    original = S5S.toffoli_depths
    S5S.toffoli_depths = lambda src: weights
    try:
        with fanout_validators(mapping, leaves) as V7:
            S5S.V7 = V7
            schedule, _ = S5S.make_schedule(target, source, cap, slack)
    finally:
        S5S.toffoli_depths = original
    return schedule


def price(source, schedule, fwd, inv, fwd_ccx, inv_ccx, sel, ref, extra_ccx):
    calls = source["forward_calls"]
    fin = {m: 0 for m in MODES}
    fan = {m: 0 for m in MODES}
    ccx = 0
    for grp in schedule["groups"]:
        ks = [calls[i]["leaf"] for i in grp["call_indices"]]
        ccx += sum(fwd_ccx[k] + inv_ccx[k] for k in ks)
        for m in MODES:
            f = fanout_layers(grp["copy_rounds"], m)
            fan[m] += 2 * f
            fin[m] += max(fwd[k][m] for k in ks) + f + max(inv[k][m] for k in ks) + f
    it_ccx = ccx + extra_ccx
    supply = 4 * it_ccx / 1e5
    out = {}
    for m in MODES:
        it = fin[m] + 2 * sel[m] + 1 + ref[m]
        out[m] = dict(
            financial=fin[m],
            batch_fanout_layers=fan[m],
            selector=sel[m],
            reflection=ref[m],
            iterate=it,
            supply_depth=supply,
            d_eff=max(it, supply),
            m_step7=UL.m_step7(max(it, supply)),
            binds="supply" if supply > it else "depth",
        )
    return out, it_ccx


def main(s5_dir, mbu_dir, asm_dir, ul_dir, out):
    sys.set_int_max_str_digits(0)
    s5_dir, mbu_dir, asm_dir, ul_dir, out = (
        Path(x).resolve() for x in (s5_dir, mbu_dir, asm_dir, ul_dir, out)
    )
    out.mkdir(parents=True, exist_ok=False)
    lib, uld = out / "leaves", out / "unlookup"
    lib.mkdir()
    uld.mkdir()
    target = json.loads((s5_dir / "target.json").read_text())
    source6 = json.loads((asm_dir / "source.json").read_text())
    mapping = json.loads((asm_dir / "replacements.json").read_text())
    asm = json.loads((asm_dir / "step6_assemble.json").read_text())
    ul = json.loads((ul_dir / "unlookup.json").read_text())
    used = {c["leaf"] for c in source6["forward_calls"]}
    report = {}

    # 1. leaves
    for k in source6["library_keys"]:
        e5 = json.loads((s5_dir / "leaves" / f"{k}.json").read_text())
        stored = np.load(s5_dir / "leaves" / e5["gate_file"])
        b = builders(e5, target, stored) if k in used else None
        if b is None:
            continue
        label, g_old, g_new, q_new, args, outs = b
        assert np.array_equal(g_old, stored), (
            f"{k}: original builder does not reproduce the stored leaf"
        )
        assert args == e5["args"] and outs == e5["outs"], f"{k}: argument or output wires moved"
        t0 = time.time()
        eq = [equivalence(e5, g_old, e5["resources"]["qubits"], g_new, q_new, s) for s in (5, 6)]
        assert all(x["ok"] for x in eq), (k, eq)
        old6 = json.loads((mbu_dir / "leaves" / f"{k}.json").read_text())
        extra = dict(
            builder=label,
            old_plain_sha256=e5["sha256"],
            equivalence=eq,
            old_plain=dict(
                gates=len(g_old),
                ccx=int((g_old[:, 0] == 3).sum()),
                qubits=e5["resources"]["qubits"],
            ),
            new_plain=dict(gates=len(g_new), ccx=int((g_new[:, 0] == 3).sum()), qubits=q_new),
            old_mbu=dict(ccx=old6["resources"]["ccx"], qubits=old6["resources"]["qubits"]),
        )
        e = mbu_leaf(e5, g_new, q_new, lib, extra)
        report[k] = dict(
            op=e5["op"],
            builder=label,
            seconds=round(time.time() - t0, 1),
            ccx_mbu=(old6["resources"]["ccx"], e["resources"]["ccx"]),
            qubits=(old6["resources"]["qubits"], e["resources"]["qubits"]),
            plain_ccx=(extra["old_plain"]["ccx"], extra["new_plain"]["ccx"]),
        )
        print(json.dumps({k: report[k]}), flush=True)
    for f in sorted(
        (mbu_dir / "leaves").iterdir()
    ):  # every other file of the step 6 library, unchanged
        if not (lib / f.name).exists():
            (lib / f.name).symlink_to(f)
    meta = {k: json.loads((lib / f"{k}.json").read_text()) for k in source6["library_keys"]}

    # 2. unlookup leaves
    ul_gates = {}
    for k in ul["unlookup_leaves"]:
        e, g = unlookup_leaf(meta[k], target, uld)
        ul_gates[k] = (e, g)
        old = json.loads((ul_dir / "unlookup" / f"{k}.json").read_text())
        report[f"unlookup-{k}"] = dict(
            ccx=(old["ccx"], e["ccx"]),
            qubits=(old["qubits"], e["qubits"]),
            depth_v4=(old["toffoli_depth"], e["toffoli_depth"]),
        )
        print(json.dumps({f"unlookup-{k}": report[f"unlookup-{k}"]}), flush=True)

    # 3. per-leaf depths under every model
    fwd, inv, per_leaf = {}, {}, {}
    for k, e in meta.items():
        g = np.load(lib / e["gate_file"]).tolist()
        d, (cp, er, no) = all_modes(
            g, e["resources"]["qubits"], sorted({w for r in e["args"] for w in r})
        )
        fwd[k] = d
        per_leaf[k] = dict(
            op=e["op"], depth=d, copies=cp, erases=er, noop=no, redesigned=k in report
        )
    inv = dict(fwd)
    for k, (e, g) in ul_gates.items():
        d, (cp, er, no) = all_modes(
            g.tolist(), e["qubits"], sorted({w for r in e["args"] + e["outs"] for w in r})
        )
        inv[k] = d
        per_leaf[k].update(unlookup_depth=d, unlookup_copies=cp)
    fwd_ccx = {k: int(e["resources"]["ccx"]) for k, e in meta.items()}
    inv_ccx = dict(fwd_ccx)
    inv_ccx.update({k: e["ccx"] for k, (e, _) in ul_gates.items()})

    p, regs = build_csa_selector(W, YB, COEF, B)
    sel_g = np.load(asm_dir / "selector_mbu.npy").tolist()
    sel_q = max(p.qubits, max(max(r[1:]) for r in sel_g) + 1)
    sel, _ = all_modes(
        sel_g, sel_q, sorted(set(regs["value"]) | set(regs["uniform"]) | {regs["flag"]})
    )
    n_rand = sum(nd["params"]["bits"] for nd in target["nodes"] if nd["op"] == "input") + B
    _, spec = make_tree_reflection(n_rand)
    ref_g = np.load(asm_dir / "reflection_mbu.npy").tolist()
    ref_q = max(spec["qubits"], max(max(r[1:]) for r in ref_g) + 1)
    ref, _ = all_modes(ref_g, ref_q, sorted(set(spec["random"]) | {spec["control"]}))
    assert (sel["v4"], ref["v4"]) == (asm["selector"]["depth_mbu"], asm["reflection"]["depth_mbu"])
    extra_ccx = ul["selector_reflection"]["ccx"]

    # 4. schedules: the old batches re-packed are not possible (qubit counts moved), so every
    # schedule is a fresh
    # critical-path batching; weights = forward + inverse depth under one model
    source = dict(source6, library=str(lib), library_workspace_relative=str(lib))
    cap = asm["cap"]
    schedules = {}
    for wm in ("v4", "multi", "tree"):
        for slack in (0, 2):
            weights = {k: fwd[k][wm] + inv[k][wm] for k in meta}
            sch = regroup(target, source, mapping, lib, cap, weights, slack)
            priced, it_ccx = price(source, sch, fwd, inv, fwd_ccx, inv_ccx, sel, ref, extra_ccx)
            name = f"w{wm}_s{slack}"
            schedules[name] = (sch, priced)
            print(
                json.dumps(
                    dict(
                        schedule=name,
                        batches=len(sch["groups"]),
                        logical_qubits=sch["resources"]["logical_qubits"],
                        ccx=it_ccx,
                        m={m: round(v["m_step7"], 3) for m, v in priced.items()},
                        iterate={m: v["iterate"] for m, v in priced.items()},
                    )
                ),
                flush=True,
            )
    best = {m: min(schedules, key=lambda n: schedules[n][1][m]["m_step7"]) for m in MODES}
    for name in set(best.values()):
        d = out / f"step_{name}"
        d.mkdir()
        (d / "leaves").symlink_to(lib)
        (d / "target.json").write_text(json.dumps(target))
        (d / "source.json").write_text(json.dumps(source))
        (d / "replacements.json").write_text(json.dumps(mapping, indent=1))
        (d / "schedule_capped.json").write_text(json.dumps(schedules[name][0]))
    res = dict(
        schema="oracle-cost-copy-redesign-v1",
        s5=str(s5_dir),
        mbu=str(mbu_dir),
        asm=str(asm_dir),
        unlookup=str(ul_dir),
        cap=cap,
        leaves_redesigned=report,
        schedules={
            n: dict(
                batches=len(s["groups"]),
                logical_qubits=s["resources"]["logical_qubits"],
                by_model=p,
            )
            for n, (s, p) in schedules.items()
        },
        best_schedule_per_model=best,
        best={m: dict(schedule=best[m], **schedules[best[m]][1][m]) for m in MODES},
        leaves=per_leaf,
    )
    (out / "copy_redesign.json").write_text(
        json.dumps(res, indent=1, sort_keys=True, default=int) + "\n"
    )
    print(json.dumps(res["best"], indent=1, default=int))


if __name__ == "__main__":
    main(*sys.argv[1:])
