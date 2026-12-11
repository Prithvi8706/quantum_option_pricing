"""Graph evaluation, interval bounds and storage masks for the five IR ops of the C3 + S1 + E3 + A1
combination (branch oracle-cost, Dec 11), read without editing the hash-pinned modules (ir.py,
interval_bounds.py, compact_storage.py stay byte-identical). csum_ext calls in here only when a
graph holds one of these ops, so every graph without them takes exactly the path it took before.

Ops (combo_cuts.py writes them, combo_leaves.py builds their leaves):

  onehot {}            args [k], out [f]:  f = 1 << ((k mod 32) XOR 16)   (= 1 << (k + 16) for
                       k in [-16, 15]).
                       Lowered (evaluate and bounds): j = bits(k, 0, 5); s = add(j, 16);
                       t = bits(s, 0, 5); f = shift(1, t). (k + 16) mod 32 = (k mod 32) XOR 16.
                       Storage mask 2^32 - 1 (the value is a power of two below 2^32).
  ohshift {}           args [p, f], out [o]:  o = shift(p, k) with k the argument of the onehot
                       node that produced f. Lowered to that shift for evaluate and bounds (the
                       validator in combo_cuts requires f to come from a onehot node, k in
                       [-16, 12] and p in [0, 2^41), where the leaf equals the shift).
  madd {}              args [A0, A1, b], out [o]:  o = A0 + floor(A1 (b mod 2^13) / 2^13).
                       Lowered: t = bits(b, shift -27, width 40) (= (b mod 2^13) 2^27);
                       m = mul(A1, t) (the pinned mul is (A1 t) >> 40 = floor(A1 b / 2^13) for
                       A1, t >= 0); o = add(A0, m). The validator requires A0 in [0, 2^41),
                       A1 in [0, 2^28), b in [0, 2^13).
  cmulrows {c}         args [x], outs [r0, r1]: the two rows of the C3 constant multiply with no
                       final adder, defined as the outputs of combo_leaves.cmul_rows(c) on x
                       (bit exact). r0 + r1 = floor(x c / 2^40) - e(x) mod 2^72, e(x) in {0, 1}
                       (combo_leaves doc). Evaluate: gate simulation of that builder. Bounds:
                       each row alone is the full word; a csum that reads both rows (the only
                       reader the validator allows) is bounded through
                       pv = sub(cmul(x){c}, bits(x, 0, 1)), interval [lo - 1, hi] of the old cmul.
  avgrows {n, w}       args [x_1 .. x_n], outs [S, C]: the two rows of combo_leaves.avg_rows(n, w)
                       (bit exact), S + C = sum_i (x_i + 2^(w-1)) when every x_i is a signed w-bit
                       value. Evaluate: gate simulation. Bounds: S, C in [0, sum_i hi(x_i) +
                       n 2^(w-1)] (both rows are nonnegative and sum to T). The validator requires
                       every x_i in the signed w-bit range and S, C to be read by nothing but the
                       graph outputs.

Evaluation of the row ops: rows are resolved level by level (a row op's level is one more than the
highest row-op level among its arguments' producers). Each pass replaces every row op by literal
nodes holding the rows found so far (0 where not found yet), runs the csum-aware evaluate, and
simulates the row ops whose arguments are now final. Three passes for this graph (cmulrows, then
avgrows, then the final run).
"""

from collections import defaultdict

W = 72
FULL = (-(1 << (W - 1)), (1 << (W - 1)) - 1)
ROW_OPS = ("cmulrows", "avgrows")
COMBO_OPS = ("onehot", "ohshift", "madd") + ROW_OPS
ONEHOT_MASK = (1 << 32) - 1
RULES = dict(
    onehot="power of two below 2^32 (lowered to a 5-bit shift of 1)",
    ohshift="shift endpoints (lowered to shift(p, k), k the onehot argument)",
    madd="signed endpoints (lowered to add(A0, mul(A1, b 2^27)))",
    cmulrows="full word per row; a csum reading both rows uses cmul(x) - [0, 1]",
    avgrows="nonnegative rows summing to the biased total",
)


def has_combo(data):
    return any(n["op"] in COMBO_OPS for n in data["nodes"])


def _producers(data):
    return {o: n for n in data["nodes"] for o in n["out"]}


def _n_values(data):
    return sum(len(n["out"]) for n in data["nodes"])


def row_levels(data):
    """{node index: level} for the row-op nodes; level = 1 + highest row level upstream."""
    level, out = {}, {}
    for k, n in enumerate(data["nodes"]):
        lv = max((level.get(a, 0) for a in n["args"]), default=0)
        if n["op"] in ROW_OPS:
            lv += 1
            out[k] = lv
        for o in n["out"]:
            level[o] = lv
    return out


def lower(data, rows=None, for_bounds=False):
    """Lowered copy of the graph (no combo op left); returns (graph, n_values, extra) where extra
    holds, for bounds, the row placeholders to override. rows: {value id: raw word} for the row
    ops (evaluate); missing rows read 0."""
    rows = rows or {}
    n_values = _n_values(data)
    fresh = [n_values]

    def new():
        fresh[0] += 1
        return fresh[0] - 1

    prod = _producers(data)
    pair = {}  # row value -> value the bounding csum reads instead
    nodes, row_outs, avg_nodes = [], set(), []
    if for_bounds:
        for n in data["nodes"]:
            if n["op"] == "cmulrows":
                x = n["args"][0]
                v, one, pv, zero = new(), new(), new(), new()
                nodes += [
                    dict(op="cmul", args=[x], params=dict(c=n["params"]["c"]), out=[v]),
                    dict(
                        op="bits", args=[x], params=dict(shift=0, width=1, signed=False), out=[one]
                    ),
                    dict(op="sub", args=[v, one], params={}, out=[pv]),
                    dict(op="const", args=[], params=dict(value=0), out=[zero]),
                ]
                pair[n["out"][0]], pair[n["out"][1]] = pv, zero
        # the pv nodes read x before x is produced in this order; they are placed after x below
        pre = {nd["out"][0]: nd for nd in nodes}
        nodes = []
    for n in data["nodes"]:
        op, a = n["op"], n["args"]
        if op == "onehot":
            j, c16, s, t, one = new(), new(), new(), new(), new()
            nodes += [
                dict(op="bits", args=[a[0]], params=dict(shift=0, width=5, signed=False), out=[j]),
                dict(op="const", args=[], params=dict(value=16), out=[c16]),
                dict(op="add", args=[j, c16], params={}, out=[s]),
                dict(op="bits", args=[s], params=dict(shift=0, width=5, signed=False), out=[t]),
                dict(op="const", args=[], params=dict(value=1), out=[one]),
                dict(op="shift", args=[one, t], params={}, out=n["out"]),
            ]
        elif op == "ohshift":
            f = prod[a[1]]
            assert f["op"] == "onehot", "ohshift flags must come from a onehot node"
            nodes.append(dict(op="shift", args=[a[0], f["args"][0]], params={}, out=n["out"]))
        elif op == "madd":
            t, m = new(), new()
            nodes += [
                dict(
                    op="bits", args=[a[2]], params=dict(shift=-27, width=40, signed=False), out=[t]
                ),
                dict(op="mul", args=[a[1], t], params={}, out=[m]),
                dict(op="add", args=[a[0], m], params={}, out=n["out"]),
            ]
        elif op in ROW_OPS:
            for o in n["out"]:
                nodes.append(dict(op="const", args=[], params=dict(value=rows.get(o, 0)), out=[o]))
                row_outs.add(o)
            if for_bounds:
                if op == "cmulrows":
                    x = a[0]
                    v, one, pv, zero = (
                        pair[n["out"][0]] - 2,
                        pair[n["out"][0]] - 1,
                        pair[n["out"][0]],
                        pair[n["out"][1]],
                    )
                    nodes += [pre[v], pre[one], pre[pv], pre[zero]]
                else:
                    avg_nodes.append(n)
        elif op == "csum" and for_bounds and any(x in pair for x in a):
            nodes.append(dict(n, args=[pair.get(x, x) for x in a]))
        else:
            nodes.append(n)
    if for_bounds:
        readers = defaultdict(int)
        for n in nodes:
            for x in n["args"]:
                readers[x] += 1
        assert not any(readers[o] for o in row_outs), "a row value is read outside a csum pair"
    lowered = dict(data)
    lowered["nodes"] = nodes
    return lowered, n_values, dict(row_outs=row_outs, avg_nodes=avg_nodes)


def evaluate(data, inputs, trace, base_evaluate):
    """base_evaluate: the csum-aware evaluate (csum_ext._evaluate_ext)."""
    from research.oracle_cost import combo_leaves as CLV  # noqa: N812 (lazy: leaf builders)

    levels = row_levels(data)
    rows = {}
    for lv in sorted(set(levels.values())):
        lowered, n_values, _ = lower(data, rows)
        _, vals = base_evaluate(lowered, inputs, trace=True)
        for k, lvl in levels.items():
            if lvl != lv:
                continue
            n = data["nodes"][k]
            words = [vals[x] for x in n["args"]]
            if n["op"] == "cmulrows":
                got = CLV.simulate("cmul_rows", (n["params"]["c"],), words)
            else:
                got = CLV.simulate("avg_rows", (n["params"]["n"], n["params"]["w"]), words)
            rows.update(zip(n["out"], got))
    lowered, n_values, _ = lower(data, rows)
    if not trace:
        return base_evaluate(lowered, inputs, trace=False)
    output, vals = base_evaluate(lowered, inputs, trace=True)
    return output, vals[:n_values]


def bound_graph(target, base_bound_graph):
    """base_bound_graph: the csum-aware bound_graph (csum_ext._bound_graph_ext)."""
    lowered, n_values, extra = lower(target, for_bounds=True)
    bounds, rules = base_bound_graph(lowered)
    keep_b = {v: b for v, b in bounds.items() if v < n_values}
    keep_r = {v: r for v, r in rules.items() if v < n_values}
    for o in extra["row_outs"]:
        keep_b[o] = FULL
    for n in extra["avg_nodes"]:
        half = 1 << (n["params"]["w"] - 1)
        hi = sum(keep_b[x][1] + half for x in n["args"])
        for o in n["out"]:
            keep_b[o] = (0, min(hi, FULL[1]))
    for n in target["nodes"]:
        if n["op"] in RULES:
            for o in n["out"]:
                keep_r[o] = RULES[n["op"]]
    return keep_b, keep_r


def active_masks(target, base_active_masks):
    """Storage masks: the csum-aware masks with every combo op on the full-word fallback, except
    onehot (2^32 - 1, its value is a power of two below 2^32)."""
    masks, reasons = base_active_masks(target)
    for n in target["nodes"]:
        if n["op"] == "onehot":
            masks[n["out"][0]] = ONEHOT_MASK
            reasons[n["out"][0]] = "one-hot flag word, a power of two below 2^32"
    return masks, reasons
