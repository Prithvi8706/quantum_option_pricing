"""Step 2a (branch oracle-cost): exact low-depth leaves for the three serial B8x52 coefficients.

The compiled B8x52 min-depth source (A10_coefficient_run001) still uses serial shift-add leaves for
three constant multiplications that A10 never screened (its frozen portfolio was the B4x12-led top
three):
  28930064714  = round(0.3*sqrt(0.4/52) * 2^40)   common factor of each GBM increment
  35431948387  = round(0.3*sqrt(0.6/52) * 2^40)   idiosyncratic factor
  2643056798   = round(2^40 / 416)                arithmetic-average weight
This builds all six existing exact strategies for each (the A10 builders, unchanged), measures
resources
and Toffoli depth, and checks exactness of every candidate on edge and random native-72 inputs with
dirty
outputs: forward gives out ^ floor(signed(x)*c / 2^40) mod 2^72, all other wires return to zero, and
the
literal inverse restores the initial state.
Run: python research/oracle_cost/step2_leaves.py <out_dir>
"""

import hashlib
import json
import random
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from research.controlled_source_completion.constant_multiplier import (  # noqa: E402
    STRATEGIES as RIPPLE,
    build_constant_multiplier,
)
from research.controlled_source_completion.prefix_constant_multiplier import (  # noqa: E402
    STRATEGIES as PREFIX,
    build_prefix_constant_multiplier,
)
from research.controlled_source_completion.primitives import array_gates, resources, run_gates  # noqa: E402
from research.oracle_cost.ledger import leaf_toffoli_depth  # noqa: E402

W, F = 72, 40
COEFFICIENTS = (28930064714, 35431948387, 2643056798)
BASELINE_KEYS = {
    28930064714: "d06943546825e1011a49",
    35431948387: "565c5b167a165be2c6f4",
    2643056798: "d365794ea864c1d3dc3d",
}
A10 = ROOT / "results/limitation_program_20261001/A10_coefficient_run001/B8x52/min-depth"


def build(c, strategy):
    if strategy in PREFIX:
        return build_prefix_constant_multiplier(W, F, c, strategy)
    return build_constant_multiplier(W, F, c, 0, strategy)


def check(gates, qubits, args, outs, c, samples):
    a, o = args[0], outs[0]
    mask = (1 << W) - 1
    occupied = set(a) | set(o)
    for raw, init in samples:
        bits = np.zeros(qubits, np.uint8)
        for j, wire in enumerate(a):
            bits[wire] = (raw >> j) & 1
        for j, wire in enumerate(o):
            bits[wire] = (init >> j) & 1
        start = bits.copy()
        run_gates(gates, bits, False)
        value = raw - (1 << W) if raw >> (W - 1) else raw
        want = init ^ ((value * c // (1 << F)) & mask)
        got = sum(int(bits[wire]) << j for j, wire in enumerate(o))
        if got != want:
            return False, ("value", raw, init)
        if any(bits[w] for w in range(qubits) if w not in occupied):
            return False, ("dirty scratch", raw)
        if any(bits[w] != start[w] for w in a):
            return False, ("input changed", raw)
        run_gates(gates, bits, True)
        if not np.array_equal(bits, start):
            return False, ("inverse", raw)
    return True, None


def samples(seed, n):
    r = random.Random(seed)
    edge = [
        0,
        1,
        2,
        (1 << 40) - 1,
        1 << 40,
        (1 << 71) - 1,
        1 << 71,
        (1 << 72) - 1,
        (1 << 72) - 2,
        (1 << 71) + 1,
        (1 << 39),
        (1 << 72) - (1 << 40),
    ]
    xs = edge + [r.getrandbits(W) for _ in range(n)]
    # a log-increment-sized band and the price band the average sees, as signed fixed point
    xs += [int(r.uniform(-1, 1) * 2**40) & ((1 << W) - 1) for _ in range(n // 4)]
    xs += [int(r.uniform(0, 4096) * 2**40) for _ in range(n // 4)]
    return [(x, [0, (1 << W) - 1, r.getrandbits(W)][i % 3]) for i, x in enumerate(xs)]


def main(out):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=False)
    rows = []
    for c in COEFFICIENTS:
        base = json.loads((A10 / "leaves" / f"{BASELINE_KEYS[c]}.json").read_text())
        assert base["op"] == "cmul" and base["params"]["c"] == c
        bg = np.load(A10 / "leaves" / base["gate_file"])
        rows.append(
            dict(
                coefficient=c,
                strategy="baseline-in-source",
                key=BASELINE_KEYS[c],
                resources=base["resources"],
                toffoli_depth=leaf_toffoli_depth(bg, base["resources"]["qubits"]),
            )
        )
        for s in RIPPLE + PREFIX:
            p, args, outs = build(c, s)
            g = array_gates(p)
            res = resources(p)
            ok, why = check(g, p.qubits, args, outs, c, samples(c ^ hash(s) & 0xFFFF, 600))
            rows.append(
                dict(
                    coefficient=c,
                    strategy=s,
                    resources=res,
                    toffoli_depth=leaf_toffoli_depth(g, p.qubits),
                    exact_on_samples=ok,
                    failure=why,
                    gate_sha256=hashlib.sha256(g.tobytes()).hexdigest(),
                )
            )
            print(
                c,
                s,
                res["ccx"],
                res["t_depth"],
                rows[-1]["toffoli_depth"],
                res["qubits"],
                ok,
                flush=True,
            )
    (out / "leaves.json").write_text(json.dumps(rows, indent=1) + "\n")


if __name__ == "__main__":
    main(sys.argv[1])
