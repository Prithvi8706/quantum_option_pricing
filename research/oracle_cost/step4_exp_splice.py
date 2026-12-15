"""Step 4 idea 2 (branch oracle-cost): swap the degree-12 Taylor exponential for the A13-certified
d4_s4 polynomial.

Input: a step-3 directory (target, source, leaves, replacements.json) and the A13 d4_s4 row file.
  1. Each of the 416 exponentials is shift(p, k) with p a degree-12 Estrin polynomial of the reduced
  remainder
     r = x - k * ln2 (a sub node). Every node that only feeds p (back to r) is removed; shared
     constants stay.
  2. Per exponential, new nodes evaluate the A13 d4_s4 native plan on 4 segments of r:
       f_i = lt(r, T_i), i = 1..3; each of the 7 segment words (center', c0..c4) is
       select(f2, select(f1, w0, w1), select(f3, w2, w3));
       u = bits(r - center', width 38) - 2^37   (center' = center - 2^37; exact because 0 <= r -
       center' < 2^38
                                                 on each segment, checked below from the row's own
                                                 hull);
       v6 = u*c1; v7 = c0 + v6; v8 = u*c3; v9 = c2 + v8; v10 = u*u; v11 = v10*v9; v12 = v7 + v11;
       v13 = v10*v10; v14 = v13*c4; p = v12 + v14.
     The last add writes the old p's SSA value, so the shift and everything downstream is unchanged.
  3. Leaves: the step-2 low-depth lt, select, add, sub, and Wallace range multipliers ([40,72] and
  [40,40]) already
     in the library; a library-built bits leaf; library-built const leaves.
  4. SSA renumbering, make_compact_schedule at the cap (range, contract and binding checks), C11
  financial() and
     compose() with the tree reflection, window M.
Run: python -m research.oracle_cost.step4_exp_splice <step3_dir> <out_dir> <cap>
"""

import gzip
import hashlib
import json
import shutil
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

from research.claim_debts_20261022.c11 import iterate_compile as C  # noqa: N812
from research.controlled_source_completion.primitives import Library
from research.oracle_cost.step2_integrate import C11_OUT, window_m
from research.oracle_cost.step3_splice import validators

ROOT = Path(__file__).resolve().parents[2]
ROW = ROOT / "results/limitation_program_20261001/A13_recovery_audit_run006/rows/d4_s4.json.gz"
ROW_SHA = "e0ed062d875ceb03239a05af023fd28a59cd007a46312adad9789607bf81a1c6"
LN2 = 762123384786
HULL = (-1, 762123384787)  # r = x - floor-class k * LN2, A13 remainder hull
MASK_BITS = 38
HALF = 1 << (MASK_BITS - 1)
KEYS = dict(
    add="35632243de2351ab7b0b",
    lt="41be12b5d7a4a99e872a",
    select="0a6de0d280a81655f628",
    sub="a2102e08cb72e2a89a3c",
    mul_40_72="d4e4541fd955bd359174",
    mul_40_40="85b158b19fb391b963d7",
)


def load_row():
    raw = ROW.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == ROW_SHA, "d4_s4 row bytes changed"
    row = json.loads(gzip.decompress(raw))
    case = row["independently_reconstructed_resource_estimate"]["cases"]["B8x52"]
    rows, thresholds = case["coefficient_QROM_rows_raw"], case["threshold_raw"]
    assert row["status"] == "CERTIFIED_ESTIMATE" and len(rows) == 4 and len(thresholds) == 3
    return row, rows, thresholds


def masking_check(rows, thresholds):
    """Exact integer check: on each segment's r range (clipped to the hull) 0 <= r - center' <
    2^38."""
    edges = [HULL[0]] + list(thresholds) + [HULL[1] + 1]
    out = []
    for s, row in enumerate(rows):
        lo, hi = edges[s], edges[s + 1] - 1
        shifted = row[0] - HALF
        ok = 0 <= lo - shifted and hi - shifted < (1 << MASK_BITS)
        out.append(dict(segment=s, r_lo=lo, r_hi=hi, u_lo=lo - row[0], u_hi=hi - row[0], exact=ok))
    return out


def plan(r, rows, thresholds):
    """The native plan in ir semantics (Python ints, floor products), for the sampled check."""
    s = sum(t <= r for t in thresholds)
    center, c0, c1, c2, c3, c4 = rows[s]
    u = r - center
    m = lambda a, b: (a * b) >> 40  # noqa: E731
    v10 = m(u, u)
    return c0 + m(u, c1) + m(v10, c2 + m(u, c3)) + m(m(v10, v10), c4)


def splice(step_dir, out, cap, prepare, build_exp, meta):
    """Generic step-4 splice: replace each of the 416 Estrin polynomials p(r) by build_exp's nodes.

    prepare(ctx) runs once (ctx: lib, const, emit, out, step_dir, used, mapping) and returns a state
    dict; an
    optional state["tables"] is merged into target["tables"]. build_exp(state, emit, i, r, p) emits
    the nodes of
    one exponential whose last node writes p. meta is stored on the target and in the result.
    """
    sys.set_int_max_str_digits(0)
    cap = int(cap)
    step_dir, out = Path(step_dir).resolve(), Path(out).resolve()
    out.mkdir(parents=True, exist_ok=False)
    target = json.loads((step_dir / "target.json").read_text())
    source = json.loads((step_dir / "source.json").read_text())
    mapping = json.loads((step_dir / "replacements.json").read_text())
    nodes = target["nodes"]
    calls = iter(source["forward_calls"])
    call_of = {}
    for i, n in enumerate(nodes):
        if n["op"] != "input":
            call_of[i] = next(calls)
    used = {c["leaf"] for c in source["forward_calls"]}
    producer = {v: i for i, n in enumerate(nodes) for v in n["out"]}
    consumers = defaultdict(set)
    for i, n in enumerate(nodes):
        for a in n["args"]:
            consumers[a].add(i)
    shifts = [i for i, n in enumerate(nodes) if n["op"] == "shift"]
    assert len(shifts) == 416
    removed, p_of, r_of = set(), {}, {}
    for i in shifts:
        p, k = nodes[i]["args"]
        # r: the sub node x - cmul(bits(k), LN2)
        stack, closure, r_val = [producer[p]], set(), None
        while stack:
            j = stack.pop()
            if j in closure:
                continue
            n = nodes[j]
            if (
                n["op"] == "sub"
                and nodes[producer[n["args"][1]]]["op"] == "cmul"
                and nodes[producer[n["args"][1]]]["params"]["c"] == LN2
            ):
                assert r_val in (None, n["out"][0])
                r_val = n["out"][0]
                continue
            closure.add(j)
            stack.extend(producer[a] for a in n["args"])
        assert r_val is not None
        assert {nodes[j]["op"] for j in closure} <= {"add", "mul", "const"}, {
            nodes[j]["op"] for j in closure
        }
        p_of[producer[p]], r_of[producer[p]] = p, r_val
        removed |= closure
    keep_shared = {
        i for i in removed if any(c not in removed for v in nodes[i]["out"] for c in consumers[v])
    }
    assert all(nodes[i]["op"] == "const" or i in p_of for i in keep_shared), (
        "a polynomial node feeds downstream"
    )
    keep_shared = {i for i in keep_shared if i not in p_of}
    removed -= keep_shared
    removed_ops = defaultdict(int)
    for i in removed:
        removed_ops[nodes[i]["op"]] += 1
    shutil.copytree(step_dir / "leaves", out / "leaves")
    lib = Library(out / "leaves", 72, 40, {})
    new_nodes, new_calls = [], []

    def emit(op, args_, params_, outs_, leaf):
        new_nodes.append(dict(op=op, args=list(args_), params=params_, out=list(outs_)))
        if op != "input":
            new_calls.append(dict(leaf=leaf, args=list(args_), out=list(outs_)))

    def const(name, value):
        node = dict(op="const", args=[], params=dict(value=value), out=[name])
        ck, _ = lib.get(node)
        emit("const", [], node["params"], [name], ck)
        return name

    state = prepare(
        dict(
            lib=lib, const=const, emit=emit, out=out, step_dir=step_dir, used=used, mapping=mapping
        )
    )
    for i, n in enumerate(nodes):
        if i in p_of:
            build_exp(state, emit, i, r_of[i], p_of[i])
            continue
        if i in removed:
            continue
        new_nodes.append(dict(n))
        if n["op"] != "input":
            new_calls.append(dict(call_of[i]))
    # constants must precede use: move every new const to the front, keeping order
    head = [
        k for k, n in enumerate(new_nodes) if n["op"] == "const" and isinstance(n["out"][0], tuple)
    ]
    order = head + [k for k in range(len(new_nodes)) if k not in set(head)]
    call_index, ci = {}, 0
    for k, n in enumerate(new_nodes):
        if n["op"] != "input":
            call_index[k] = ci
            ci += 1
    new_nodes = [new_nodes[k] for k in order]
    new_calls = [new_calls[call_index[k]] for k in order if k in call_index]
    ren = {}
    for n in new_nodes:
        for v in n["out"]:
            key = tuple(v) if isinstance(v, (list, tuple)) else v
            assert key not in ren
            ren[key] = len(ren)
    r_ = lambda v: ren[tuple(v) if isinstance(v, (list, tuple)) else v]  # noqa: E731
    for n in new_nodes:
        n["args"], n["out"] = [r_(a) for a in n["args"]], [r_(v) for v in n["out"]]
    for c in new_calls:
        c["args"], c["out"] = [r_(a) for a in c["args"]], [r_(v) for v in c["out"]]
        c["argument_copy_cx"] = 2 * 72 * len(c["args"])
    seen = set()
    for n in new_nodes:
        assert all(a in seen for a in n["args"]), "use before definition"
        seen.update(n["out"])
    inputs = [n for n in new_nodes if n["op"] == "input"]
    new_target = dict(
        target,
        nodes=new_nodes,
        inputs=[n["out"][0] for n in inputs],
        outputs={k: r_(v) for k, v in target["outputs"].items()},
        tables=dict(target["tables"], **state.get("tables", {})),
        oracle_cost_step4=dict(meta, removed_ops=removed_ops),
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
    fin, _, tof = C.financial(new_source, new_target, schedule)
    u2 = json.loads((C11_OUT / "u2_selector_gates.json").read_text())
    it, parts = C.compose(fin, np.asarray(u2["gates"], dtype=np.int32), u2["qubits"], rand + 53)
    supply = 4 * it["ccx"] / 1e5
    res = dict(
        schema="oracle-cost-step4-exp-splice-v1",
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
        leaf_toffoli_depth=tof,
        **meta,
    )
    (out / "step4_splice.json").write_text(json.dumps(res, indent=1, sort_keys=True, default=int))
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


def _prepare_d4s4(ctx):
    _, rows, thresholds = load_row()
    for k in ("add", "lt", "select", "sub", "mul_40_72"):
        assert KEYS[k] in ctx["used"], k
    assert (
        KEYS["mul_40_40"] in ctx["mapping"]
        and (ctx["step_dir"] / "leaves" / f"{KEYS['mul_40_40']}.json").exists()
    )
    const = ctx["const"]
    T = [const(("e4", "T", i), t) for i, t in enumerate(thresholds)]
    words = [[row_[0] - HALF] + row_[1:] for row_ in rows]  # center', c0..c4
    W = [[const(("e4", "w", s, j), words[s][j]) for j in range(6)] for s in range(4)]
    half = const(("e4", "half"), HALF)
    bits_params = dict(shift=0, width=MASK_BITS, signed=False)
    bk, _ = ctx["lib"].get(dict(op="bits", args=[], params=bits_params, out=[]))
    return dict(T=T, W=W, half=half, bits_params=bits_params, bk=bk)


def _build_d4s4(st, emit, i, r, p):
    T, W, half, bits_params, bk = st["T"], st["W"], st["half"], st["bits_params"], st["bk"]
    t = lambda *s: ("e4", i, *s)  # noqa: E731
    for j in range(3):
        emit("lt", [r, T[j]], {}, [t("f", j)], KEYS["lt"])
    sel = []
    for j in range(6):
        emit("select", [t("f", 0), W[0][j], W[1][j]], {}, [t("lo", j)], KEYS["select"])
        emit("select", [t("f", 2), W[2][j], W[3][j]], {}, [t("hi", j)], KEYS["select"])
        emit("select", [t("f", 1), t("lo", j), t("hi", j)], {}, [t("w", j)], KEYS["select"])
        sel.append(t("w", j))
    cp, c0, c1, c2, c3, c4 = sel
    emit("sub", [r, cp], {}, [t("up")], KEYS["sub"])
    emit("bits", [t("up")], bits_params, [t("um")], bk)
    emit("sub", [t("um"), half], {}, [t("u")], KEYS["sub"])
    u = t("u")
    emit("mul", [u, c1], {}, [t(6)], KEYS["mul_40_72"])
    emit("add", [c0, t(6)], {}, [t(7)], KEYS["add"])
    emit("mul", [u, c3], {}, [t(8)], KEYS["mul_40_40"])
    emit("add", [c2, t(8)], {}, [t(9)], KEYS["add"])
    emit("mul", [u, u], {}, [t(10)], KEYS["mul_40_40"])
    emit("mul", [t(10), t(9)], {}, [t(11)], KEYS["mul_40_72"])
    emit("add", [t(7), t(11)], {}, [t(12)], KEYS["add"])
    emit("mul", [t(10), t(10)], {}, [t(13)], KEYS["mul_40_40"])
    emit("mul", [t(13), c4], {}, [t(14)], KEYS["mul_40_40"])
    emit("add", [t(12), t(14)], {}, [p], KEYS["add"])


def main(step_dir, out, cap):
    _, rows, thresholds = load_row()
    mask_rep = masking_check(rows, thresholds)
    assert all(m["exact"] for m in mask_rep), mask_rep
    splice(
        step_dir,
        out,
        cap,
        _prepare_d4s4,
        _build_d4s4,
        dict(idea=2, row="d4_s4", row_sha256=ROW_SHA, masking_check=mask_rep),
    )


if __name__ == "__main__":
    main(*sys.argv[1:])
