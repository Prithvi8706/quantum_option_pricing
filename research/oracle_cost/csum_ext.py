"""csum-aware graph evaluation and interval bounds, without editing the hash-pinned modules.

carry_save.py adds one graph op, csum: out_j = sum of args[terms_j] + constants_j (mod 2^72). Commit 77d0b0e4
taught ir.evaluate and interval_bounds.bound_graph to read it by editing both files, which broke the hash pins
on research/controlled_source_completion/ir.py (618 pins) and
research/limitation_program_20261001/interval_bounds.py (315 pins). This module leaves both files
byte-identical to their pinned versions and reads csum by lowering instead.

Lowering (lower()): every csum output j becomes a const node holding constants_j followed by a chain of
two-argument adds, one per listed term, in the listed order; the last add writes the original output value id.
New intermediate values get fresh ids after the graph's last id, so every original value keeps its id.

- evaluate(): the pinned ir.evaluate masks every add to the word width, so the chain gives the same word mod
  2^width as the one-step csum sum (two's-complement addition is associative mod 2^width). Exact, any input.
- bound_graph(): the pinned rule for add is safe(a + c, b + d), so the chain's last interval is
  safe(sum of lows + const, sum of highs + const) whenever no partial sum leaves the signed word range, which
  is the csum rule of 77d0b0e4. A partial sum that overflowed would give the full word (looser, still sound).
  check_bounds_equal() compares the two on a real graph; carry_save runs it on every graph it writes, so a
  difference stops the build instead of passing silently.

Graphs with no csum node go straight to the pinned functions, unchanged.

patched() temporarily points interval_bounds.bound_graph and ir.evaluate at the csum-aware versions, for code
that looks them up at call time (compact_parallel_v7's storage validators import bound_graph lazily).
"""
import contextlib

from research.controlled_source_completion import ir as IR
from research.limitation_program_20261001 import interval_bounds as IB

_PINNED_EVALUATE = IR.evaluate
_PINNED_BOUND_GRAPH = IB.bound_graph
CSUM_RULE = "signed endpoints with overflow fallback (multi-operand sum, lowered to an add chain)"


def has_csum(data):
    return any(n["op"] == "csum" for n in data["nodes"])


def lower(data):
    """Return (lowered graph, number of original value ids). The input graph is not changed."""
    n_values = sum(len(n["out"]) for n in data["nodes"])
    fresh = n_values
    nodes = []
    for n in data["nodes"]:
        if n["op"] != "csum":
            nodes.append(n)
            continue
        p = n["params"]
        assert len(p["terms"]) == len(p["constants"]) == len(n["out"]), "malformed csum node"
        for terms, c, out in zip(p["terms"], p["constants"], n["out"]):
            if not terms:
                nodes.append(dict(op="const", args=[], params=dict(value=c), out=[out]))
                continue
            acc = fresh
            fresh += 1
            nodes.append(dict(op="const", args=[], params=dict(value=c), out=[acc]))
            for k, i in enumerate(terms):
                dst = out if k == len(terms) - 1 else fresh
                if dst != out:
                    fresh += 1
                nodes.append(dict(op="add", args=[acc, n["args"][i]], params={}, out=[dst]))
                acc = dst
    lowered = dict(data)
    lowered["nodes"] = nodes
    return lowered, n_values


def evaluate(data, inputs, trace=False):
    """ir.evaluate that also reads csum (via lower()); identical to ir.evaluate on csum-free graphs."""
    if not has_csum(data):
        return _PINNED_EVALUATE(data, inputs, trace=trace)
    lowered, n_values = lower(data)
    if not trace:
        return _PINNED_EVALUATE(lowered, inputs)
    output, vals = _PINNED_EVALUATE(lowered, inputs, trace=True)
    return output, vals[:n_values]


def bound_graph(target):
    """interval_bounds.bound_graph that also reads csum (via lower()); bounds keyed by the original ids."""
    if not has_csum(target):
        return _PINNED_BOUND_GRAPH(target)
    lowered, n_values = lower(target)
    bounds, rules = _PINNED_BOUND_GRAPH(lowered)
    csum_outs = {o for n in target["nodes"] if n["op"] == "csum" for o in n["out"]}
    keep_b = {v: b for v, b in bounds.items() if v < n_values}
    keep_r = {v: (CSUM_RULE if v in csum_outs else r) for v, r in rules.items() if v < n_values}
    return keep_b, keep_r


def csum_reference_bounds(target, bounds):
    """The 77d0b0e4 csum rule, applied to given argument bounds: safe(sum lows + c, sum highs + c) per output."""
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


def check_bounds_equal(target):
    """Raise unless every csum output's lowered bound equals the 77d0b0e4 csum rule on the same argument bounds.

    Values downstream of a csum see only the csum output's bound, so equality at every csum output means the
    whole bound map equals what the edited interval_bounds.py gave. Returns the number of csum outputs checked.
    """
    bounds, _ = bound_graph(target)
    ref = csum_reference_bounds(target, bounds)
    bad = {v: (bounds[v], r) for v, r in ref.items() if tuple(bounds[v]) != tuple(r)}
    if bad:
        raise AssertionError(f"lowered csum bounds differ from the csum rule at {len(bad)} values: "
                             f"{list(bad.items())[:3]}")
    return len(ref)


@contextlib.contextmanager
def patched():
    """Point interval_bounds.bound_graph and ir.evaluate at the csum-aware versions for the duration."""
    saved = IB.bound_graph, IR.evaluate
    IB.bound_graph, IR.evaluate = bound_graph, evaluate
    try:
        yield
    finally:
        IB.bound_graph, IR.evaluate = saved

