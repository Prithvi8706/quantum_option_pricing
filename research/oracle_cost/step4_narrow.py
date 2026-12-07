"""Step 4, narrow words (branch oracle-cost): range-proved narrow add/sub/lt and multipliers on a
spliced source.

The B8x52 graph keeps 72-bit words (40 fraction bits). Many values in it provably fit a much
narrower signed
width: every exponential's remainder, table words and products, and most sums and comparisons. On
such a value
the high native bits are copies of its sign bit, so an adder or comparator only needs its low w
bits:

  * narrow add/sub (w bits): the Brent-Kung prefix adder of carry_lookahead.build_carry_lookahead on
    the low
    w bits; every output bit at or above w - 1 receives the XOR that output bit w - 1 receives,
    which is the
    sign extension of the w-bit result. Exact under the contract that both operands and the result
    lie in
    the signed w-bit interval;
  * narrow lt (w bits): lowdepth_leaves.build_prefix_lt on the low w bits (sign bit w - 1). Exact
    under the
    contract that both operands lie in the signed w-bit interval;
  * range multipliers: the archived signed range multiplier (range_multiplier, proved operand
    widths) at the
    widths this graph proves, replaced by the step-2 Wallace lowering of the same map.

Every narrow leaf carries input_contract {"signed_narrow_bits": w}. validate_narrow binds that
promise to the
graph: interval_bounds.bound_graph (the same bounds that prove the archived range multipliers) must
place each
operand, and for add/sub the result, inside the signed w-bit interval, or the compile stops. The
range
multipliers go through the archived validator (prove_range_input.validate_range_entry) unchanged.
Each new leaf is checked exact on sampled in-contract words (edges included) with dirty outputs,
clean scratch
and literal inverse; each Wallace multiplier is also checked against the archived range multiplier's
gates.
Run: python -m research.oracle_cost.step4_narrow <step_dir> <out> <cap> [n_check]
"""

import contextlib
import hashlib
import json
import random
import shutil
import sys
from collections import Counter
from pathlib import Path

import numpy as np

from research.claim_debts_20261022.c11 import iterate_compile as C  # noqa: N812
from research.controlled_source_completion.carry_lookahead import prefix_pairs
from research.controlled_source_completion.primitives import array_gates, run_gates
from research.controlled_source_completion.range_multiplier import build_range_multiplier
from research.controlled_source_completion.range_multiplier import leaf_spec as range_leaf_spec
from research.journal_sprint.reversible_fixed_point import Program
from research.limitation_program_20261001.checkpoint_circuit import _native_cost
from research.limitation_program_20261001.constant_library import canonical
from research.oracle_cost.csum_ext import bound_graph  # csum-aware; interval_bounds.py stays pinned
from research.limitation_program_20261001.prove_range_input import (
    INTEGRATION_LOWERING,
    signed_interval_bits,
)
from research.oracle_cost import lowdepth_leaves as LD  # noqa: N812
from research.oracle_cost.ledger import leaf_toffoli_depth
from research.oracle_cost.step2_integrate import C11_OUT, window_m
from research.oracle_cost.step3_splice import validators

W, F = 72, 40
MASK = (1 << W) - 1
LOWERING = "oracle-cost-narrow-signed-v1"
CLASSES = (24, 32, 40, 48, 56, 64)  # a call takes the smallest class at least its proved width
NARROW_OPS = ("add", "sub", "lt")


def signed(v, bits=W):
    v &= (1 << bits) - 1
    return v - (1 << bits) if v >> (bits - 1) else v


# ---------------------------------------------------------------- builders


def build_narrow_addsub(op, w):
    """|a,b,z> -> |a,b,z XOR sext_w((a +/- b) mod 2^w)> on 72-wire registers, low w bits used."""
    assert op in ("add", "sub") and 2 <= w < W
    program = Program(compact=True)
    a, b = program.register(W), program.register(W)
    out = program.register(W)
    propagate = program.register(w)
    generate = program.register(w - 1)
    second = program.register(w) if op == "sub" else b[:w]
    start = len(program.gates)
    if op == "sub":
        for source, target in zip(b[:w], second):
            program.gate(target)
            program.gate(source, target)
    for index in range(w):
        program.gate(a[index], propagate[index])
        program.gate(second[index], propagate[index])
        if index < w - 1:
            program.gate(a[index], second[index], generate[index])
    prefixes = prefix_pairs(program, list(zip(generate, propagate[: w - 1])), "brent-kung")
    end = len(program.gates)
    for position in range(W):
        index = min(position, w - 1)  # bits >= w - 1 all take the sign bit of the w-bit result
        target = out[position]
        program.gate(propagate[index], target)
        if index:
            carry_generate, carry_propagate = prefixes[index - 1]
            program.gate(carry_generate, target)
            if op == "sub":
                program.gate(carry_propagate, target)  # c0 = 1, hence c_i = G XOR P
        elif op == "sub":
            program.gate(target)
    program.undo(start, end)
    return program, [a, b], [out]


def build_narrow_lt(w):
    """out[0] ^= signed_w(a) < signed_w(b) on 72-wire registers, low w bits used."""
    inner, (ia, ib), (io,) = LD.build_prefix_lt(w)
    program = Program(compact=True)
    a, b, out = (program.register(W) for _ in range(3))
    remap = {}
    for src, dst in zip(list(ia) + list(ib) + list(io), list(a[:w]) + list(b[:w]) + list(out[:w])):
        remap[src] = dst
    extra = inner.qubits - 3 * w
    scratch = program.register(extra) if extra else []
    rest = [q for q in range(inner.qubits) if q not in remap]
    assert len(rest) == extra
    remap.update(zip(rest, scratch))
    for g in inner.gates:
        program.gate(*[remap[q] for q in g])
    return program, [a, b], [out]


# ---------------------------------------------------------------- spec, key, validator


def narrow_spec(op, w):
    return dict(
        op=op,
        width=W,
        fraction_bits=F,
        params={},
        lowering=LOWERING,
        prefix="brent-kung",
        input_contract={"signed_narrow_bits": w},
        domain="operands"
        + (" and result" if op != "lt" else "")
        + f" in the signed {w}-bit interval",
        rule="low-w prefix network; native bits at or above w - 1 take the w-bit result's sign",
    )


def spec_key(spec):
    return hashlib.sha256(canonical(spec).encode()).hexdigest()[:20]


def proved_bits(node, bounds):
    vals = list(node["args"]) + ([] if node["op"] == "lt" else list(node["out"]))
    return max(signed_interval_bits(*bounds[v], W) for v in vals)


def is_narrow_entry(entry):
    contract, spec = entry.get("input_contract"), entry.get("spec")
    return (isinstance(contract, dict) and "signed_narrow_bits" in contract) or (
        isinstance(spec, dict) and spec.get("lowering") == LOWERING
    )


def validate_narrow(node, entry, bounds):
    contract = entry.get("input_contract")
    if not isinstance(contract, dict) or set(contract) != {"signed_narrow_bits"}:
        raise ValueError("unsupported narrow contract")
    w = contract["signed_narrow_bits"]
    if (
        type(w) is not int
        or not 2 <= w < W
        or entry.get("op") not in NARROW_OPS
        or entry["op"] != node["op"]
    ):
        raise ValueError("invalid narrow leaf")
    expected = narrow_spec(entry["op"], w)
    if canonical(entry.get("spec")) != canonical(expected) or entry.get("key") != spec_key(
        expected
    ):
        raise ValueError("narrow leaf specification/key mismatch")
    need = proved_bits(node, bounds)
    if need > w:
        raise ValueError(f"narrow contract not proved: needs {need} > {w} bits")
    return need


@contextlib.contextmanager
def narrow_validators(mapping, leaf_dir):
    """validators() plus the narrow promise: every narrow call is proved on bound_graph before
    storage runs;
    the storage checks then run with the contract field set aside (their structural checks are
    unchanged)."""
    with validators(mapping, leaf_dir) as V7:
        original = V7._storage

        def storage(target, source, metadata):
            bounds, _ = bound_graph(target)
            nodes = [n for n in target["nodes"] if n["op"] != "input"]
            narrow = {
                k
                for k, e in metadata.items()
                if is_narrow_entry(e)
                and (e.get("spec") or {}).get("lowering") != "oracle-cost-topbit-lt-v1"
            }  # proved below
            from research.oracle_cost import (
                carry_save as CS,  # noqa: N812
            )  # carry-save sums carry their own width promise

            csum = {k for k, e in metadata.items() if CS.is_csum_entry(e)}
            proved = 0
            for node, call in zip(nodes, source["forward_calls"]):
                if call["leaf"] in narrow:
                    validate_narrow(node, metadata[call["leaf"]], bounds)
                    proved += 1
                elif call["leaf"] in csum:
                    CS.validate_csum(node, metadata[call["leaf"]], bounds)
                    proved += 1
            from research.oracle_cost import (
                tail_cuts as TC,  # noqa: N812
            )  # top-bit comparators and the barrier AND (Dec 7)

            values = TC.const_values(target)
            topbit = {k for k, e in metadata.items() if TC.is_topbit_entry(e)}
            allflags = {k for k, e in metadata.items() if TC.is_allflags_entry(e)}
            clip = {k for k, e in metadata.items() if TC.is_clip_entry(e)}
            for node, call in zip(nodes, source["forward_calls"]):
                if call["leaf"] in topbit:
                    TC.validate_topbit(node, metadata[call["leaf"]], bounds, values)
                    proved += 1
                elif call["leaf"] in allflags:
                    TC.validate_allflags(node, metadata[call["leaf"]], bounds)
                    proved += 1
                elif call["leaf"] in clip:
                    TC.validate_clip(node, metadata[call["leaf"]], bounds)
                    proved += 1
            narrow |= csum | topbit | allflags | clip
            stripped = {
                k: ({x: y for x, y in e.items() if x != "input_contract"} if k in narrow else e)
                for k, e in metadata.items()
            }
            from research.oracle_cost import (
                csum_ext,
            )  # storage reads bounds and masks through the extended ops

            with csum_ext.patched():
                res = original(target, source, stripped)
            res["narrow_calls_proved"] = proved
            return res

        V7._storage = storage
        try:
            yield V7
        finally:
            V7._storage = original


# ---------------------------------------------------------------- exactness checks


def _run(gates, qubits, args, outs, words, init):
    bits = np.zeros(qubits, np.uint8)
    for reg, v in zip(args, words):
        for j, q in enumerate(reg):
            bits[q] = (v >> j) & 1
    for j, q in enumerate(outs[0]):
        bits[q] = (init >> j) & 1
    start = bits.copy()
    run_gates(gates, bits, False)
    got_args = [sum(int(bits[q]) << j for j, q in enumerate(reg)) for reg in args]
    got = sum(int(bits[q]) << j for j, q in enumerate(outs[0]))
    occupied = {q for reg in list(args) + list(outs) for q in reg}
    dirty = bool(any(bits[q] for q in range(qubits) if q not in occupied))
    run_gates(gates, bits, True)
    return got_args, got, dirty, bool(np.array_equal(bits, start))


def _in_range(v, w):
    return -(1 << (w - 1)) <= v < 1 << (w - 1)


def narrow_words(op, w, r, n):
    lo, hi = -(1 << (w - 1)), (1 << (w - 1)) - 1
    pool = [0, 1, -1, lo, hi, lo // 2, hi // 2, hi // 2 + 1, lo + 1, hi - 1]
    rows = [(x, y) for x in pool for y in pool]
    rows += [(r.randint(lo, hi), r.randint(lo, hi)) for _ in range(n)]
    rows += [
        (r.randint(lo, hi) >> r.randrange(w), r.randint(lo, hi) >> r.randrange(w)) for _ in range(n)
    ]
    out = []
    for x, y in rows:
        res = x + y if op == "add" else x - y
        if op == "lt" or _in_range(res, w):
            out.append((x & MASK, y & MASK))
    return out


def check_narrow(op, w, n, seed):
    p, args, outs = build_narrow_lt(w) if op == "lt" else build_narrow_addsub(op, w)
    gates = array_gates(p)
    r = random.Random(seed)
    rows = narrow_words(op, w, r, n)
    for i, (x, y) in enumerate(rows):
        init = [0, MASK, r.getrandbits(W)][i % 3]
        sx, sy = signed(x), signed(y)
        want = int(sx < sy) if op == "lt" else ((sx + sy) if op == "add" else (sx - sy)) & MASK
        got_args, got, dirty, back = _run(gates, p.qubits, args, outs, (x, y), init)
        if got != init ^ want or got_args != [x, y] or dirty or not back:
            return dict(
                ok=False, op=op, w=w, words=[x, y], init=init, got=got, want=init ^ want
            ), None
    return dict(
        ok=True,
        op=op,
        w=w,
        cases=len(rows),
        qubits=p.qubits,
        ccx=int((gates[:, 0] == 3).sum()),
        toffoli_depth=leaf_toffoli_depth(gates, p.qubits),
        gate_sha256=hashlib.sha256(gates.tobytes()).hexdigest(),
    ), (p, args, outs, gates)


def check_range_wallace(left, right, n, seed):
    """Wallace range multiplier vs the archived range multiplier lowering and the reference, in
    contract."""
    new, nargs, nouts = LD.build_wallace_multiplier(W, F, [left, right])
    old, oargs, oouts = build_range_multiplier(W, F, left, right)
    ng, og = array_gates(new), array_gates(old)
    r = random.Random(seed)
    pool_l = [0, 1, -1, -(1 << (left - 1)), (1 << (left - 1)) - 1]
    pool_r = [0, 1, -1, -(1 << (right - 1)), (1 << (right - 1)) - 1]
    rows = [(x, y) for x in pool_l for y in pool_r]
    rows += [
        (signed(r.getrandbits(left), left), signed(r.getrandbits(right), right)) for _ in range(n)
    ]
    for i, (x, y) in enumerate(rows):
        init = [0, MASK, r.getrandbits(W)][i % 3]
        words = (x & MASK, y & MASK)
        want = init ^ ((x * y) // (1 << F) & MASK)
        a1, g1, d1, b1 = _run(ng, new.qubits, nargs, nouts, words, init)
        a0, g0, d0, b0 = _run(og, old.qubits, oargs, oouts, words, init)
        if (g1, a1) != (g0, a0) or g1 != want or d1 or d0 or not b1 or not b0:
            return dict(ok=False, bits=[left, right], words=list(words), init=init), None
    return dict(
        ok=True,
        bits=[left, right],
        cases=len(rows),
        qubits=new.qubits,
        ccx=int((ng[:, 0] == 3).sum()),
        toffoli_depth=leaf_toffoli_depth(ng, new.qubits),
        old_qubits=old.qubits,
        old_ccx=int((og[:, 0] == 3).sum()),
        old_toffoli_depth=leaf_toffoli_depth(og, old.qubits),
        gate_sha256=hashlib.sha256(ng.tobytes()).hexdigest(),
    ), (new, nargs, nouts, ng, old, oargs, oouts, og)


# ---------------------------------------------------------------- leaf files


def _save(leaves, key, op, params, program, args, outs, gates, **extra):
    np.save(leaves / f"{key}.npy", gates)
    cost = _native_cost(gates, program.qubits, False)
    entry = dict(
        key=key,
        op=op,
        params=params,
        args=[list(map(int, a)) for a in args],
        outs=[list(map(int, o)) for o in outs],
        resources=dict(cost, qubits=int(program.qubits)),
        gate_file=f"{key}.npy",
        sha256=hashlib.sha256((leaves / f"{key}.npy").read_bytes()).hexdigest(),
        table_bits=0,
        **extra,
    )
    (leaves / f"{key}.json").write_text(json.dumps(entry))
    return entry


def main(step_dir, out, cap, n_check=300):
    sys.set_int_max_str_digits(0)
    cap, n_check = int(cap), int(n_check)
    step_dir, out = Path(step_dir).resolve(), Path(out).resolve()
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
    checks, built, swaps, widths = {}, {}, Counter(), Counter()

    def narrow_leaf(op, w):
        if (op, w) not in built:
            rep, objs = check_narrow(op, w, n_check, 1000 * NARROW_OPS.index(op) + w)
            assert rep["ok"], rep
            p, args, outs, gates = objs
            spec = narrow_spec(op, w)
            key = spec_key(spec)
            _save(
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

    def range_leaf(left, right):
        if ("mul", left, right) not in built:
            rep, objs = check_range_wallace(left, right, n_check, left * 100 + right)
            assert rep["ok"], rep
            new, nargs, nouts, ng, old, oargs, oouts, og = objs
            old_spec = dict(
                range_leaf_spec(W, F, left, right), integration_lowering=INTEGRATION_LOWERING
            )
            old_key = spec_key(old_spec)
            _save(
                leaves,
                old_key,
                "mul",
                {},
                old,
                oargs,
                oouts,
                og,
                spec=old_spec,
                input_contract=old_spec["input_contract"],
            )
            spec = dict(
                old_spec,
                oracle_cost_lowering=LD.LOWERING,
                oracle_cost_label=f"mul-wallace-{(left, right)}",
                replaces=old_key,
            )
            key = spec_key(spec)
            _save(
                leaves,
                key,
                "mul",
                {},
                new,
                nargs,
                nouts,
                ng,
                spec=spec,
                input_contract=old_spec["input_contract"],
                oracle_cost_check=rep,
            )
            mapping[key] = old_key
            checks[f"mul{left}x{right}"] = rep
            built["mul", left, right] = (key, rep["toffoli_depth"])
        return built["mul", left, right]

    for node, call in zip(nodes, calls):
        old = call["leaf"]
        if node["op"] in NARROW_OPS:
            need = proved_bits(node, bounds)
            w = next((c for c in CLASSES if c >= need), None)
            if w is None:
                continue
            key, depth = narrow_leaf(node["op"], w)
        elif node["op"] == "mul" and "signed_operand_bits" in meta[old].get("input_contract", {}):
            have = meta[old]["input_contract"]["signed_operand_bits"]
            need = [signed_interval_bits(*bounds[v], W) for v in node["args"]]
            if need == have or any(x > y for x, y in zip(need, have)):
                continue
            key, depth = range_leaf(*need)
        else:
            continue
        if depth < depth_of[old]:
            call["leaf"] = key
            swaps[(node["op"], meta[old]["key"][:8], key[:8])] += 1
            widths[(node["op"], depth)] += 1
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
    (out / "narrow_checks.json").write_text(json.dumps(checks, indent=1))
    print(
        json.dumps(dict(swaps={str(k): v for k, v in swaps.items()}, checks=checks), indent=1),
        flush=True,
    )
    with narrow_validators(mapping, leaves) as V7:
        schedule = V7.make_compact_schedule(target, new_source, cap)
    (out / "schedule_capped.json").write_text(json.dumps(schedule))
    from research.oracle_cost.step2_reflection import make_tree_reflection

    C.make_reflection = make_tree_reflection
    fin, _, tof = C.financial(new_source, target, schedule)
    rand = sum(n["params"]["bits"] for n in target["nodes"] if n["op"] == "input")
    u2 = json.loads((C11_OUT / "u2_selector_gates.json").read_text())
    it, _ = C.compose(fin, np.asarray(u2["gates"], dtype=np.int32), u2["qubits"], rand + 53)
    supply = 4 * it["ccx"] / 1e5
    res = dict(
        schema="oracle-cost-step4-narrow-v1",
        cap=cap,
        classes=CLASSES,
        swaps={str(k): v for k, v in swaps.items()},
        checks=checks,
        batches=len(schedule["groups"]),
        schedule_resources=schedule["resources"],
        financial=fin,
        iterate=it,
        window_m_depth_only=window_m(it["toffoli_depth"]),
        supply_depth=supply,
        window_m=window_m(max(it["toffoli_depth"], supply)),
        leaf_toffoli_depth=tof,
        base=str(step_dir),
        step4=target.get("oracle_cost_step4", {}).get("idea"),
    )
    (out / "step4_narrow.json").write_text(json.dumps(res, indent=1, sort_keys=True, default=int))
    print(
        json.dumps(
            dict(
                cap=cap,
                fin_tof=fin["toffoli_depth"],
                it_tof=it["toffoli_depth"],
                it_t=it["t_count"],
                it_ccx=it["ccx"],
                supply=supply,
                qubits=schedule["resources"]["logical_qubits"],
                batches=len(schedule["groups"]),
                window_m=res["window_m"],
                m_depth_only=res["window_m_depth_only"],
            ),
            indent=1,
            default=int,
        )
    )


if __name__ == "__main__":
    main(*sys.argv[1:])
