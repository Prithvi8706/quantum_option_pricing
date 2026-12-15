"""Lever 3, windowed: the same circuit as zx_leaf.py (4-T ANDs, measured uncomputes dropped, dead
CNOTs stripped),
cut into consecutive windows of W ANDs (with the CNOTs between them); each window is optimised on
its own, as
practical optimisers do on large circuits. Merges across window edges are missed, so this is checked
against the
whole-leaf run on the leaves that finished whole.
Run: python3 zx_window.py <leaves_dir> <key> <W> <zx|todd> [max_windows]"""

import json
import sys
import time
from pathlib import Path
from multiprocessing import Pool
import numpy as np
import pyzx as zx

sys.path.insert(0, str(Path(__file__).parent))
import zx_leaf as Z  # noqa: N812


def one(args):
    rows, fresh, mode = args
    c, n = Z.circuit(np.array(rows), fresh)
    if mode == "zx":
        g = c.to_graph()
        zx.full_reduce(g, quiet=True)
        return n, c.tcount(), zx.tcount(g)
    oc = zx.optimize.phase_block_optimize(c.to_basic_gates(), quiet=True)
    return n, c.tcount(), oc.tcount()


def main(leaves, key, W, mode, maxw=None):
    e, g = Z.load(Path(leaves), key)
    tg = g[g[:, 0] == 3][:, 3]
    fresh = set(int(x) for x in g[g[:, 0] == 7][:, 3]) & set(tg.tolist())
    if len(set(tg.tolist())) != len(tg):
        fresh -= {x for x in tg.tolist() if (tg == x).sum() > 1}
    s = Z.strip(g[g[:, 0] != 7])
    wins, cur, k = [], [], 0
    for r in s:
        cur.append(r.tolist())
        k += int(r[0]) == 3
        if k == W:
            wins.append(cur)
            cur, k = [], 0
    if cur:
        wins.append(cur)
    if maxw:
        wins = wins[: int(maxw)]
    t0 = time.time()
    with Pool(4) as p:
        out = p.map(one, [(w, fresh, mode) for w in wins], chunksize=1)
    n = sum(o[0] for o in out)
    tin = sum(o[1] for o in out)
    tout = sum(o[2] for o in out)
    res = dict(
        key=key,
        op=e["op"],
        ccx=e["resources"]["ccx"],
        window_ands=W,
        mode=mode,
        windows=len(wins),
        ands_covered=n,
        t_v4_covered=4 * n,
        t_input=tin,
        t_out=tout,
        secs=round(time.time() - t0, 1),
    )
    print(json.dumps(res), flush=True)


if __name__ == "__main__":
    main(
        sys.argv[1],
        sys.argv[2],
        int(sys.argv[3]),
        sys.argv[4],
        sys.argv[5] if len(sys.argv) > 5 else None,
    )
