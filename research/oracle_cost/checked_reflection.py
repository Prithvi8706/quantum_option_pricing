"""Recover the actual reflection interface and verify the entire assembled gate array."""
from pathlib import Path

import numpy as np

from research.oracle_cost.step2_reflection import make_tree_reflection


def checked_reflection(asm_dir, target, selector_bits):
    from research.oracle_cost.step6_assemble import reflection

    if type(selector_bits) is not int or selector_bits <= 0:
        raise ValueError("expected positive selector width")
    count = sum(n["params"]["bits"] for n in target["nodes"] if n["op"] == "input")
    n_random = count + selector_bits
    _, spec = make_tree_reflection(n_random)
    expected, width, _ = reflection(n_random)
    saved = np.load(Path(asm_dir) / "reflection_mbu.npy", allow_pickle=False)
    if saved.dtype != expected.dtype or not np.array_equal(saved, expected):
        raise ValueError(f"reflection_mbu.npy differs for {n_random} random bits")
    io = sorted(set(spec["random"]) | {spec["control"]})
    if len(io) != n_random + 1 or io[0] < 0 or io[-1] >= width:
        raise ValueError("invalid reflection interface")
    return expected.tolist(), width, io
