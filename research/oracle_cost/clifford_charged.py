"""Clifford-charged depth (branch oracle-cost, review fixes of Dec 7): a stricter schedule than
copy_charged.

Two findings of the Dec 7 review of copy_charged.py (commit 77d0b0e4) are fixed here, in a new
module, so the existing
copy_charged numbers stay reproducible:

1. "tree" price: copy_charged.sched_depth marks the root and the copies of a CX doubling tree busy
only in the round's
   first layer, so a Toffoli can use them while the tree is still copying from them (review: a
   5-gate example
   reported depth 2 where any valid schedule needs 3). Here a tree round of k copies from root r
   spans
   L(k) = ceil(log2(k + 1)) layers; copy i (1-based) lands at start + ceil(log2(i + 1)); the root is
   busy for the
   whole span and copy i is busy from its landing layer to the end of the span (it forwards copies).
   A copy joins an
   open round only if every one of those layers is still free on every wire concerned; otherwise a
   new round starts.
2. "copies charged" charged only CX copies onto |0> and their erases; every other 2-qubit Clifford
was free. Here
   charge="all" also charges every other CX, every CZ (kind 5), every classically chosen CZ of the
   unlookup (kind 9)
   and the CZ(a, b) fix-up of each measured uncompute (kind 7, charged always although it is needed
   only when the
   X measurement gives 1). Each takes one layer on both its wires. Gates of one kind that share
   their first wire
   (CX control, or the first operand of a CZ) and are ready by a star's layer merge into that star:
   "multi" price,
   one layer for the star (one multi-target CNOT or CZ by lattice surgery); "tree" price, the i-th
   member lands
   ceil(log2(i + 1)) layers in, with the same busy rule as copies.
charge="copies" keeps copy_charged's definition of what is charged (only copies and erases), with
fix 1 applied.
Single-qubit gates (X, H, phase) and measurements (MX, the X measurement of an MBU) stay free, as in
v4.

Why both: in Litinski's time-optimal Pauli-based computation every Clifford is commuted past the
non-Clifford
measurements and costs no time (v4's reaction-depth convention). charge="copies" adds only the cost
of reading one
value in many places at once. charge="all" is a pessimistic circuit-model bound, not a convention of
the papers.

Run: python -m research.oracle_cost.clifford_charged <step6_assemble_dir> <unlookup_dir or .../none>
<out.json>
"""

import math


from research.oracle_cost import step6_mbu as M  # noqa: N812
from research.oracle_cost.lever_replay import CZC, MX

ZERO = M.ZERO
CZ = 5
PRICES = ("multi", "tree")
CHARGES = ("copies", "all")


def land(i, price):
    """Layer offset at which the i-th member (1-based) of a round lands."""
    return 1 if price == "multi" else math.ceil(math.log2(i + 1))


class _Round:
    __slots__ = ("start", "hub", "members", "end", "hub_tag")

    def __init__(self, start, hub, tag):
        self.start, self.hub, self.members, self.end, self.hub_tag = start, hub, [], start, tag


def sched_depth(gates, qubits, io, price="multi", charge="copies"):
    """(depth, stats): ASAP schedule under commutation (as copy_charged.sched_depth) with the fixed
    round rule.

    Each wire keeps the finish time of its last X-type use (CX or CCX target, X) and of its last
    Z-type use (CX or
    CCX control, CZ, phase). A gate starts no earlier than the last opposite-type use of each of its
    wires; an H,
    MBU target or MX waits for both. occ[w] maps a layer to "T" (a Toffoli) or a round id; a CCX
    needs its three
    wires free of anything in its layer, a round member needs its wires free of Toffolis and of
    other rounds in each
    layer of its span.
    """
    assert price in PRICES and charge in CHARGES
    tr = M.Tracker(qubits, io)
    lx = [0] * qubits
    lz = [0] * qubits
    occ = [dict() for _ in range(qubits)]
    origin, canon = {}, {}
    rounds = {}  # (kind tag, hub wire) -> open _Round
    rid = [0]
    st = dict(copies=0, erases=0, other_cx=0, cz=0, czc=0, mbu_fixup=0, noop=0, rounds=0, members=0)

    def val(label):
        return canon.get(label, label)

    def free(w, lo, hi, tag):
        o = occ[w]
        return all(o.get(t, tag) == tag for t in range(lo, hi))

    def mark(w, lo, hi, tag):
        o = occ[w]
        for t in range(lo, hi):
            o[t] = tag

    def join(key, hub, tgt, ready):
        """Place one 2-qubit op hub -> tgt in a round keyed by key; returns the layer after it
        lands."""
        r = rounds.get(key)
        if r is not None and r.start >= ready:
            k = len(r.members) + 1
            off = land(k, price)
            end = max(r.end, r.start + off)
            # The hub and every member already hold this round's tag up to r.end, and a cell
            # holding a round's tag can only be marked again by that round, so only [r.end, end)
            # needs checking for them (the same result as checking from r.start, without the
            # quadratic rescan).
            grow = end > r.end
            ok = (
                free(hub, r.end, end, r.hub_tag)
                and free(tgt, r.start + off - 1, end, r.hub_tag)
                and (not grow or all(free(m, r.end, end, r.hub_tag) for m, _ in r.members))
            )
            if ok:
                if grow:
                    mark(hub, r.end, end, r.hub_tag)
                    for m, _ in r.members:
                        mark(m, r.end, end, r.hub_tag)
                r.members.append((tgt, off))
                mark(tgt, r.start + off - 1, end, r.hub_tag)
                r.end = end
                st["members"] += 1
                return r.start + off, end
        rid[0] += 1
        tag = ("R", rid[0])
        t = ready
        while not (free(hub, t, t + 1, None) and free(tgt, t, t + 1, None)):
            t += 1
        r = _Round(t, hub, tag)
        r.members.append((tgt, 1))
        r.end = t + 1
        mark(hub, t, t + 1, tag)
        mark(tgt, t, t + 1, tag)
        rounds[key] = r
        st["rounds"] += 1
        st["members"] += 1
        return t + 1, t + 1

    for kind, a, b, c in gates:
        if kind == 2:
            label = val(tr.cur[a])
            before = tr.cur[b]
            hit = tr.step(2, a, b, c)
            cp = False
            if hit is None:
                st["noop"] += 1
            elif before == ZERO:
                st["copies"] += 1
                cp = True
                canon[hit[2]] = label
            elif hit[2] == ZERO:
                st["erases"] += 1
                cp = True
            if hit is None or not (cp or charge == "all"):
                t = max(lx[a], lz[b])
                lz[a] = max(lz[a], t)
                lx[b] = max(lx[b], t)
                if hit is not None and tr.cur[b] not in origin:
                    origin[tr.cur[b]] = b
                continue
            if cp:
                root = origin.get(label)
                if root is None or val(tr.cur[root]) != label or root == b:
                    root = origin[label] = a
                key = ("copy", root)
            else:
                st["other_cx"] += 1
                root = a
                key = ("cx", a)
            ready = max(lx[root], lz[b])
            fin, end = join(key, root, b, ready)
            lz[root] = max(lz[root], end)
            lx[b] = max(lx[b], fin)
            lz[b] = max(lz[b], end)
            if not cp and tr.cur[b] not in origin:
                origin[tr.cur[b]] = b
        elif kind == 3:
            if tr.step(3, a, b, c) is None:
                st["noop"] += 1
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
        elif kind == 6:
            lz[a] = max(lz[a], lx[a])
        elif kind in (CZ, CZC):
            ready = max(lx[a], lx[b])
            if charge == "all":
                st["cz" if kind == CZ else "czc"] += 1
                fin, end = join(("cz", a), a, b, ready)
                lz[a] = max(lz[a], end)
                lz[b] = max(lz[b], end)
            else:
                lz[a] = max(lz[a], ready)
                lz[b] = max(lz[b], ready)
        elif kind == 4:
            tr.cur[a] = tr.next
            tr.next += 1
            t = max(lx[a], lz[a])
            lx[a] = t
            lz[a] = t
        elif kind == M.MBU:  # X-measure c (free), then CZ(a, b) fix-up after the outcome
            t = max(lx[a], lx[b], lx[c], lz[c])
            lx[c] = t
            lz[c] = t
            tr.cur[c] = ZERO
            if charge == "all":
                st["mbu_fixup"] += 1
                fin, end = join(("cz", a), a, b, t)
                lz[a] = max(lz[a], end)
                lz[b] = max(lz[b], end)
            else:
                lz[a] = max(lz[a], t)
                lz[b] = max(lz[b], t)
        elif kind == MX:
            t = max(lx[a], lz[a])
            lx[a] = t
            lz[a] = t
            tr.cur[a] = ZERO
        else:
            raise ValueError(f"unexpected gate kind {kind}")
    depth = max(max(lx), max(lz)) if qubits else 0
    return depth, st


def all_models(gates, qubits, io):
    out = {}
    for ch in CHARGES:
        for pr in PRICES:
            out[f"{pr}_{ch}"] = sched_depth(gates, qubits, io, pr, ch)
    return {k: v[0] for k, v in out.items()}, {k: v[1] for k, v in out.items()}
