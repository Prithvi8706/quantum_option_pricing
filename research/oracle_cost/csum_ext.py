"""Graph evaluation, interval bounds and storage masks for the oracle-cost ops (csum, clip,
allflags), without
editing the hash-pinned modules.

carry_save.py adds one graph op, csum: out_j = sum of args[terms_j] + constants_j (mod 2^72). Commit
77d0b0e4
taught ir.evaluate and interval_bounds.bound_graph to read it by editing both files, which broke the
hash pins
on research/controlled_source_completion/ir.py (618 pins) and
research/limitation_program_20261001/interval_bounds.py (315 pins). This module leaves both files
byte-identical to their pinned versions and reads csum by lowering instead.

Lowering (lower()): every csum output j becomes a const node holding constants_j followed by a chain
of
two-argument adds, one per listed term, in the listed order; the last add writes the original output
value id.
New intermediate values get fresh ids after the graph's last id, so every original value keeps its
id.

- evaluate(): the pinned ir.evaluate masks every add to the word width, so the chain gives the same
  word mod
  2^width as the one-step csum sum (two's-complement addition is associative mod 2^width). Exact,
  any input.
- bound_graph(): the pinned rule for add is safe(a + c, b + d), so the chain's last interval is
  safe(sum of lows + const, sum of highs + const) whenever no partial sum leaves the signed word
  range, which
  is the csum rule of 77d0b0e4. A partial sum that overflowed would give the full word (looser,
  still sound).
  check_bounds_equal() compares the two on a real graph; carry_save runs it on every graph it
  writes, so a
  difference stops the build instead of passing silently.

Graphs with no csum node go straight to the pinned functions, unchanged.

The tail cuts (tail_cuts.py, Dec 7) add two more ops and one bound rule. Commit 17115eff on
oracle-cost put them in
ir.py, interval_bounds.py and compact_storage.py (314 pins on its 77d0b0e4 bytes); here they are
lowered too, so
all three files stay pinned:

- clip {lo, hi}: max(x, lo) = select(lt(x, lo), lo, x), then min(m, hi) = select(lt(m, hi), m, hi).
  The pinned
  evaluate gives min(max(x, lo), hi) exactly; the pinned same-SSA min/max select rule gives the
  monotone clamp
  of x's interval, which is the 17115eff clip rule.
- allflags {flags: n, nonneg: m}: acc = 1; acc = select(f, acc, 0) for each flag (bit 0, as
  ir.evaluate reads a
  select's flag); acc = select(lt(z, 0), 0, acc) for each nonneg argument. Exact; interval [0, 1] in
  general.
- the merge rule (select(af, z, 0) with af an allflags and z one of its nonneg arguments has
  interval
  [0, max(0, hi z)]): lowered as select(af, positive(z), 0). When af is 1, z >= 0, so positive(z) =
  z and the
  value is unchanged; the pinned rules give union([max(0, lo z), max(0, hi z)], [0, 0]) = [0, max(0,
  hi z)].
  Lowered only when the third argument is the literal 0, which is how tail_cuts writes it.
check_bounds_equal() compares every csum, clip, allflags and merged select output with the 17115eff
rule on the
same argument bounds, so a lowering that differs anywhere (for example a flag proved always 1) stops
the build.

active_masks() (compact_storage's storage masks): 17115eff gave allflags the mask 1 and left csum
and clip on the
full-word fallback. Here allflags alone is lowered (its select chain has mask 1; merged selects are
not lowered) and csum
and clip stay unknown ops, so the masks equal 17115eff's.

patched() temporarily points interval_bounds.bound_graph, ir.evaluate and the storage masks at the
extended versions, for code
that looks them up at call time (compact_parallel_v7's storage validators import bound_graph
lazily).
"""

import contextlib

from research.controlled_source_completion import compact_storage as CST  # noqa: N812
from research.controlled_source_completion import compact_parallel_v7 as V7  # noqa: N812
from research.controlled_source_completion import ir as IR  # noqa: N812
from research.limitation_program_20261001 import interval_bounds as IB  # noqa: N812

_PINNED_EVALUATE = IR.evaluate
_PINNED_BOUND_GRAPH = IB.bound_graph
_PINNED_ACTIVE_MASKS = CST.active_masks
CSUM_RULE = "signed endpoints with overflow fallback (multi-operand sum, lowered to an add chain)"
RULES = dict(
    csum=CSUM_RULE,
    clip="monotone clamp (lowered to same-SSA max then min)",
    allflags="boolean (lowered to a select chain)",
)
MERGE_RULE = "branch union with the merged sign (lowered through positive)"


def has_csum(data):
    return any(n["op"] == "csum" for n in data["nodes"])


EXT_OPS = ("csum", "clip", "allflags", "merge")


def _merged_selects(data):
    """Ids of select nodes (index in data['nodes']) that 17115eff's merge rule covers, lowered with
    positive()."""
    producers = {o: n for n in data["nodes"] for o in n["out"]}
    out = set()
    for k, n in enumerate(data["nodes"]):
        if n["op"] != "select":
            continue
        gate = producers.get(n["args"][0])
        third = producers.get(n["args"][2])
        if (
            gate is not None
            and gate["op"] == "allflags"
            and n["args"][1] in gate["args"][gate["params"]["flags"] :]
            and third is not None
            and third["op"] == "const"
            and third["params"]["value"] == 0
        ):
            out.add(k)
    return out


def needs_lowering(data, ops=EXT_OPS):
    return any(n["op"] in ops for n in data["nodes"])  # a merged select needs an allflags node


def lower(data, ops=EXT_OPS):
    """Return (lowered graph, number of original value ids). The input graph is not changed. Only
    the ops listed
    are lowered ("merge" lowers the merged selects); other ops are kept as they are."""
    n_values = sum(len(n["out"]) for n in data["nodes"])
    fresh = [n_values]

    def new():
        fresh[0] += 1
        return fresh[0] - 1

    merged = _merged_selects(data) if "merge" in ops else set()
    nodes = []
    for k, n in enumerate(data["nodes"]):
        op, p = n["op"], n["params"]
        if op == "csum" and "csum" in ops:
            assert len(p["terms"]) == len(p["constants"]) == len(n["out"]), "malformed csum node"
            for terms, c, out in zip(p["terms"], p["constants"], n["out"]):
                if not terms:
                    nodes.append(dict(op="const", args=[], params=dict(value=c), out=[out]))
                    continue
                acc = new()
                nodes.append(dict(op="const", args=[], params=dict(value=c), out=[acc]))
                for t, i in enumerate(terms):
                    dst = out if t == len(terms) - 1 else new()
                    nodes.append(dict(op="add", args=[acc, n["args"][i]], params={}, out=[dst]))
                    acc = dst
        elif op == "clip" and "clip" in ops:
            assert p["lo"] < p["hi"] and len(n["args"]) == 1 and len(n["out"]) == 1, (
                "malformed clip node"
            )
            x = n["args"][0]
            c_lo, f_lo, m, c_hi, f_hi = new(), new(), new(), new(), new()
            nodes += [
                dict(op="const", args=[], params=dict(value=p["lo"]), out=[c_lo]),
                dict(op="lt", args=[x, c_lo], params={}, out=[f_lo]),
                dict(op="select", args=[f_lo, c_lo, x], params={}, out=[m]),
                dict(op="const", args=[], params=dict(value=p["hi"]), out=[c_hi]),
                dict(op="lt", args=[m, c_hi], params={}, out=[f_hi]),
                dict(op="select", args=[f_hi, m, c_hi], params={}, out=n["out"]),
            ]
        elif op == "allflags" and "allflags" in ops:
            nf = p["flags"]
            assert (
                len(n["args"]) == nf + p.get("nonneg", len(n["args"]) - nf) and len(n["out"]) == 1
            ), "malformed allflags node"
            zero, acc = new(), new()
            nodes += [
                dict(op="const", args=[], params=dict(value=0), out=[zero]),
                dict(op="const", args=[], params=dict(value=1), out=[acc]),
            ]
            steps = [("flag", a) for a in n["args"][:nf]] + [("nonneg", a) for a in n["args"][nf:]]
            for t, (kind, a) in enumerate(steps):
                dst = n["out"][0] if t == len(steps) - 1 else new()
                if kind == "flag":
                    nodes.append(dict(op="select", args=[a, acc, zero], params={}, out=[dst]))
                else:
                    neg = new()
                    nodes += [
                        dict(op="lt", args=[a, zero], params={}, out=[neg]),
                        dict(op="select", args=[neg, zero, acc], params={}, out=[dst]),
                    ]
                acc = dst
            if not steps:
                nodes.append(dict(op="add", args=[acc, zero], params={}, out=n["out"]))
        elif k in merged:
            pz = new()
            nodes += [
                dict(op="positive", args=[n["args"][1]], params={}, out=[pz]),
                dict(op="select", args=[n["args"][0], pz, n["args"][2]], params=p, out=n["out"]),
            ]
        else:
            nodes.append(n)
    lowered = dict(data)
    lowered["nodes"] = nodes
    return lowered, n_values


def evaluate(data, inputs, trace=False):
    """ir.evaluate that also reads csum, clip and allflags (via lower()); identical to ir.evaluate
    on graphs
    without them."""
    if not needs_lowering(data):
        return _PINNED_EVALUATE(data, inputs, trace=trace)
    lowered, n_values = lower(data)
    if not trace:
        return _PINNED_EVALUATE(lowered, inputs)
    output, vals = _PINNED_EVALUATE(lowered, inputs, trace=True)
    return output, vals[:n_values]


def bound_graph(target):
    """interval_bounds.bound_graph that also reads csum, clip and allflags (via lower()); bounds
    keyed by the
    original ids."""
    if not needs_lowering(target):
        return _PINNED_BOUND_GRAPH(target)
    lowered, n_values = lower(target)
    bounds, rules = _PINNED_BOUND_GRAPH(lowered)
    named = {o: RULES[n["op"]] for n in target["nodes"] if n["op"] in RULES for o in n["out"]}
    named.update(
        {o: MERGE_RULE for k in _merged_selects(target) for o in target["nodes"][k]["out"]}
    )
    keep_b = {v: b for v, b in bounds.items() if v < n_values}
    keep_r = {v: named.get(v, r) for v, r in rules.items() if v < n_values}
    return keep_b, keep_r


def csum_reference_bounds(target, bounds):
    """The 77d0b0e4 csum rule, applied to given argument bounds: safe(sum lows + c, sum highs + c)
    per output."""
    width = target["width"]
    sign = 1 << (width - 1)
    full = (-sign, sign - 1)
    ref = {}
    for n in target["nodes"]:
        if n["op"] != "csum":
            continue
        p = n["params"]
        for terms, c, out in zip(p["terms"], p["constants"], n["out"]):
            lo = sum(bounds[n["args"][i]][0] for i in terms) + c
            hi = sum(bounds[n["args"][i]][1] for i in terms) + c
            ref[out] = (lo, hi) if -sign <= lo <= hi < sign else full
    return ref


def tail_reference_bounds(target, bounds):
    """17115eff's clip, allflags and merge rules, applied to given argument bounds."""
    ref = {}
    for k, n in enumerate(target["nodes"]):
        if n["op"] == "clip":
            lo, hi = n["params"]["lo"], n["params"]["hi"]
            ref[n["out"][0]] = tuple(min(max(e, lo), hi) for e in bounds[n["args"][0]])
        elif n["op"] == "allflags":
            ref[n["out"][0]] = (0, 1)
    for k in _merged_selects(target):
        n = target["nodes"][k]
        if tuple(bounds[n["args"][2]]) == (0, 0):
            ref[n["out"][0]] = (0, max(0, bounds[n["args"][1]][1]))
    return ref


def check_bounds_equal(target):
    """Raise unless every csum, clip, allflags and merged select output's lowered bound equals the
    rule that
    77d0b0e4 (csum) and 17115eff (the rest) put in interval_bounds.py, on the same argument bounds.

    Values downstream see only these outputs' bounds, so equality at every one of them means the
    whole bound map
    equals what the edited interval_bounds.py gave. Returns the number of outputs checked.
    """
    bounds, _ = bound_graph(target)
    ref = csum_reference_bounds(target, bounds)
    ref.update(tail_reference_bounds(target, bounds))
    bad = {v: (bounds[v], r) for v, r in ref.items() if tuple(bounds[v]) != tuple(r)}
    if bad:
        raise AssertionError(
            f"lowered bounds differ from the edited-file rules at {len(bad)} values: "
            f"{list(bad.items())[:3]}"
        )
    return len(ref)


def active_masks(target):
    """compact_storage.active_masks with 17115eff's allflags mask (1); csum and clip keep the
    full-word fallback."""
    if not needs_lowering(target, ("allflags",)):
        return _PINNED_ACTIVE_MASKS(target)
    lowered, n_values = lower(target, ("allflags",))
    masks, reasons = _PINNED_ACTIVE_MASKS(lowered)
    outs = {o for n in target["nodes"] if n["op"] == "allflags" for o in n["out"]}
    return (
        {v: m for v, m in masks.items() if v < n_values},
        {
            v: ("AND of flags is exactly 0 or 1 (lowered)" if v in outs else r)
            for v, r in reasons.items()
            if v < n_values
        },
    )


@contextlib.contextmanager
def patched():
    """Point interval_bounds.bound_graph, ir.evaluate and the storage masks
    (compact_storage.active_masks and the
    name compact_parallel_v7 imported) at the extended versions for the duration."""
    saved = IB.bound_graph, IR.evaluate, CST.active_masks, V7.active_masks
    IB.bound_graph, IR.evaluate, CST.active_masks, V7.active_masks = (
        bound_graph,
        evaluate,
        active_masks,
        active_masks,
    )
    try:
        yield
    finally:
        IB.bound_graph, IR.evaluate, CST.active_masks, V7.active_masks = saved
