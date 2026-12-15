"""Step 3c (branch oracle-cost): splice the alias loader into a step-2 compiled oracle and recount
the iterate.

Input: a step-2 directory (target, source, leaves, replacements.json) and an alias_law directory.
  1. The 468 normal words are the arguments of the correlation cmuls (common and idiosyncratic
  coefficients).
     Every node that only feeds them (the Box-Muller graph, back to its uniform inputs) is removed.
  2. Per normal, new nodes: inputs idx (q bits), coin (p bits), fine (40 - h_exp bits);
     (keep, own, alias) = lookup(idx); flag = lt(coin, keep); bin = select(flag, own, alias);
     Z = (bits(bin) << fine_bits) + fine + const(-RANGE). The last add writes the old normal's SSA
     value, so
     every downstream node, call and leaf is unchanged.
  3. Leaves: the checked select-swap lookup (gate hash must match the check file), the step-2 prefix
  lt, fanout
     select and CLA add leaves already in the library, and library-built bits/const leaves.
  4. SSA values are renumbered; make_compact_schedule at the cap runs every compiler invocation
  check (range,
     contract and lookup-table binding); then C11 financial() and compose() with the tree
     reflection.
Run: python -m research.oracle_cost.step3_splice <step2_dir> <alias_law_dir> <check.json> <out_dir>
<cap>
"""

import contextlib
import hashlib
import json
import shutil
import sys
from collections import defaultdict
from fractions import Fraction
from pathlib import Path

import numpy as np

from research.claim_debts_20261022.c11 import iterate_compile as C  # noqa: N812
from research.controlled_source_completion.primitives import Library
from research.limitation_program_20261001.checkpoint_circuit import _native_cost
from research.oracle_cost.alias_leaf import LOWERING, build_select_swap_lookup
from research.oracle_cost.step2_integrate import C11_OUT, window_m
from research.oracle_cost.step2_swap import patched_validators

CORRELATION = (28930064714, 35431948387)  # common, idiosyncratic literals (B8x52)
TABLE = "alias"
OLD = dict(add="e82b3b95aeec6ad90fab", lt="e00bb3b9ef11d4232104", select="7cc2451f189dd5717985")


def spec_key(spec):
    return hashlib.sha256(
        json.dumps(spec, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()[:20]


@contextlib.contextmanager
def validators(mapping, leaf_dir):
    with patched_validators(mapping, leaf_dir) as V7:
        V7.LOOKUP_LOWERING = (
            LOWERING  # the only lookup left in the spliced target is the alias table
        )
        yield V7


def main(step_dir, law_dir, check_file, out, cap, s_bits=6):
    sys.set_int_max_str_digits(0)
    cap, s_bits = int(cap), int(s_bits)
    step_dir, law_dir, out = Path(step_dir).resolve(), Path(law_dir).resolve(), Path(out).resolve()
    out.mkdir(parents=True, exist_ok=False)
    law = json.loads((law_dir / "alias_law.json").read_text())
    table = json.loads((law_dir / "alias_table.json").read_text())
    check = json.loads(Path(check_file).read_text())
    assert (
        check["ok"] and check["table_sha256"] == law["table_sha256"] and check["s_bits"] == s_bits
    )
    q, p = law["loader"]["q_bits"], law["loader"]["p_bits"]
    fine_bits = law["loader"]["fine_bits"]
    offset = -int(Fraction(law["loader"]["range"]) * (1 << 40))
    target = json.loads((step_dir / "target.json").read_text())
    source = json.loads((step_dir / "source.json").read_text())
    mapping = json.loads((step_dir / "replacements.json").read_text())
    nodes = target["nodes"]
    calls = iter(source["forward_calls"])
    call_of = {}
    for i, n in enumerate(nodes):
        if n["op"] != "input":
            call_of[i] = next(calls)
    producer = {v: i for i, n in enumerate(nodes) for v in n["out"]}
    consumers = defaultdict(set)
    for i, n in enumerate(nodes):
        for a in n["args"]:
            consumers[a].add(i)
    corr = [i for i, n in enumerate(nodes) if n["op"] == "cmul" and n["params"]["c"] in CORRELATION]
    normals = [nodes[i]["args"][0] for i in corr]
    assert len(corr) == 468 and len(set(normals)) == 468, (len(corr), len(set(normals)))
    # ancestor closure of the normal words
    removed, stack = set(), [producer[v] for v in normals]
    while stack:
        i = stack.pop()
        if i in removed:
            continue
        removed.add(i)
        stack.extend(producer[a] for a in nodes[i]["args"])
    keep_shared = {
        i
        for i in removed
        if any(c not in removed and c not in corr for v in nodes[i]["out"] for c in consumers[v])
    }
    assert all(nodes[i]["op"] == "const" for i in keep_shared), (
        "a non-constant Box-Muller node feeds downstream"
    )
    assert not any(c not in removed for v in normals for c in consumers[v] if c not in corr)
    removed -= keep_shared
    removed_ops = defaultdict(int)
    for i in removed:
        removed_ops[nodes[i]["op"]] += 1
    # leaves
    shutil.copytree(step_dir / "leaves", out / "leaves")
    lib = Library(out / "leaves", 72, 40, {})
    used_keys = {c["leaf"] for c in source["forward_calls"]}
    new_key = {}
    for op, old in OLD.items():
        cands = [k for k, v in mapping.items() if v == old and k in used_keys]
        assert len(cands) == 1, (op, cands)
        new_key[op] = cands[0]
    gates, qubits, args, outs, _ = build_select_swap_lookup(table, q, s_bits, (p, q, q))
    assert hashlib.sha256(gates.tobytes()).hexdigest() == check["gate_sha256"], (
        "not the checked lookup gates"
    )
    params = dict(table=TABLE, bits=q)
    spec = dict(
        op="lookup", width=72, fraction_bits=40, params=params, table=table, lowering=LOWERING
    )
    lk = spec_key(spec)
    np.save(out / "leaves" / f"{lk}.npy", gates)
    cost = _native_cost(gates, qubits, False)
    entry = dict(
        key=lk,
        op="lookup",
        params=params,
        args=[a.tolist() for a in args],
        outs=[o.tolist() for o in outs],
        resources=dict(cost, qubits=int(qubits)),
        gate_file=f"{lk}.npy",
        sha256=hashlib.sha256((out / "leaves" / f"{lk}.npy").read_bytes()).hexdigest(),
        table_bits=len(table) * 3 * 72,
        oracle_cost_lowering=LOWERING,
        oracle_cost_check=dict(table_sha256=law["table_sha256"], gate_sha256=check["gate_sha256"]),
    )
    (out / "leaves" / f"{lk}.json").write_text(json.dumps(entry))
    # new graph: alias nodes first (placeholder value names), then every kept node in order
    new_nodes, new_calls = [], []

    def emit(op, args_, params_, outs_, leaf):
        node = dict(op=op, args=list(args_), params=params_, out=list(outs_))
        new_nodes.append(node)
        if op != "input":
            new_calls.append(dict(leaf=leaf, args=list(args_), out=list(outs_)))

    const_node = dict(op="const", args=[], params=dict(value=offset), out=[("c", 0)])
    ck, _ = lib.get(const_node)
    emit("const", [], const_node["params"], [("c", 0)], ck)
    bits_params = dict(shift=-fine_bits, width=72, signed=False)
    bk, _ = lib.get(dict(op="bits", args=[], params=bits_params, out=[]))
    for k, z in enumerate(normals):
        t = lambda s: ("a", k, s)  # noqa: E731
        emit(
            "input",
            [],
            dict(name=f"alias_index_{k}", bits=q, preparation="uniform"),
            [t("idx")],
            None,
        )
        emit(
            "input",
            [],
            dict(name=f"alias_coin_{k}", bits=p, preparation="uniform"),
            [t("coin")],
            None,
        )
        emit(
            "input",
            [],
            dict(name=f"alias_fine_{k}", bits=fine_bits, preparation="uniform"),
            [t("fine")],
            None,
        )
        emit("lookup", [t("idx")], params, [t("keep"), t("own"), t("alias")], lk)
        emit("lt", [t("coin"), t("keep")], {}, [t("flag")], new_key["lt"])
        emit("select", [t("flag"), t("own"), t("alias")], {}, [t("bin")], new_key["select"])
        emit("bits", [t("bin")], bits_params, [t("shifted")], bk)
        emit("add", [t("shifted"), t("fine")], {}, [t("z1")], new_key["add"])
        emit("add", [t("z1"), ("c", 0)], {}, [z], new_key["add"])
    for i, n in enumerate(nodes):
        if i in removed:
            continue
        new_nodes.append(dict(n))
        if n["op"] != "input":
            new_calls.append(dict(call_of[i]))
    # renumber SSA values in definition order
    ren = {}
    for n in new_nodes:
        for v in n["out"]:
            key = tuple(v) if isinstance(v, (list, tuple)) else v
            assert key not in ren
            ren[key] = len(ren)
    r = lambda v: ren[tuple(v) if isinstance(v, (list, tuple)) else v]  # noqa: E731
    for n in new_nodes:
        n["args"], n["out"] = [r(a) for a in n["args"]], [r(v) for v in n["out"]]
    for c in new_calls:
        c["args"], c["out"] = [r(a) for a in c["args"]], [r(v) for v in c["out"]]
        c["argument_copy_cx"] = 2 * 72 * len(c["args"])
    inputs = [n for n in new_nodes if n["op"] == "input"]
    new_target = dict(
        target,
        nodes=new_nodes,
        inputs=[n["out"][0] for n in inputs],
        outputs={k: r(v) for k, v in target["outputs"].items()},
        tables={TABLE: table},
        oracle_cost_splice=dict(
            removed_ops=removed_ops, alias_law_table_sha256=law["table_sha256"]
        ),
    )
    keys = sorted({c["leaf"] for c in new_calls})
    rand = sum(n["params"]["bits"] for n in inputs)
    new_source = dict(
        source,
        values=len(ren),
        inputs=inputs,
        outputs=new_target["outputs"],
        forward_calls=new_calls,
        library=str(out / "leaves"),
        library_workspace_relative=str(out / "leaves"),
        library_keys=keys,
        resources=dict(source["resources"], random_hadamards=rand),
    )
    (out / "target.json").write_text(json.dumps(new_target))
    (out / "source.json").write_text(json.dumps(new_source))
    (out / "replacements.json").write_text(json.dumps(mapping, indent=1))
    with validators(mapping, out / "leaves") as V7:
        schedule = V7.make_compact_schedule(new_target, new_source, cap)
    (out / "schedule_capped.json").write_text(json.dumps(schedule))
    from research.oracle_cost.step2_reflection import make_tree_reflection

    C.make_reflection = make_tree_reflection
    fin, costs, tof = C.financial(new_source, new_target, schedule)
    u2 = json.loads((C11_OUT / "u2_selector_gates.json").read_text())
    n_rand = rand + 53
    it, parts = C.compose(fin, np.asarray(u2["gates"], dtype=np.int32), u2["qubits"], n_rand)
    supply = 4 * it["ccx"] / 1e5
    res = dict(
        schema="oracle-cost-step3-splice-v1",
        cap=cap,
        removed_ops=removed_ops,
        random_bits=rand,
        batches=len(schedule["groups"]),
        schedule_resources=schedule["resources"],
        financial=fin,
        iterate=it,
        window_m_depth_only=window_m(it["toffoli_depth"]),
        supply_depth=supply,
        window_m=window_m(max(it["toffoli_depth"], supply)),
        lookup_leaf=dict(
            key=lk, **{k: entry["resources"][k] for k in ("qubits", "ccx", "t_count")}
        ),
        leaf_toffoli_depth=tof,
    )
    (out / "step3_splice.json").write_text(json.dumps(res, indent=1, sort_keys=True, default=int))
    print(
        json.dumps(
            dict(
                cap=cap,
                removed=removed_ops,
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
