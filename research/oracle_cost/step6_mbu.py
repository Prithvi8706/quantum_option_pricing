"""Step 6 (branch oracle-cost): measured uncompute of Toffoli pairs (Gidney, Quantum 2, 74 (2018),
"temporary AND").

Every leaf is compute / copy / uncompute (Program.undo), so most of its Toffolis come in pairs: a
CCX(a, b, c) and, later,
the same CCX that XORs the same a AND b out of c again. The second one needs no Toffoli: once c
holds exactly a AND b,
measure c in the X basis, reset it, and apply CZ(a, b) when the outcome is 1. That is new gate kind
7, MBU(a, b, t):
zero T, Cliffords and one measurement, so under the reaction-depth convention used throughout
(Cliffords merge levels,
each CCX adds a layer) it merges the levels of a, b and t and adds none.

Pairing rule (exact, no sampling). Each wire carries a value label: 0 (private scratch at leaf
entry), an input bit,
or the pair (earlier label, gate) interned, where a gate is named by the labels it reads (X; CX from
label L; CCX on
labels {L, M}), never by wires. The same gate on the same label gives the same label, and a gate on
a label that the
same gate made gives back the earlier label (an XOR applied twice). Equal labels are therefore equal
values, so this
is a proof, not a test. A gate whose control is labelled 0 does nothing; such Toffolis are dropped.
A CCX that undoes an earlier CCX (a, b, c) becomes:
  * MBU(a, b, c), when the label it gives back is 0 (c holds exactly a AND b now);
  * otherwise, when the CCX that gave c its present label is known, that earlier CCX writes a AND b
    into a pool wire
    t and CX(t, c), and the later one becomes CX(t, c), MBU(a, b, t). Pool wires are private, zero
    before and after,
    and reused (lowest level first). Any other undoing CCX stays a CCX.

A leaf is an involution on |args, out> (the executor runs the same gate list in both passes), so one
rewritten list
serves both passes, as before.
Run: python -m research.oracle_cost.step6_mbu <step5_dir> <out_dir>
"""

import hashlib
import heapq
import json
import random
import sys
import time
from pathlib import Path

import numpy as np

MBU = 7
ZERO = 0


class Tracker:
    """Exact value labels. A label is either 0, an input bit, or (earlier label, gate) interned, so
    the same gate
    applied to the same label gives the same label, and a gate applied to a label that it made gives
    back the
    earlier one (XOR twice). A gate is named by the labels it reads, never by wires, so equal labels
    are equal values."""

    def __init__(self, qubits, io):
        self.cur = [ZERO] * qubits
        self.parent, self.child, self.next = {}, {}, 1
        for w in io:
            self.cur[w] = self.next
            self.next += 1

    def sig(self, kind, a, b):
        if kind == 1:
            return (1,)
        if kind == 2:
            return (2, self.cur[a])
        la, lb = self.cur[a], self.cur[b]
        return (3, min(la, lb), max(la, lb))

    def write(self, w, s):
        """Apply XOR-gate s to wire w. Returns (label before, label after, undone)."""
        before = self.cur[w]
        p = self.parent.get(before)
        if p is not None and p[1] == s:
            self.cur[w] = p[0]
            return before, p[0], True
        key = (before, s)
        new = self.child.get(key)
        if new is None:
            new = self.child[key] = self.next
            self.parent[new] = key
            self.next += 1
        self.cur[w] = new
        return before, new, False

    def step(self, kind, a, b, c):
        """Apply one gate of kind 1-3. Returns (target, label before, label after, undone), or None
        for a gate whose
        control is labelled 0 (it does nothing)."""
        if kind == 1:
            target = a
        elif kind == 2:
            if self.cur[a] == ZERO:
                return None
            target = b
        elif kind == 3:
            if self.cur[a] == ZERO or self.cur[b] == ZERO:
                return None
            target = c
        else:
            raise ValueError(f"unexpected gate kind {kind}")
        return (target, *self.write(target, self.sig(kind, a, b)))


def depth(gates, qubits):
    """Reaction depth: kinds 2, 5 and 7 merge levels (7 over a, b, t); kind 3 adds a layer; others
    free."""
    lev = [0] * qubits
    for kind, a, b, c in gates:
        if kind == 2 or kind == 5:
            m = max(lev[a], lev[b])
            lev[a] = m
            lev[b] = m
        elif kind == 3:
            m = max(lev[a], lev[b], lev[c]) + 1
            lev[a] = m
            lev[b] = m
            lev[c] = m
        elif kind == MBU:
            m = max(lev[a], lev[b], lev[c])
            lev[a] = m
            lev[b] = m
            lev[c] = m
    return max(lev) if qubits else 0


def transform(gates, qubits, io, passthrough=(4, 5, 6)):
    """Rewrite undo-CCXs as measured uncompute. Returns (gates, qubits including pool, stats).

    io: wires that may hold anything at entry; every other wire must be 0 at entry and is proved 0
    where labelled 0.
    passthrough: non-writing or non-classical kinds copied unchanged (reflection core only; leaves
    have kinds 1-3).
    """
    rows = [tuple(int(x) for x in g[:4]) for g in gates]
    tr, closes, opens_pool, made, noop = Tracker(qubits, io), {}, set(), {}, set()
    for i, (k, a, b, c) in enumerate(rows):
        if k in passthrough:
            if k == 4:
                raise ValueError("H inside a rewritten block")
            continue
        hit = tr.step(k, a, b, c)
        if hit is None and k == 3:
            noop.add(i)  # a control is proved 0: the Toffoli does nothing and is dropped
        if hit is None or k != 3:
            continue
        _, before, after, undone = hit
        if not undone:
            made[c, after] = i  # this CCX gave wire c the label `after`
        elif after == ZERO:
            closes[i] = (None, True)  # c held exactly a AND b
        elif (c, before) in made:
            opened = made.pop(
                (c, before)
            )  # the CCX that wrote this a AND b into c: route it through a pool wire
            closes[i] = (opened, False)
            opens_pool.add(opened)
    lev = [0] * qubits
    free, pool_of, extra, out = [], {}, 0, []

    def emit(g):
        k, a, b, c = g
        out.append(g)
        if k == 2 or k == 5:
            m = max(lev[a], lev[b])
            lev[a] = m
            lev[b] = m
        elif k == 3:
            m = max(lev[a], lev[b], lev[c]) + 1
            lev[a] = m
            lev[b] = m
            lev[c] = m
        elif k == MBU:
            m = max(lev[a], lev[b], lev[c])
            lev[a] = m
            lev[b] = m
            lev[c] = m

    peak = 0
    for i, (k, a, b, c) in enumerate(rows):
        if i in noop:
            continue
        if i in opens_pool:
            if free:
                _, t = heapq.heappop(free)
            else:
                t = qubits + extra
                extra += 1
                lev.append(0)
            pool_of[i] = t
            peak = max(peak, len(pool_of))
            emit((3, a, b, t))
            emit((2, t, c, 0))
        elif i in closes:
            opened, zero = closes[i]
            if zero:
                emit((MBU, a, b, c))
            else:
                t = pool_of.pop(opened)
                emit((2, t, c, 0))
                emit((MBU, a, b, t))
                heapq.heappush(free, (lev[t], t))
        else:
            emit((k, a, b, c))
    assert not pool_of, "an opened pool wire was never closed"
    new = np.asarray(out, dtype=np.int32).reshape(-1, 4)
    ccx0 = sum(r[0] == 3 for r in rows)
    stats = dict(
        ccx=int(ccx0),
        ccx_mbu=int((new[:, 0] == 3).sum()),
        mbu=int((new[:, 0] == MBU).sum()),
        mbu_direct=sum(z for _, z in closes.values()),
        mbu_pool=len(opens_pool),
        noop_ccx=len(noop),
        pool_qubits=extra,
        pool_peak=peak,
        depth=int(depth(rows, qubits)),
        depth_mbu=int(depth(out, qubits + extra)),
    )
    return new, qubits + extra, stats


def _structural(tr, labels):
    """Wire-independent names for labels of one Tracker: 0, the i-th io input, or (earlier name,
    gate on names).

    Two Trackers built on the same io give equal names exactly when the values are equal as label
    trees, so the
    names can be compared across two gate lists (label numbers alone cannot: they depend on creation
    order).
    A CX whose control holds 0 XOR f (one gate f on a clean wire) is named as f applied directly, so
    the pool
    routing of transform() (CCX onto a pool wire, then CX into the old target) names the same as the
    CCX it replaces."""
    import hashlib

    names = {ZERO: "0"}
    for lab in range(1, tr.next):
        if lab not in tr.parent:
            names[lab] = f"in{lab}"
            continue
        before, s = tr.parent[lab]
        while s[0] == 2 and tr.parent.get(s[1], (None,))[0] == ZERO:
            s = tr.parent[s[1]][
                1
            ]  # CX from a wire holding exactly 0 XOR f writes f: name it as f itself
        parts = [names[before], str(s[0])] + [names[x] for x in s[1:]]
        names[lab] = hashlib.blake2b("|".join(parts).encode(), digest_size=16).hexdigest()
    return [names[x] for x in labels]


def static_check(gates, qubits, io, passthrough=(4, 5, 6), ref=None):
    """Re-derive, on the rewritten list alone, that every MBU(a, b, t) finds t holding exactly a AND
    b: the last
    unmatched write to t is a CCX on a, b with their present labels, and t was labelled 0 before it.
    Every wire
    labelled 0 at entry must be labelled 0 at exit (clean workspace, pool included).

    ref (optional): (original gates, original qubits). Then every io wire must also end with the
    same value, as a
    label tree, as the original list gives it, so a rewrite that changed an output wire is caught
    statically too
    (review of 77d0b0e4: corruption confined to output wires was caught only by the sampled lane
    check)."""
    tr = Tracker(qubits, io)
    for i, g in enumerate(gates):
        k, a, b, c = (int(x) for x in g[:4])
        if k in passthrough:
            continue
        if k == MBU:
            if tr.cur[a] == ZERO or tr.cur[b] == ZERO:
                raise AssertionError(f"MBU {i}: a control is 0, so t must be 0, not a AND b")
            if tr.parent.get(tr.cur[c]) != (ZERO, tr.sig(3, a, b)):
                raise AssertionError(f"MBU {i}: t is not proved to hold exactly a AND b")
            tr.cur[c] = ZERO
            continue
        tr.step(k, a, b, c)
    io_list = list(io)
    io = set(io_list)
    dirty = [w for w in range(qubits) if w not in io and tr.cur[w] != ZERO]
    res = dict(mbu_proved=int((gates[:, 0] == MBU).sum()), unproved_clean_wires=len(dirty))
    if ref is not None:
        ref_gates, ref_qubits = ref
        rt = Tracker(ref_qubits, io_list)
        for g in ref_gates:
            k, a, b, c = (int(x) for x in g[:4])
            if k in passthrough:
                continue
            rt.step(k, a, b, c)
        mine = _structural(tr, [tr.cur[w] for w in io_list])
        theirs = _structural(rt, [rt.cur[w] for w in io_list])
        res["io_wires_differing"] = sum(x != y for x, y in zip(mine, theirs))
    return res


# ---------------------------------------------------------------- lane simulation (phases and
# outcomes)

SHOTS = 256
FULL = (1 << SHOTS) - 1


def lanes(gates, qubits, init, outcome, sign=0, full=FULL):
    """Run SHOTS basis branches at once (bit j of each int is branch j). Kind 5 (CZ) and MBU flip
    branch signs.

    MBU(a, b, t): H on t and a Z measurement with outcome m multiply each branch by (-1)^(m t); t is
    reset to 0;
    CZ(a, b) when m = 1 multiplies by (-1)^(m a b). Every branch keeps probability 1/2 per outcome
    because the
    branches are distinct basis states that never merge (the rest of the circuit is a permutation).
    Returns (bits, sign, mismatches) where mismatches counts MBUs that found t != a AND b in some
    branch."""
    st = [0] * qubits
    for w, v in init.items():
        st[w] = v
    bad = 0
    for k, a, b, c in gates:
        if k == 1:
            st[a] ^= full
        elif k == 2:
            st[b] ^= st[a]
        elif k == 3:
            st[c] ^= st[a] & st[b]
        elif k == 5:
            sign ^= st[a] & st[b]
        elif k == MBU:
            ab = st[a] & st[b]
            bad += st[c] != ab
            if outcome():
                sign ^= st[c] ^ ab
            st[c] = 0
    return st, sign, bad


def lane_check(orig, new, qubits, qubits_new, io, seed, extra_init=None):
    """Original against rewritten on the same random branches, for random, all-0 and all-1
    outcomes."""
    o = [tuple(int(x) for x in g[:4]) for g in orig]
    n = [tuple(int(x) for x in g[:4]) for g in new]
    rng = random.Random(seed)
    init = {w: rng.getrandbits(SHOTS) for w in io}
    init.update(extra_init or {})
    ref, ref_sign, _ = lanes(o, qubits, init, lambda: 0)
    res = {}
    for mode in ("random", "zeros", "ones"):
        draw = {"random": lambda: rng.getrandbits(1), "zeros": lambda: 0, "ones": lambda: 1}[mode]
        got, sign, bad = lanes(n, qubits_new, init, draw)
        res[mode] = dict(
            bits_equal=got[:qubits] == ref,
            pool_clean=not any(got[qubits:]),
            phases_equal=sign == ref_sign,
            mbu_mismatch=bad,
        )
    res["ok"] = all(
        r["bits_equal"] and r["pool_clean"] and r["phases_equal"] and not r["mbu_mismatch"]
        for r in res.values()
        if isinstance(r, dict)
    )
    return res


# ---------------------------------------------------------------- the leaf library


def leaf_io(entry):
    return sorted({w for reg in entry["args"] + entry["outs"] for w in reg})


def rewrite_library(src, dst, seeds=(1, 2)):
    """Rewrite every leaf, prove its MBUs statically, check it on lanes; write a library with the
    same keys."""
    src, dst = Path(src), Path(dst)
    dst.mkdir(parents=True, exist_ok=False)
    report = {}
    for f in sorted(src.glob("*.json")):
        entry = json.loads(f.read_text())
        gates = np.load(src / entry["gate_file"])
        q, io = entry["resources"]["qubits"], leaf_io(entry)
        t0 = time.time()
        new, qn, stats = transform(gates, q, io)
        proof = static_check(new, qn, io, ref=(gates, q))
        assert proof["mbu_proved"] == stats["mbu"] and proof["unproved_clean_wires"] == 0, (
            f.name,
            proof,
        )
        assert proof["io_wires_differing"] == 0, (f.name, proof)
        checks = [lane_check(gates, new, q, qn, io, 1000 * s + len(report)) for s in seeds]
        assert all(c["ok"] for c in checks), (f.name, checks)
        np.save(dst / entry["gate_file"], new)
        r = dict(entry["resources"])
        r.update(
            qubits=qn,
            source_gates=len(new),
            x=int((new[:, 0] == 1).sum()),
            cx=int((new[:, 0] == 2).sum()),
            ccx=stats["ccx_mbu"],
            t_count=7 * stats["ccx_mbu"],
            clifford_cx=int((new[:, 0] == 2).sum()) + 6 * stats["ccx_mbu"],
            clifford_h=2 * stats["ccx_mbu"],
            mbu=stats["mbu"],
        )
        if stats["mbu"]:
            from research.controlled_source_completion.primitives import gate_resources

            _, td, cd = gate_resources(
                new[new[:, 0] != MBU], qn
            )  # MBUs add no T; their Cliffords are not counted
            r.update(
                t_depth=int(td),
                clifford_t_depth=int(cd),
                schedule="exact seven-T Toffoli; measured uncompute (kind 7, zero T); all-to-all "
                "ASAP",
            )
        out = dict(
            entry,
            resources=r,
            sha256=hashlib.sha256((dst / entry["gate_file"]).read_bytes()).hexdigest(),
            oracle_cost_step6=dict(
                stats, static=proof, lanes=checks, original_sha256=entry["sha256"]
            ),
        )
        (dst / f.name).write_text(json.dumps(out))
        report[entry["key"]] = dict(stats, seconds=round(time.time() - t0, 2))
    return report


def main(step_dir, out):
    step_dir, out = Path(step_dir).resolve(), Path(out).resolve()
    out.mkdir(parents=True, exist_ok=False)
    rep = rewrite_library(step_dir / "leaves", out / "leaves")
    (out / "step6_leaves.json").write_text(json.dumps(rep, indent=1, sort_keys=True) + "\n")
    tot = {
        k: sum(r[k] for r in rep.values())
        for k in ("ccx", "ccx_mbu", "mbu", "mbu_direct", "mbu_pool")
    }
    print(json.dumps(dict(leaves=len(rep), **tot), indent=1))


if __name__ == "__main__":
    main(*sys.argv[1:])
