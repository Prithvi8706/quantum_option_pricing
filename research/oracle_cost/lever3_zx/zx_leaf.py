"""Lever 3 (analysis only): optimiser pass on one step-7 leaf.
Each CCX in a leaf targets a fresh |0> qubit and is later uncomputed by measurement (kind 7, zero
T), so the
v4 count is 4 T per CCX (temporary AND). Here each CCX becomes the checked 4-T AND (and4.py); the
measured
uncomputes are dropped, which only gives the optimiser more freedom (a gain found here is an upper
bound and would
still need the uncomputes put back). CNOTs that never reach a later AND control are dropped (no
effect on T).
Reports T before (= 4 CCX), after PyZX full_reduce (graph T count), and after TODD on phase
blocks."""

import json
import sys
import time
from pathlib import Path
import numpy as np
import pyzx as zx
from pyzx.circuit import Circuit


def load(leaves, key):
    e = json.loads((leaves / f"{key}.json").read_text())
    return e, np.load(leaves / e["gate_file"])


def strip(g):
    live, keep = set(), []
    for r in g[::-1]:
        k, a, b, c = map(int, r)
        if k == 3:
            keep.append(r)
            live.update((a, b))
            live.discard(c)
        elif k == 2:
            if b in live:
                keep.append(r)
                live.add(a)
        elif k == 1:
            if a in live:
                keep.append(r)
    return np.array(keep[::-1])


def circuit(g, fresh=None):
    """fresh: CCX targets known to be |0> and uncomputed by measurement. Any other CCX is charged as
    v4 does
    (4 T): an AND into a new |0> qubit, then a CNOT onto the real target."""
    qs = sorted({int(x) for r in g for x in r[1 : 1 + {1: 1, 2: 2, 3: 3}[int(r[0])]]})
    m = {q: i for i, q in enumerate(qs)}
    extra = sum(1 for r in g if int(r[0]) == 3 and (fresh is not None and int(r[3]) not in fresh))
    c = Circuit(len(qs) + extra)
    n_and = 0
    nxt = len(qs)
    for r in g:
        k, a, b, t = map(int, r)
        if k == 1:
            c.add_gate("NOT", m[a])
        elif k == 2:
            c.add_gate("CNOT", m[a], m[b])
        elif k == 3:
            real = None
            if fresh is not None and t not in fresh:
                real, t = m[t], None
            a, b = m[a], m[b]
            n_and += 1
            if real is None:
                t = m[int(r[3])]
            else:
                t = nxt
                nxt += 1
            for gate in (
                ("HAD", t),
                ("T", t),
                ("CNOT", a, t),
                ("CNOT", b, t),
                ("CNOT", t, a),
                ("CNOT", t, b),
            ):
                c.add_gate(*gate)
            c.add_gate("T", a, adjoint=True)
            c.add_gate("T", b, adjoint=True)
            c.add_gate("T", t)
            for gate in (("CNOT", t, a), ("CNOT", t, b), ("HAD", t), ("S", t)):
                c.add_gate(*gate)
            if real is not None:
                c.add_gate("CNOT", t, real)
    return c, n_and


def main(leaves, key, mode):
    e, g = load(Path(leaves), key)
    assert set(np.unique(g[:, 0])) <= {1, 2, 3, 7}, np.unique(g[:, 0])
    tg = g[g[:, 0] == 3][:, 3]
    fresh = set(int(x) for x in g[g[:, 0] == 7][:, 3]) & set(tg.tolist())
    if len(set(tg.tolist())) != len(tg):
        fresh -= {x for x in tg.tolist() if (tg == x).sum() > 1}
    s = strip(g[g[:, 0] != 7])
    c, n_and = circuit(s, fresh)
    assert n_and == e["resources"]["ccx"]
    res = dict(
        key=key,
        op=e["op"],
        ccx=n_and,
        t_v4=4 * n_and,
        fresh_and=len(fresh),
        t_input=c.tcount(),
        gates=len(c.gates),
        qubits=c.qubits,
    )
    t0 = time.time()
    if mode in ("zx", "both"):
        gr = c.to_graph()
        zx.full_reduce(gr, quiet=True)
        res["t_full_reduce"] = zx.tcount(gr)
        res["secs_zx"] = round(time.time() - t0, 1)
    t0 = time.time()
    if mode in ("todd", "both"):
        oc = zx.optimize.phase_block_optimize(c.to_basic_gates(), quiet=True)
        res["t_todd"] = oc.tcount()
        res["secs_todd"] = round(time.time() - t0, 1)
    print(json.dumps(res), flush=True)
    return res


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else "both")
