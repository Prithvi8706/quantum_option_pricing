"""Opt-in reaction charge for measurement-dependent corrections (12 Dec 2026).

The historical depth models (step6_mbu.depth for v4, copy_charged.sched_depth for "free",
clifford_charged.sched_depth for "multi" and "tree") apply a correction that depends on a
measurement outcome in the same layer as the measurement:

  * MBU (kind 7): X-measure t, then CZ(a, b) only if the outcome is 1. The repo sets
    lz[a], lz[b] = t (clifford_charged.py:226-238, copy_charged.py:181-188).
  * Table undo (kinds 8 and 9, unlookup.py): MX of every output bit, then CZC(F, G) chosen from the
    outcome vector m. The repo starts each CZC at max(lx[F], lx[G]) and never waits for the MX
    (clifford_charged.py:210-219, copy_charged.py:170).

A CCX in these schedulers costs one layer because its result is usable only after its own
measurement-dependent correction is known (one reaction; see
results/oracle_cost/m_lock/REACTION_TIME.md).
This module charges the two corrections above the same way, as an opt-in switch, so every existing
price reproduces exactly with the switch off:

  react="off"  the repo's rule (checked equal to the pinned schedulers on every leaf; react_price).
  react="mbu"  an MBU's fix-up is known one layer after its X measurement: lz[a], lz[b] >= t + 1.
               A later Z-type use of a or b (CCX or CX control, CZ, phase) commutes with the CZ and
               still does not wait; a later X-type use (CCX or CX target, H, the X measurement of a
               or b in the next MBU, MX) waits one layer, exactly as after a CCX.
  react="all"  "mbu" plus the table undo: a CZC is chosen from the MX outcomes, so it starts no
               earlier than one layer after the last MX before it in the gate list (one table per
               unlookup leaf; its CZC depend on the parity of m & T[a], so on its MX outcomes).

Corrections decided by measurements in the same layer share that one reaction (they are applied in
parallel), and the clocks allow ordinary Z-type uses to commute. Affine propagation through
copy erasure could save further layers. The measured target is assumed immediately reusable.

Only the timing of corrections changes. Gate lists, Toffoli counts, qubits, the T supply and the
step-7 window overhead are untouched.

Models: "free" (copy_charged free with the switch), "multi" and "tree" (clifford_charged
charge="copies" with the switch), "multi_all" and "tree_all" (charge="all" with the switch).
The original copy and Clifford schedulers remain historical controls.
"""

from research.oracle_cost import step6_mbu as M  # noqa: N812
from research.oracle_cost.clifford_charged import CZ, _Round, land
from research.oracle_cost.lever_replay import CZC, MX

ZERO = M.ZERO
REACTS = ("off", "mbu", "all")


def free_depth(gates, qubits, io, react="off"):
    """copy_charged.sched_depth(mode="free") with the reaction switch. Returns the depth."""
    assert react in REACTS
    lx = [0] * qubits
    lz = [0] * qubits
    occ = [dict() for _ in range(qubits)]
    fix = 1 if react != "off" else 0
    mx_done = 0
    for kind, a, b, c in gates:
        if kind == 2:
            t = max(lx[a], lz[b])
            lz[a] = max(lz[a], t)
            lx[b] = max(lx[b], t)
        elif kind == 3:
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
        elif kind == 1:
            lx[a] = max(lx[a], lz[a])
        elif kind == 6:
            lz[a] = max(lz[a], lx[a])
        elif kind in (5, CZC):
            t = max(lx[a], lx[b])
            if kind == CZC and react == "all":
                t = max(t, mx_done)
            lz[a] = max(lz[a], t)
            lz[b] = max(lz[b], t)
        elif kind == 4:
            t = max(lx[a], lz[a])
            lx[a] = t
            lz[a] = t
        elif kind == M.MBU:
            t = max(lx[a], lx[b], lx[c], lz[c])
            lz[a] = max(lz[a], t + fix)
            lz[b] = max(lz[b], t + fix)
            lx[c] = t
            lz[c] = t
        elif kind == MX:
            t = max(lx[a], lz[a])
            lx[a] = t
            lz[a] = t
            mx_done = max(mx_done, t + 1)
        else:
            raise ValueError(f"unexpected gate kind {kind}")
    return max(max(lx), max(lz)) if qubits else 0


def sched_depth(gates, qubits, io, price="multi", charge="copies", react="off"):
    """clifford_charged.sched_depth with the reaction switch. Returns (depth, stats).

    With react="off" this is the pinned scheduler line for line; the only additions are the
    `fix` offset on an MBU's fix-up and the MX wait of a CZC.
    """
    assert price in ("multi", "tree") and charge in ("copies", "all") and react in REACTS
    tr = M.Tracker(qubits, io)
    lx = [0] * qubits
    lz = [0] * qubits
    occ = [dict() for _ in range(qubits)]
    origin, canon = {}, {}
    rounds = {}
    rid = [0]
    fix = 1 if react != "off" else 0
    mx_done = 0
    st = dict(
        copies=0,
        erases=0,
        other_cx=0,
        cz=0,
        czc=0,
        mbu_fixup=0,
        noop=0,
        rounds=0,
        members=0,
        mbu=0,
        mx=0,
    )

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
        r = rounds.get(key)
        if r is not None and r.start >= ready:
            k = len(r.members) + 1
            off = land(k, price)
            end = max(r.end, r.start + off)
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
            if kind == CZC and react == "all":
                ready = max(ready, mx_done)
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
        elif kind == M.MBU:
            st["mbu"] += 1
            t = max(lx[a], lx[b], lx[c], lz[c])
            lx[c] = t
            lz[c] = t
            tr.cur[c] = ZERO
            if charge == "all":
                st["mbu_fixup"] += 1
                fin, end = join(("cz", a), a, b, t + fix)
                lz[a] = max(lz[a], end)
                lz[b] = max(lz[b], end)
            else:
                lz[a] = max(lz[a], t + fix)
                lz[b] = max(lz[b], t + fix)
        elif kind == MX:
            st["mx"] += 1
            t = max(lx[a], lz[a])
            lx[a] = t
            lz[a] = t
            tr.cur[a] = ZERO
            mx_done = max(mx_done, t + 1)
        else:
            raise ValueError(f"unexpected gate kind {kind}")
    depth = max(max(lx), max(lz)) if qubits else 0
    return depth, st


def leaf_models(gates, qubits, io, react="off"):
    """Depths under free, multi, tree, multi_all and tree_all with the reaction switch."""
    d = dict(free=int(free_depth(gates, qubits, io, react)))
    for name, price, charge in (
        ("multi", "multi", "copies"),
        ("tree", "tree", "copies"),
        ("multi_all", "multi", "all"),
        ("tree_all", "tree", "all"),
    ):
        d[name] = int(sched_depth(gates, qubits, io, price, charge, react)[0])
    return d
