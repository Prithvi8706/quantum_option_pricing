"""Copies charged (branch oracle-cost): the step 7 iterate depth and M with every CX fan-out copy
charged.

Until now the reaction-depth convention (c11.iterate_compile.toffoli_depth) made every CX free: a CX
merges the levels
of its two wires and only a CCX adds a layer. Fan-out copies ride on that: a wire that several
Toffolis read in the same
layer is first copied onto fresh wires, at no depth. This script prices those copies on the built
circuit.

What is a copy: a CX whose target holds |0> before it (it writes a copy of the control) or after it
(it erases one).
"Holds |0>" is decided exactly by step6_mbu.Tracker value labels, not by wire names. This catches
the step 2d and
step 3 doubling trees, the step 5 cut 3 prefix copies, the decoders and pool copies of steps 6 and
lever 2, and the
copy of a leaf's result into its out wires.

Schedule (all models): an ASAP schedule of each gate list under commutation. Each wire keeps the
finish time of its
last X-type use (CX or CCX target, X) and of its last Z-type use (CX or CCX control, CZ, phase); a
gate waits only for
opposite-type uses (H, MBU target and MX wait for both). A CCX takes one layer and needs its three
wires free of other
gates in that layer (v4's one Toffoli per qubit per layer). Every non-copy CX, CZ, X, H, MBU, MX and
classically
conditioned CZ takes no time, as in v4. Models:
  v4     the old count in list order (step6_mbu.depth / unlookup.depth), copies free. Reproduces
  unlookup.json.
  free   the commutation schedule, copies free (a check on list-order artefacts only; not a claim).
  multi  each copy is re-rooted at the wire that first held the value, so a fan-out written as a
  tree, chain or star
         is priced the same: one round from the root, one layer (one multi-target CNOT, lattice
         surgery). Copy layers
         never share a wire with a CCX layer.
  tree   as multi, but the i-th copy of a round lands ceil(log2(i + 1)) layers after the round
  starts (2-qubit CX
         doubling tree).
Batch argument fan-out (step5_schedule copy_rounds k, the most calls in one batch that read one
variable): k - 1
copies out and the same erased, each pass: multi 1 + 1 layers, tree 2 ceil(log2 k).
Leaves: forward pass with args as inputs and every other wire, outs included, |0> at entry; the same
depth serves the
inverse pass (copies into outs become erases; the depth with outs as inputs is stored as a check).
Lookup leaves use
their unlookup list in the inverse pass (lever 2). Batches are the step 6 schedule unchanged, not
re-optimised.
Known gap: an erase made from a different copy of the value than the one that wrote it is not
recognised by the
Tracker labels and is then counted as a free XOR, so the charged depths can only be low by those
gates, never high.
Run: python -m research.oracle_cost.copy_charged <step6_assemble_dir> <unlookup_dir or .../none>
<out.json>
"""

import json
import math
import sys
from pathlib import Path

import numpy as np

from research.oracle_cost import step6_mbu as M  # noqa: N812
from research.oracle_cost.lever_replay import CZC, MX
from research.oracle_cost.step2_reflection import make_tree_reflection
from research.oracle_cost.step5_selector import COEF, B, W, YB, build_csa_selector
from research.oracle_cost.unlookup import depth as _ul_depth, m_step7

ZERO = M.ZERO


def sched_depth(gates, qubits, io, mode):
    """(depth, copies, erases, no-op gates): ASAP schedule of the gate list under commutation
    (module docstring).

    Each wire keeps the finish time of its last X-type use (CX or CCX target, X, reset) and of its
    last Z-type use (CX
    or CCX control, CZ, phase). A gate starts no earlier than the last opposite-type use of each of
    its wires (an H,
    MBU target or MX waits for both). Gates of the same type on a wire commute, so list order alone
    does not delay
    them. A CCX takes one layer and needs its three wires free of other gates in that layer (v4: one
    Toffoli per
    qubit per layer). Every other gate takes no time, as in v4, except copies and erases when
    charged:
      a copy or erase CX is re-rooted at the wire that first held the copied value (its root), so a
      fan-out written as
      a doubling tree, a chain or a star is priced the same way: one round from the root. A round
      collects the
      copies from one root that are ready by its start layer. "multi": the round takes one layer
      (one multi-target
      CNOT). "tree": the i-th copy of a round lands ceil(log2(i + 1)) layers after the start (CX
      doubling tree).
      Copy layers never share a wire with a CCX layer."""
    tr = M.Tracker(qubits, io)
    lx = [0] * qubits
    lz = [0] * qubits
    occ = [dict() for _ in range(qubits)]  # layer -> "T" (CCX) or "C" (copy round)
    origin = {}  # value -> wire that first held it
    # label of a copy -> label of the value it copies (Tracker labels a copy as a new label)
    canon = {}

    def val(label):
        return canon.get(label, label)

    rnd = {}  # root wire -> [start layer, members]
    copies = erases = noop = 0

    def free_for_copy(w, t):
        return occ[w].get(t, "C") == "C"

    for kind, a, b, c in gates:
        if kind == 2:
            label = val(tr.cur[a])
            before = tr.cur[b]
            hit = tr.step(2, a, b, c)
            cp = False
            if hit is None:
                noop += 1
            elif before == ZERO:
                copies += 1
                cp = True
                canon[hit[2]] = label
            elif hit[2] == ZERO:
                erases += 1
                cp = True
            if mode == "free" or not cp:
                t = max(lx[a], lz[b])
                lz[a] = max(lz[a], t)
                lx[b] = max(lx[b], t)
                continue
            root = origin.get(label)
            if root is None or val(tr.cur[root]) != label or root == b:
                root = origin[label] = a
            ready = max(lx[root], lz[b])
            r = rnd.get(root)
            if r is not None and r[0] >= ready and free_for_copy(b, r[0]):
                r[1] += 1
            else:
                t = ready
                while not (free_for_copy(root, t) and free_for_copy(b, t)):
                    t += 1
                r = rnd[root] = [t, 1]
            step = 1 if mode == "multi" else math.ceil(math.log2(r[1] + 1))
            occ[root][r[0]] = "C"
            occ[b][r[0] + step - 1] = occ[b].get(r[0] + step - 1, "C")
            fin = r[0] + step
            lz[root] = max(lz[root], fin)
            lx[b] = max(lx[b], fin)
        elif kind == 3:
            if tr.step(3, a, b, c) is None:
                noop += 1
            t = max(lx[a], lx[b], lz[c])
            while t in occ[a] or t in occ[b] or t in occ[c]:
                t += 1
            occ[a][t] = "T"
            occ[b][t] = "T"
            occ[c][t] = "T"
            t += 1
            lz[a] = max(lz[a], t)
            lz[b] = max(lz[b], t)
            lx[c] = max(lx[c], t)
            origin.setdefault(tr.cur[c], c)
        elif kind == 1:
            tr.step(1, a, b, c)
            lx[a] = max(lx[a], lz[a])
            origin.setdefault(tr.cur[a], a)
        elif kind == 6:  # single-qubit phase
            lz[a] = max(lz[a], lx[a])
        elif kind in (5, CZC):
            t = max(lx[a], lx[b])
            lz[a] = max(lz[a], t)
            lz[b] = max(lz[b], t)
        elif kind == 4:  # H: the wire's value is no longer a classical label; orders both ways
            tr.cur[a] = tr.next
            tr.next += 1
            t = max(lx[a], lz[a])
            lx[a] = t
            lz[a] = t
        elif (
            kind == M.MBU
        ):  # measure c (which held a AND b) in X, phase fix-up on a, b; c reset to |0>
            t = max(lx[a], lx[b], lx[c], lz[c])
            lz[a] = max(lz[a], t)
            lz[b] = max(lz[b], t)
            lx[c] = t
            lz[c] = t
            tr.cur[c] = ZERO
        elif kind == MX:  # X-basis measure and reset
            t = max(lx[a], lz[a])
            lx[a] = t
            lz[a] = t
            tr.cur[a] = ZERO
        else:
            raise ValueError(f"unexpected gate kind {kind}")
        if kind == 2 and (mode == "free" or not cp) and hit is not None and tr.cur[b] not in origin:
            origin[tr.cur[b]] = b
    depth = max(max(lx), max(lz)) if qubits else 0
    return depth, copies, erases, noop


MODES = ("v4", "free", "multi", "tree")


def fanout_layers(k, mode):
    """Layers to fan an argument out to k readers in a batch (k - 1 copies) and erase it again, one
    pass."""
    if k <= 1 or mode in ("v4", "free"):
        return 0
    return 2 * (1 if mode == "multi" else math.ceil(math.log2(k)))


def all_modes(gates, qubits, io):
    out = {m: sched_depth(gates, qubits, io, m) for m in ("free", "multi", "tree")}
    return dict(v4=int(M.depth(gates, qubits)), **{m: v[0] for m, v in out.items()}), out["multi"][
        1:
    ]


def main(asm_dir, ul_dir, out):
    asm_dir, ul_dir = Path(asm_dir).resolve(), Path(ul_dir).resolve()
    source = json.loads((asm_dir / "source.json").read_text())
    schedule = json.loads((asm_dir / "schedule_capped.json").read_text())
    asm = json.loads((asm_dir / "step6_assemble.json").read_text())
    if (
        ul_dir.name == "none"
    ):  # no lever 2: the inverse pass reruns the forward lists (step 6 accounting)
        ul = dict(
            unlookup_leaves={},
            financial=asm["financial"],
            iterate=asm["iterate"],
            supply_depth=asm["supply_depth"],
        )
    else:
        ul = json.loads((ul_dir / "unlookup.json").read_text())
    target = json.loads((asm_dir / "target.json").read_text())
    leaves = asm_dir / "leaves"
    meta = {k: json.loads((leaves / f"{k}.json").read_text()) for k in source["library_keys"]}

    fwd, per_leaf = {}, {}
    for k, e in meta.items():
        g = np.load(leaves / e["gate_file"]).tolist()
        q = e["resources"]["qubits"]
        d, (cp, er, no) = all_modes(g, q, sorted({w for reg in e["args"] for w in reg}))
        assert d["free"] <= d["v4"], (k, d)
        # the same list with the out wires holding values at entry (the inverse pass): copies into
        # outs are not seen
        d_inv, _ = all_modes(g, q, sorted({w for reg in e["args"] + e["outs"] for w in reg}))
        fwd[k] = d
        per_leaf[k] = dict(
            op=e["op"], depth=d, depth_outs_as_inputs=d_inv, copies=cp, erases=er, noop=no
        )
    inv = dict(fwd)
    for k in ul["unlookup_leaves"]:
        e = json.loads((ul_dir / "unlookup" / f"{k}.json").read_text())
        g = np.load(ul_dir / "unlookup" / f"{k}.npy").tolist()
        d, (cp, er, no) = all_modes(
            g, e["qubits"], sorted({w for reg in e["args"] + e["outs"] for w in reg})
        )
        assert d["v4"] == _ul_depth(g, e["qubits"]) == e["toffoli_depth"], k
        inv[k] = d
        per_leaf[k].update(
            unlookup_depth=d, unlookup_copies=cp, unlookup_erases=er, unlookup_noop=no
        )

    calls = source["forward_calls"]
    fin = {m: 0 for m in MODES}
    fan = {m: 0 for m in MODES}
    for grp in schedule["groups"]:
        ks = [calls[i]["leaf"] for i in grp["call_indices"]]
        for m in MODES:
            f = fanout_layers(grp["copy_rounds"], m)
            fan[m] += 2 * f
            fin[m] += max(fwd[k][m] for k in ks) + f + max(inv[k][m] for k in ks) + f
    assert fin["v4"] == ul["financial"]["toffoli_depth"], (fin, ul["financial"])

    # selector (compute / flag / uncompute) and tree reflection, as written by step6_assemble
    p, regs = build_csa_selector(W, YB, COEF, B)
    sel = np.load(asm_dir / "selector_mbu.npy").tolist()
    sel_q = max(p.qubits, max(max(r[1:]) for r in sel) + 1)
    sel_io = sorted(set(regs["value"]) | set(regs["uniform"]) | {regs["flag"]})
    sd, sel_counts = all_modes(sel, sel_q, sel_io)
    n_rand = sum(nd["params"]["bits"] for nd in target["nodes"] if nd["op"] == "input") + B
    _, spec = make_tree_reflection(n_rand)
    ref = np.load(asm_dir / "reflection_mbu.npy").tolist()
    ref_q = max(spec["qubits"], max(max(r[1:]) for r in ref) + 1)
    rd, ref_counts = all_modes(ref, ref_q, sorted(set(spec["random"]) | {spec["control"]}))
    assert (sd["v4"], rd["v4"]) == (asm["selector"]["depth_mbu"], asm["reflection"]["depth_mbu"]), (
        sd,
        rd,
    )

    supply = ul["supply_depth"]
    res = dict(
        schema="oracle-cost-copy-charged-v2",
        asm=str(asm_dir),
        unlookup=str(ul_dir),
        models=dict(
            v4="v4 reaction depth in list order (step6_mbu.depth / unlookup.depth), every CX free",
            free="commutation-aware ASAP schedule, every CX free",
            multi="same schedule, each fan-out round from a root = 1 layer (multi-target CNOT); "
            "batch argument fan-out 1 layer out + 1 erase per pass",
            tree="same schedule, i-th copy of a round at ceil(log2(i + 1)) (2-qubit CX doubling "
            "tree); batch argument fan-out 2 ceil(log2 k) per pass",
        ),
        ccx=ul["iterate"]["ccx"],
        supply_depth=supply,
        by_model={},
    )
    for m in MODES:
        it = fin[m] + 2 * sd[m] + 1 + rd[m]
        res["by_model"][m] = dict(
            financial=fin[m],
            batch_fanout_layers=fan[m],
            selector=sd[m],
            reflection=rd[m],
            iterate=it,
            d_eff=max(it, supply),
            m_step7=m_step7(max(it, supply)),
        )
    assert res["by_model"]["v4"]["iterate"] == ul["iterate"]["toffoli_depth"], res["by_model"]["v4"]
    res["counts"] = dict(
        leaf_copies=sum(v["copies"] for v in per_leaf.values()),
        leaf_erases=sum(v["erases"] for v in per_leaf.values()),
        noop_gates=sum(v["noop"] + v.get("unlookup_noop", 0) for v in per_leaf.values()),
        selector=sel_counts,
        reflection=ref_counts,
        max_batch_readers=max(g["copy_rounds"] for g in schedule["groups"]),
    )
    res["leaves"] = per_leaf
    Path(out).write_text(json.dumps(res, indent=1, sort_keys=True, default=int) + "\n")
    print(
        json.dumps(
            {k: res[k] for k in ("ccx", "supply_depth", "by_model", "counts")},
            indent=1,
            default=int,
        )
    )


if __name__ == "__main__":
    main(*sys.argv[1:])
