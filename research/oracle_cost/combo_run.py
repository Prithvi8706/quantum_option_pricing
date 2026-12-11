"""Run any oracle_cost pipeline module on the C3 + S1 + E3 + A1 combination build (Dec 11) with no
edit to a file pinned in results/oracle_cost/m_lock/LOCKED.json.

    python -m research.oracle_cost.combo_run <module> [args...]

e.g. combo_run step6_mbu <dir> <out>, combo_run lock_m ... fused ..., combo_run combo_cuts ....
Needs ORACLE_COST_COMBO_D (the A1 constant D that `combo_cuts env` prints) and the locked selector
environment (ORACLE_COST_SELECTOR=183459,71,62, ORACLE_COST_SELECTOR_COEF=300); leave
ORACLE_COST_SELECTOR_BUILD unset or "ip" (the pinned step5_selector accepts only ip or fresh at
import; this wrapper then switches it to the fused builder).

Before the module is imported, this wrapper patches module attributes in memory only:

  csum_ext.evaluate / bound_graph / active_masks
      graphs with a combo op (combo_ext.has_combo) go through combo_ext; every other graph calls the
      original function unchanged. bound_graph results of combo graphs are cached by content hash
      (the storage check and the narrow check both bound the same graph).
  step5_selector.build_csa_selector, SELECTOR_BUILD
      "fused": combo_leaves.fused_selector(word_width, c, b, D), flag ^= [u < c (S + C - D)]. The
      registers carry value = S then C, so every module that prices or MBU-transforms the selector
      reads the whole value register as before.
  step4_narrow.narrow_validators
      the original context, with one more layer on the storage check: every combo leaf call is
      proved on bound_graph by combo_cuts.validate, then its input_contract is set aside like the
      narrow, csum, top-bit, barrier and clip leaves.
  lever_replay.exp_pairs / direct
      shift or ohshift nodes; a two-column table (E3) gives t = A0 + ((A1 * next chunk) >> 13).
  step6_assemble.selector
      the small exhaustive selector cases become fused cases over every (S, C, u).
  lock_m.selector_depths
      builder "fused" builds combo_leaves.fused_selector.
  lever_bias.envelope
      adds proofs.extra_floor_units_per_increment raw floors (C3) to the per-increment bound.

Every patch keeps the original behaviour for anything that is not part of the combination, so the
wrapper can also run the locked build (checked: see results/oracle_cost/m_lock/combo/COMBO.md).
"""

import contextlib
import hashlib
import json
import os
import random
import sys

import numpy as np

D = int(os.environ["ORACLE_COST_COMBO_D"])
assert os.environ.get("ORACLE_COST_SELECTOR_BUILD", "ip") == "ip", (
    "leave ORACLE_COST_SELECTOR_BUILD unset; combo_run switches the selector to the fused builder"
)

# ---------------------------------------------------------------- csum_ext
from research.oracle_cost import combo_ext  # noqa: E402
from research.oracle_cost import csum_ext as CE  # noqa: E402, N812

_EV, _BG, _AM = CE.evaluate, CE.bound_graph, CE.active_masks
_BG_CACHE = {}


def _fingerprint(target):
    return hashlib.sha256(
        json.dumps([target["nodes"], target["outputs"]], sort_keys=True).encode()
    ).hexdigest()


def evaluate(data, inputs, trace=False):
    if combo_ext.has_combo(data):
        return combo_ext.evaluate(data, inputs, trace, _EV)
    return _EV(data, inputs, trace=trace)


def bound_graph(target):
    if not combo_ext.has_combo(target):
        return _BG(target)
    key = _fingerprint(target)
    if key not in _BG_CACHE:
        _BG_CACHE.clear()
        _BG_CACHE[key] = combo_ext.bound_graph(target, _BG)
    return _BG_CACHE[key]


def active_masks(target):
    if combo_ext.has_combo(target):
        return combo_ext.active_masks(target, _AM)
    return _AM(target)


CE.evaluate, CE.bound_graph, CE.active_masks = evaluate, bound_graph, active_masks

# ---------------------------------------------------------------- step5_selector
from research.oracle_cost import step5_selector as SEL  # noqa: E402, N812
from research.oracle_cost.combo_leaves import fused_selector  # noqa: E402

SEL.SELECTOR_BUILD = "fused"
SEL.SELECTOR_D = D


def build_csa_selector(word_width, y_bits, c, b):
    """flag ^= [unsigned(uniform) < c (S + C - D)], every other wire restored; y_bits unused."""
    return fused_selector(word_width, c, b, D)


def check(p, regs, y, sel, c):
    s0 = SEL.basis(regs["S"], y + D) | SEL.basis(regs["uniform"], sel)
    s1 = p.run(s0)
    return ((s1 >> regs["flag"]) & 1) == int(sel < c * y) and (s1 & ~(1 << regs["flag"])) == s0


SEL.build_csa_selector, SEL.check = build_csa_selector, check

# ---------------------------------------------------------------- step4_narrow
from research.oracle_cost import step4_narrow as S4  # noqa: E402, N812

_NV = S4.narrow_validators


@contextlib.contextmanager
def narrow_validators(mapping, leaf_dir):
    from research.oracle_cost import combo_cuts as CC  # noqa: N812

    with _NV(mapping, leaf_dir) as V7:
        inner = V7._storage

        def storage(target, source, metadata):
            combo = {k for k, e in metadata.items() if CC.is_combo_entry(e)}
            proved = 0
            if combo:
                bounds, _ = bound_graph(target)
                nodes = [n for n in target["nodes"] if n["op"] != "input"]
                for node, call in zip(nodes, source["forward_calls"]):
                    if call["leaf"] in combo:
                        CC.validate(target, node, metadata[call["leaf"]], bounds)
                        proved += 1
            stripped = {
                k: ({x: y for x, y in e.items() if x != "input_contract"} if k in combo else e)
                for k, e in metadata.items()
            }
            res = inner(target, source, stripped)
            res["combo_calls_proved"] = proved
            return res

        V7._storage = storage
        try:
            yield V7
        finally:
            V7._storage = inner


S4.narrow_validators = narrow_validators

# ---------------------------------------------------------------- lever_replay
from research.oracle_cost import lever_replay as LR  # noqa: E402, N812

FB = LR.FB


def exp_pairs(target):
    """lever_replay.exp_pairs for shift and ohshift nodes."""
    nodes = target["nodes"]
    producer = {v: i for i, nd in enumerate(nodes) for v in nd["out"]}
    consumers = {}
    for i, nd in enumerate(nodes):
        for a in nd["args"]:
            consumers.setdefault(a, []).append(i)
    out = []
    for nd in nodes:
        if nd["op"] not in ("shift", "ohshift"):
            continue
        p = nd["args"][0]
        stack, seen, chunks, y = [producer[p]], set(), {}, set()
        while stack:
            j = stack.pop()
            if j in seen:
                continue
            seen.add(j)
            q = nodes[j]
            if (
                q["op"] == "bits"
                and not q["params"].get("signed", False)
                and q["params"]["shift"] < FB
            ):
                tab = None
                for c in consumers.get(q["out"][0], []):
                    if nodes[c]["op"] == "lookup":
                        tab = nodes[c]["params"]["table"]
                chunks[(q["params"]["shift"], q["params"]["width"])] = tab
                y.add(q["args"][0])
                continue
            stack.extend(producer[x] for x in q["args"])
        assert len(y) == 1 and chunks, (nd, chunks, y)
        out.append((p, y.pop(), sorted(((s, w, t) for (s, w), t in chunks.items()), reverse=True)))
    return out


def direct(yv, chunks, tables):
    """lever_replay.direct; a two-column table (A0, A1) and the next chunk b give
    A0 + ((A1 b) >> 13) (combo_cuts E3)."""
    f = yv & ((1 << FB) - 1)
    t, lin = None, None
    for s, w, tab in chunks:
        c = (f >> s) & ((1 << w) - 1)
        if tab and len(tables[tab][c]) == 2:
            t, lin = tables[tab][c]
            continue
        if lin is not None and not tab:
            t, lin = t + ((lin * c) >> 13), None
            continue
        v = tables[tab][c][0] if tab else c
        t = v if t is None else t + ((t * v) >> FB)
    assert lin is None
    return t


LR.exp_pairs, LR.direct, LR.narrow_validators, LR.evaluate = (
    exp_pairs,
    direct,
    narrow_validators,
    evaluate,
)

# ---------------------------------------------------------------- step6_assemble
from research.oracle_cost import step6_assemble as SA  # noqa: E402, N812

SA.build_csa_selector = build_csa_selector
M = SA.M
FUSED_SMALL = [(3, 3, 6, 5), (3, 13, 8, 9), (4, 11, 9, 20), (3, 211, 11, 4), (4, 5, 7, 0)]


def fused_small():
    """Every small fused selector MBU-rewritten and checked on all (S, C, u) at once:
    flag = [u < c (S + C - D)], every other wire restored (the shape of step6_assemble.selector's
    small cases)."""
    small = []
    for nw, c, b, d in FUSED_SMALL:
        p, regs = fused_selector(nw, c, b, d)
        g = np.asarray(SEL.rows(p), dtype=np.int32)
        io = list(regs["value"]) + list(regs["uniform"]) + [regs["flag"]]
        new, qn, st = M.transform(g, p.qubits, io)
        proof = M.static_check(new, qn, io, ref=(g, p.qubits))
        cases = [(x, y, s) for x in range(1 << nw) for y in range(1 << nw) for s in range(1 << b)]
        full = (1 << len(cases)) - 1
        init = {}
        for j, w in enumerate(regs["S"]):
            init[w] = sum(((x >> j) & 1) << n for n, (x, _, _) in enumerate(cases))
        for j, w in enumerate(regs["C"]):
            init[w] = sum(((y >> j) & 1) << n for n, (_, y, _) in enumerate(cases))
        for j, w in enumerate(regs["uniform"]):
            init[w] = sum(((s >> j) & 1) << n for n, (_, _, s) in enumerate(cases))
        want = sum(int(s < c * (x + y - d)) << n for n, (x, y, s) in enumerate(cases))
        ok = proof["unproved_clean_wires"] == 0 and proof["io_wires_differing"] == 0
        rng = random.Random(len(small))
        for draw in (lambda: rng.getrandbits(1), lambda: 0, lambda: 1):
            bits, sign, bad = M.lanes([tuple(r) for r in new.tolist()], qn, init, draw, full=full)
            ok &= (
                bits[regs["flag"]] == want and sign == 0 and bad == 0 and not any(bits[p.qubits :])
            )
            ok &= all(bits[w] == init.get(w, 0) for w in range(p.qubits) if w != regs["flag"])
        small.append(
            dict(
                args=(nw, c, b, d),
                cases=len(cases),
                ok=bool(ok),
                ccx=st["ccx"],
                ccx_mbu=st["ccx_mbu"],
            )
        )
    return small


def selector():
    """step6_assemble.selector for the fused selector: fused_small() in place of the C11-shaped
    small cases; the production selector is MBU-rewritten, statically proved and lane-checked
    exactly as the original does."""
    small = fused_small()
    p, regs = build_csa_selector(SA.W, SA.YB, SA.COEF, SA.B)
    g = np.asarray(SEL.rows(p), dtype=np.int32)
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
            depth=int(SA.leaf_toffoli_depth(g, p.qubits)),
            depth_mbu=int(M.depth(new.tolist(), qn)),
            selector_build="fused",
            selector_D=D,
        ),
    )


SA.selector = selector

# ---------------------------------------------------------------- lock_m
from research.oracle_cost import lock_m as LM  # noqa: E402, N812

_SD = LM.selector_depths


def selector_depths(asm_dir, c, b, yb, builder):
    """lock_m.selector_depths; builder "fused" builds combo_leaves.fused_selector (the original
    takes any builder other than ip as build_csa_selector_fresh, which is swapped for the call)."""
    if builder != "fused":
        return _SD(asm_dir, c, b, yb, builder)
    saved = LM.build_csa_selector_fresh
    LM.build_csa_selector_fresh = lambda nw, y, cc, bb: fused_selector(nw, cc, bb, D)
    try:
        return _SD(asm_dir, c, b, yb, builder)
    finally:
        LM.build_csa_selector_fresh = saved


LM.selector_depths = selector_depths

# ---------------------------------------------------------------- lever_bias
from fractions import Fraction  # noqa: E402

from research.oracle_cost import lever_bias as LB  # noqa: E402, N812

_ENV = LB.envelope


def envelope(proofs):
    per, init, B = _ENV(proofs)
    extra = Fraction(proofs.get("extra_floor_units_per_increment", 0))
    return per + extra * LB.LN2_HI * LB.A2A.EPS, init, B


LB.envelope = envelope

# ---------------------------------------------------------------- run
if __name__ == "__main__":
    import importlib

    module, args = sys.argv[1], sys.argv[2:]
    mod = importlib.import_module(f"research.oracle_cost.{module}")
    if module == "phase_oracle":
        if args[0] == "price":
            mod.price(*args[1:])
        else:
            raise SystemExit(
                "combo_run phase_oracle: price only (the fused phase check is combo_checks)"
            )
    elif module == "combo_cuts" and args[0] in ("env", "splice"):
        if args[0] == "env":
            print(mod.selector_d(args[1]))
        else:
            mod.splice(*args[1:4])
    else:
        mod.main(*args)
