"""Carry-save sums (branch oracle-cost, Dec 7): every chain of adds becomes one multi-operand sum
leaf.

Once fan-out copies are charged (copy_charged.py, copy_redesign.py) the binding layers are adder
chains: per asset the
log-price prefix (52 dates, a Sklansky tree of two-operand adds after inc = cmul_a + cmul_b +
drift), the 52 basket
trees (8 stock words each) and the 416-term average tree. Each two-operand add finishes its carries
(a full prefix
network) before the next add can start. Here each such chain is one leaf that keeps every partial
sum in carry-save
form (two rows) and runs one carry-propagate add per output only at the end (Gossett 1998; Pham and
Svore,
arXiv 1207.6655, for the depth of carry-save prefix trees).

IR op "csum", params {"terms": [[argument indices] per output], "constants": [signed int per
output]}:
  out_j = sum of args[terms_j] + constants_j  (mod 2^72, as ir.evaluate and
  interval_bounds.bound_graph read it).
Graph rewrite: the adds are grouped into components (add -> add edges). A component's roots are the
adds whose value
is read outside it or is a graph output. Each root is expanded to its leaf operands (each
non-constant operand at most
once, asserted) plus the sum of its constants; the component becomes one csum node whose outputs
reuse the root SSA
values, so every reader is unchanged. Constant nodes read only by the component are removed.
Exactness of the rewrite
is checked by ir.evaluate on random inputs: every output and every kept SSA value must equal the old
graph's.

Leaf (one per distinct params; width w = largest proved signed width of its outputs, contract
{"carry_save_bits": w}, proved on bound_graph by validate_csum before storage, like the narrow
leaves):
  1. copy the low w bits of each argument into fresh wires; constants as X on fresh wires;
  2. one output: Wallace reduction (in-place one-Toffoli full adders, copy_leaves) of all rows to
  two;
     nested outputs (out_j's terms extend out_{j-1}'s, the log-price prefix): reduce each increment
     to two rows,
     then a Sklansky prefix over the increments in carry-save form (copy the two rows of the source
     node into
     fresh wires and reduce four rows to two), so a prefix level costs two full-adder layers, not a
     carry chain;
  3. per output, one Brent-Kung carry-propagate add of its two rows (in-place prefix nodes), and the
  sum bits XORed
     into out with sign extension from bit w - 1; then Program.undo of 1-3 (step6_mbu measures it
     out).
Exact mod 2^w for any 72-bit arguments; the contract only promises that each output fits w signed
bits, which
makes the sign extension the true 72-bit result. Checked here on full random words, edge words and
dirty outputs,
with arguments unchanged, scratch clean and the literal inverse.
Run: python -m research.oracle_cost.carry_save <step5_dir> <out_dir> [cap] [n_check] [n_eval]
"""

import hashlib
import heapq
import json
import random
import shutil
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

from research.claim_debts_20261022.c11 import iterate_compile as C  # noqa: N812
from research.oracle_cost import csum_ext as ir  # ir.evaluate that reads csum; ir.py stays pinned
from research.controlled_source_completion.primitives import array_gates
from research.journal_sprint.reversible_fixed_point import Program
from research.limitation_program_20261001.constant_library import canonical
from research.oracle_cost.csum_ext import bound_graph  # csum-aware; interval_bounds.py stays pinned
from research.limitation_program_20261001.prove_range_input import signed_interval_bits
from research.oracle_cost import copy_leaves as CL  # noqa: N812
from research.oracle_cost import step4_narrow as S4  # noqa: N812
from research.oracle_cost import step5_schedule as S5S  # noqa: N812
from research.oracle_cost.copy_charged import all_modes
from research.oracle_cost.ledger import leaf_toffoli_depth
from research.oracle_cost.step2_integrate import window_m
from research.oracle_cost.unlookup import m_step7

W, F = 72, 40
MASK = (1 << W) - 1
LOWERING = "oracle-cost-carry-save-sum-v1"


# ---------------------------------------------------------------- spec, key, validator


def csum_spec(params, w):
    return dict(
        op="csum",
        width=W,
        fraction_bits=F,
        params=params,
        lowering=LOWERING,
        input_contract={"carry_save_bits": w},
        domain=f"every output in the signed {w}-bit interval (arguments any 72-bit words)",
        rule="low-w carry-save sum (Wallace / Sklansky in carry-save form), one Brent-Kung add per "
        "output, "
        "native bits at or above w - 1 take the w-bit result's sign",
    )


def is_csum_entry(entry):
    spec = entry.get("spec")
    return entry.get("op") == "csum" and isinstance(spec, dict) and spec.get("lowering") == LOWERING


def proved_bits(node, bounds):
    return max(signed_interval_bits(*bounds[v], W) for v in node["out"])


def validate_csum(node, entry, bounds):
    contract = entry.get("input_contract")
    if not isinstance(contract, dict) or set(contract) != {"carry_save_bits"}:
        raise ValueError("unsupported carry-save contract")
    w = contract["carry_save_bits"]
    if (
        type(w) is not int
        or not 2 <= w < W
        or node["op"] != "csum"
        or entry["params"] != node["params"]
    ):
        raise ValueError("invalid carry-save leaf")
    expected = csum_spec(node["params"], w)
    if canonical(entry.get("spec")) != canonical(expected) or entry.get("key") != S4.spec_key(
        expected
    ):
        raise ValueError("carry-save leaf specification/key mismatch")
    need = proved_bits(node, bounds)
    if need > w:
        raise ValueError(f"carry-save contract not proved: needs {need} > {w} bits")
    return need


# ---------------------------------------------------------------- leaf builder


def nested(terms):
    """True when every output's terms extend the previous output's (a prefix sum in output
    order)."""
    return len(terms) > 1 and all(set(a) < set(b) for a, b in zip(terms, terms[1:]))


def build_csum(n_args, terms, constants, w):
    """|args, outs> -> |args, outs XOR sext_w((sum args[terms_j] + c_j) mod 2^w)> on 72-wire
    registers."""
    assert 2 <= w < W and len(terms) == len(constants)
    program = Program(compact=True)
    args = [program.register(W) for _ in range(n_args)]
    outs = [program.register(W) for _ in terms]
    start = len(program.gates)

    def arg_rows(indices):
        rows = []
        for i in indices:
            row = program.register(w)
            for k in range(w):
                program.gate(args[i][k], row[k])
            rows.append(row)
        return rows

    def const_columns(c):
        cols = [[] for _ in range(w)]
        c %= 1 << w
        for k in range(w):
            if (c >> k) & 1:
                q = program.register(1)[0]
                program.gate(q)
                cols[k].append(q)
        return cols

    def columns_of(rows, c):
        cols = const_columns(c)
        for row in rows:
            for k in range(w):
                cols[k].append(row[k])
        return cols

    def reduce2(cols):
        return CL.wallace_reduce_ip(program, cols) if max(map(len, cols)) > 2 else cols

    if nested(terms):
        increments = [terms[0]] + [sorted(set(b) - set(a)) for a, b in zip(terms, terms[1:])]
        deltas = [constants[0]] + [b - a for a, b in zip(constants, constants[1:])]
        vals = [reduce2(columns_of(arg_rows(ts), c)) for ts, c in zip(increments, deltas)]
        n, d = len(vals), 1
        while (
            d < n
        ):  # Sklansky in carry-save form: vals[j] += vals[(j // d) * d - 1] for j // d odd
            source = {}
            for j in range(n):
                if (j // d) % 2:
                    s = (j // d) * d - 1
                    copied = []
                    for k in range(w):
                        col = []
                        for q in vals[s][k]:
                            t = program.register(1)[0]
                            program.gate(q, t)
                            col.append(t)
                        copied.append(col)
                    source[j] = copied
            for j, copied in source.items():
                vals[j] = reduce2([a + b for a, b in zip(vals[j], copied)])
            d *= 2
    else:
        vals = [reduce2(columns_of(arg_rows(ts), c)) for ts, c in zip(terms, constants)]
    finals = []
    for cols in vals:
        propagate, generate = [], []
        for k, values in enumerate(cols):
            if len(values) == 2:
                left, right = values
                if k < w - 1:
                    g = program.register(1)[0]
                    program.gate(left, right, g)
                    generate.append(g)
                program.gate(left, right)  # right <- left XOR right
                propagate.append(right)
            else:
                propagate.append(values[0] if values else program.register(1)[0])
                if k < w - 1:
                    generate.append(program.register(1)[0])  # one row: generate is 0
        finals.append(
            (propagate, CL.prefix_pairs_ip(program, list(zip(generate, propagate[: w - 1]))))
        )
    end = len(program.gates)
    for out, (propagate, prefixes) in zip(outs, finals):
        for pos in range(W):
            k = min(pos, w - 1)
            program.gate(propagate[k], out[pos])
            if k:
                program.gate(prefixes[k - 1][0], out[pos])
    program.undo(start, end)
    return program, args, outs


def _run(gates, qubits, args, outs, words, inits):
    bits = np.zeros(qubits, np.uint8)
    for reg, v in list(zip(args, words)) + list(zip(outs, inits)):
        for j, q in enumerate(reg):
            bits[q] = (v >> j) & 1
    begin = bits.copy()
    from research.controlled_source_completion.primitives import run_gates

    run_gates(gates, bits, False)
    read = lambda reg: sum(int(bits[q]) << j for j, q in enumerate(reg))  # noqa: E731
    got_args, got = [read(r) for r in args], [read(r) for r in outs]
    io = {q for reg in list(args) + list(outs) for q in reg}
    dirty = bool(any(bits[q] for q in range(qubits) if q not in io))
    run_gates(gates, bits, True)
    return got_args, got, dirty, bool(np.array_equal(bits, begin))


def sext(v, w):
    v &= (1 << w) - 1
    return (v - (1 << w) if v >> (w - 1) else v) & MASK


def check_csum(n_args, terms, constants, w, n, seed):
    p, args, outs = build_csum(n_args, terms, constants, w)
    gates = array_gates(p)
    r = random.Random(seed)
    lo, hi = -(1 << (w - 1)), (1 << (w - 1)) - 1
    rows = [[0] * n_args, [MASK] * n_args, [1] * n_args, [lo & MASK] * n_args, [hi] * n_args]
    rows += [[r.getrandbits(W) for _ in range(n_args)] for _ in range(n)]
    rows += [
        [(r.randint(lo, hi) >> r.randrange(w)) & MASK for _ in range(n_args)] for _ in range(n)
    ]
    for i, words in enumerate(rows):
        inits = [[0, MASK, r.getrandbits(W)][(i + j) % 3] for j in range(len(terms))]
        sw = [S4.signed(x) for x in words]
        want = [
            init ^ sext(sum(sw[t] for t in ts) + c, w)
            for init, ts, c in zip(inits, terms, constants)
        ]
        got_args, got, dirty, back = _run(gates, p.qubits, args, outs, words, inits)
        if got != want or got_args != words or dirty or not back:
            return dict(ok=False, case=i, dirty=dirty, back=back), None
    io = sorted({q for reg in list(args) + list(outs) for q in reg})
    depth = all_modes(gates, p.qubits, io)
    return dict(
        ok=True,
        args=n_args,
        outputs=len(terms),
        w=w,
        nested=nested(terms),
        cases=len(rows),
        qubits=int(p.qubits),
        scratch=int(p.qubits - len(io)),
        ccx=int((gates[:, 0] == 3).sum()),
        toffoli_depth=leaf_toffoli_depth(gates, p.qubits),
        copy_priced_depth=depth,
        gate_sha256=hashlib.sha256(gates.tobytes()).hexdigest(),
    ), (p, args, outs, gates)


# ---------------------------------------------------------------- graph rewrite


def components(nodes):
    producer = {v: i for i, nd in enumerate(nodes) for v in nd["out"]}
    adds = [i for i, nd in enumerate(nodes) if nd["op"] == "add"]
    parent = {i: i for i in adds}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for i in adds:
        for a in nodes[i]["args"]:
            j = producer.get(a)
            if j in parent:
                parent[find(i)] = find(j)
    comp = defaultdict(list)
    for i in adds:
        comp[find(i)].append(i)
    return [sorted(v) for v in comp.values() if len(v) >= 2], producer


def signed72(v):
    v &= MASK
    return v - (1 << W) if v >> (W - 1) else v


def rewrite(target, source, bounds):
    nodes = target["nodes"]
    calls = iter(source["forward_calls"])
    call_of = {i: next(calls) for i, nd in enumerate(nodes) if nd["op"] != "input"}
    comps, producer = components(nodes)
    readers = defaultdict(set)
    for i, nd in enumerate(nodes):
        for a in nd["args"]:
            readers[a].add(i)
    outset = set(target["outputs"].values())
    removed, new_nodes = set(), {}
    summary = Counter()
    for comp in comps:
        region = set(comp)
        roots = [
            i
            for i in comp
            if nodes[i]["out"][0] in outset
            or any(c not in region for c in readers[nodes[i]["out"][0]])
        ]
        memo = {}

        def expand(v):
            j = producer[v]
            if j in region:
                if j not in memo:
                    tot, c = Counter(), 0
                    for a in nodes[j]["args"]:
                        t2, c2 = expand(a)
                        tot += t2
                        c += c2
                    memo[j] = (tot, c)
                return memo[j]
            if nodes[j]["op"] == "const":
                return Counter(), signed72(nodes[j]["params"]["value"])
            return Counter({v: 1}), 0

        sums = [(i, *expand(nodes[i]["out"][0])) for i in roots]
        for _, tot, _ in sums:
            assert all(m == 1 for m in tot.values()), "an operand enters one root twice"
        sums.sort(key=lambda s: (len(s[1]), s[0]))  # prefix outputs in order of their term count
        operands = sorted({v for _, tot, _ in sums for v in tot}, key=lambda v: (producer[v], v))
        index = {v: k for k, v in enumerate(operands)}
        params = dict(
            terms=[sorted(index[v] for v in tot) for _, tot, _ in sums],
            constants=[c for _, _, c in sums],
        )
        node = dict(
            op="csum", args=operands, params=params, out=[nodes[i]["out"][0] for i, _, _ in sums]
        )
        new_nodes[max(comp)] = node
        removed |= region
        summary[(len(comp), len(roots), len(operands), nested(params["terms"]))] += 1
    # constants read only by removed adds
    for i, nd in enumerate(nodes):
        if (
            nd["op"] == "const"
            and readers[nd["out"][0]]
            and readers[nd["out"][0]] <= removed
            and nd["out"][0] not in outset
        ):
            removed.add(i)
    # kept and new nodes, topological order, priority = original index
    items = {i: dict(nodes[i]) for i in range(len(nodes)) if i not in removed}
    items.update(new_nodes)
    prod = {v: i for i, nd in items.items() for v in nd["out"]}
    preds = {i: {prod[a] for a in nd["args"]} for i, nd in items.items()}
    succ = defaultdict(set)
    for i, ps in preds.items():
        for j in ps:
            succ[j].add(i)
    indeg = {i: len(ps) for i, ps in preds.items()}
    heap = [i for i, d in indeg.items() if d == 0]
    heapq.heapify(heap)
    order = []
    while heap:
        i = heapq.heappop(heap)
        order.append(i)
        for j in succ[i]:
            indeg[j] -= 1
            if not indeg[j]:
                heapq.heappush(heap, j)
    assert len(order) == len(items)
    ren = {}
    for i in order:
        for v in items[i]["out"]:
            ren[v] = len(ren)
    out_nodes, out_calls = [], []
    for i in order:
        nd = dict(
            items[i], args=[ren[a] for a in items[i]["args"]], out=[ren[v] for v in items[i]["out"]]
        )
        out_nodes.append(nd)
        if nd["op"] == "input":
            continue
        if nd["op"] == "csum":
            out_calls.append(
                dict(
                    leaf=None,
                    args=nd["args"],
                    out=nd["out"],
                    argument_copy_cx=2 * W * len(nd["args"]),
                )
            )
        else:
            out_calls.append(dict(call_of[i], args=nd["args"], out=nd["out"]))
    return out_nodes, out_calls, ren, summary


def equivalent(old, new, ren, n_eval, seed):
    r = random.Random(seed)
    inputs = [nd for nd in old["nodes"] if nd["op"] == "input"]
    for _ in range(n_eval):
        x = {nd["params"]["name"]: r.getrandbits(nd["params"]["bits"]) for nd in inputs}
        o1, v1 = ir.evaluate(old, x, trace=True)
        o2, v2 = ir.evaluate(new, x, trace=True)
        if o1 != o2 or any(v1[a] != v2[b] for a, b in ren.items()):
            return False
    return True


# ---------------------------------------------------------------- main


def main(step_dir, out, cap=10_000_000, n_check=60, n_eval=12):
    sys.set_int_max_str_digits(0)
    step_dir, out, cap, n_check, n_eval = (
        Path(step_dir).resolve(),
        Path(out).resolve(),
        int(cap),
        int(n_check),
        int(n_eval),
    )
    out.mkdir(parents=True, exist_ok=False)
    target = json.loads((step_dir / "target.json").read_text())
    source = json.loads((step_dir / "source.json").read_text())
    mapping = json.loads((step_dir / "replacements.json").read_text())
    shutil.copytree(step_dir / "leaves", out / "leaves")
    leaves = out / "leaves"
    bounds, _ = bound_graph(target)
    new_nodes, new_calls, ren, summary = rewrite(target, source, bounds)
    inputs = [nd for nd in new_nodes if nd["op"] == "input"]
    new_target = dict(
        target,
        nodes=new_nodes,
        inputs=[nd["out"][0] for nd in inputs],
        outputs={k: ren[v] for k, v in target["outputs"].items()},
        oracle_cost_carry_save=dict(
            lowering=LOWERING, components={str(k): v for k, v in summary.items()}
        ),
    )
    assert equivalent(target, new_target, ren, n_eval, 77), "carry-save rewrite changed a value"
    new_bounds, _ = bound_graph(new_target)
    checks, built = {}, {}
    for nd, call in zip([n for n in new_nodes if n["op"] != "input"], new_calls):
        if nd["op"] != "csum":
            continue
        w = proved_bits(nd, new_bounds)
        pk = canonical(dict(nd["params"], w=w))
        if pk not in built:
            rep, objs = check_csum(
                len(nd["args"]),
                nd["params"]["terms"],
                nd["params"]["constants"],
                w,
                n_check,
                len(built) + 1,
            )
            assert rep["ok"], rep
            p, args, outs, gates = objs
            spec = csum_spec(nd["params"], w)
            key = S4.spec_key(spec)
            S4._save(
                leaves,
                key,
                "csum",
                nd["params"],
                p,
                args,
                outs,
                gates,
                spec=spec,
                input_contract=spec["input_contract"],
                oracle_cost_check=rep,
            )
            checks[key] = rep
            built[pk] = key
            print(
                json.dumps(
                    {
                        k: rep[k]
                        for k in (
                            "args",
                            "outputs",
                            "w",
                            "nested",
                            "qubits",
                            "scratch",
                            "ccx",
                            "toffoli_depth",
                            "copy_priced_depth",
                        )
                    }
                ),
                flush=True,
            )
        call["leaf"] = built[pk]
    keys = sorted({c["leaf"] for c in new_calls})
    new_source = dict(
        source,
        values=len(ren),
        inputs=inputs,
        outputs=new_target["outputs"],
        forward_calls=new_calls,
        library=str(leaves),
        library_workspace_relative=str(leaves),
        library_keys=keys,
    )
    (out / "target.json").write_text(json.dumps(new_target))
    (out / "source.json").write_text(json.dumps(new_source))
    (out / "replacements.json").write_text(json.dumps(mapping, indent=1))
    (out / "carry_save_checks.json").write_text(json.dumps(checks, indent=1))
    from research.oracle_cost.step5_assign import fanout_validators
    from research.oracle_cost.step5_selector import COEF, B, YB, build_csa_selector, rows

    with fanout_validators(mapping, leaves) as V7:
        S5S.V7 = V7
        schedule, _ = S5S.make_schedule(new_target, new_source, cap, 0)
    (out / "schedule_capped.json").write_text(json.dumps(schedule))
    from research.oracle_cost.step2_reflection import make_tree_reflection

    C.make_reflection = make_tree_reflection
    fin, _, _ = C.financial(new_source, new_target, schedule)
    p, _ = build_csa_selector(W, YB, COEF, B)
    n_rand = sum(nd["params"]["bits"] for nd in inputs) + B
    it, parts = C.compose(fin, np.asarray(rows(p), dtype=np.int32), p.qubits, n_rand)
    supply = 4 * it["ccx"] / 1e5
    res = dict(
        schema="oracle-cost-step5-assign-v1",
        mode="carry-save",
        margin=0,
        cap=cap,
        passes=0,
        swaps={},
        candidates=0,
        checks=checks,
        components={str(k): v for k, v in summary.items()},
        critical_path_forward=schedule["critical_path_forward_toffoli_depth"],
        batches=len(schedule["groups"]),
        logical_qubits=schedule["resources"]["logical_qubits"],
        financial=fin,
        iterate=it,
        selector_toffoli_depth=parts["selector_toffoli_depth"],
        supply_depth=supply,
        window_m_depth_only=window_m(it["toffoli_depth"]),
        window_m=window_m(max(it["toffoli_depth"], supply)),
        window_m_note="window_m uses the step-2 overhead (34,183,848 layers), kept only to compare "
        "with older "
        "step-5 files; m_step7 uses the step-7 window overhead (597,280) and is the one to quote",
        m_step7_depth_only=m_step7(it["toffoli_depth"]),
        m_step7=m_step7(max(it["toffoli_depth"], supply)),
        base=str(step_dir),
    )
    (out / "step5_assign.json").write_text(
        json.dumps(res, indent=1, sort_keys=True, default=int) + "\n"
    )
    print(
        json.dumps(
            {
                k: res[k]
                for k in (
                    "components",
                    "critical_path_forward",
                    "batches",
                    "logical_qubits",
                    "supply_depth",
                    "m_step7",
                    "m_step7_depth_only",
                )
            }
            | dict(fin_tof=fin["toffoli_depth"], it_tof=it["toffoli_depth"], it_ccx=it["ccx"]),
            indent=1,
            default=int,
        )
    )


if __name__ == "__main__":
    main(*sys.argv[1:])
