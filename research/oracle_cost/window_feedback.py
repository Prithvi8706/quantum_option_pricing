"""Regenerate the capped window. Compare two scalar schedules, without X/Z deferral."""
import json
import sys
from pathlib import Path

import numpy as np
from numba import njit

from research.oracle_cost import step7_window as window
from research.oracle_cost.step2_integrate import OVERHEAD_LAYERS
from research.oracle_cost.step6_mbu import MBU
from research.oracle_cost.unlookup import STEP7_OVERHEAD


@njit
def scalar_depth(gates, width, wait):
    """step6_mbu.depth with an optional wait on all three MBU operands."""
    levels = np.zeros(width, np.int64)
    for k, a, b, c in gates:
        if k == 2 or k == 5:
            levels[a] = levels[b] = max(levels[a], levels[b])
        elif k == 3 or k == MBU:
            finish = max(levels[a], levels[b], levels[c]) + (1 if k == 3 else wait)
            levels[a] = levels[b] = levels[c] = finish
        elif k != 1 and k != 4 and k != 8:  # X, H and window S (not unlookup MX)
            raise ValueError("unexpected window gate")
    return max(levels)


def measure():
    n, g, bits = 82950, 18, 40
    alpha, _, _ = window.angle_table(g, n, window.BETA_WIN, bits)
    gates, width, _ = window.prepare(window.Layout(g, bits), alpha)
    old_rotations = (1 << g) + 2 * (g + 1) + g * (g - 1)
    other = OVERHEAD_LAYERS - old_rotations * window.T_ROT
    other += (bits - 3 + 2 * (g + 1) + g) * window.T_ROT
    off, charged = (scalar_depth(gates, width, wait) for wait in (0, 1))
    if off + other != STEP7_OVERHEAD:
        raise ValueError("window disagrees with historical overhead")
    return dict(n=n, g=g, bits=bits, beta=window.BETA_WIN, width=width, gates=len(gates),
                mbu=int(np.count_nonzero(gates[:, 0] == MBU)), other=other,
                prep_off=off, prep_scalar=charged, historical=off + other, scalar=charged + other)


if __name__ == "__main__":
    result = json.dumps(measure(), indent=2)
    Path(sys.argv[1]).write_text(result + "\n")
    print(result)
