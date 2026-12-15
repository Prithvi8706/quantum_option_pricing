"""Full replay of a step 6 directory: step5_replay with an executor gate loop that knows MBU (kind
7).

On basis states an MBU(a, b, t) must find t == a AND b and leaves t = 0; any branch where t != a AND
b would get a
wrong phase or a wrong bit, so the replay stops on the first such gate. Every other gate kind runs
as in
compiler.mapped_gates, and the executor's own checks (clean private workspace after every batch,
every input and
workspace bit restored, outputs equal to the graph evaluation) are unchanged.
Run: python -m research.oracle_cost.step6_replay <step6_dir> <n_inputs> <out.json> [first_seed]
"""

import sys

from numba import njit

from research.controlled_source_completion import compact_parallel_v7 as V7  # noqa: N812
from research.oracle_cost import step4_narrow as S4  # noqa: N812
from research.oracle_cost import step4_replay
from research.oracle_cost.step5_assign import validate_either
from research.oracle_cost.step6_mbu import MBU


@njit(cache=True)
def _run(gates, state, mapping):
    for j in range(gates.shape[0]):
        kind = gates[j, 0]
        a = mapping[gates[j, 1]]
        if kind == 1:
            state[a] ^= 1
        elif kind == 2:
            state[mapping[gates[j, 2]]] ^= state[a]
        elif kind == 3:
            state[mapping[gates[j, 3]]] ^= state[a] & state[mapping[gates[j, 2]]]
        elif kind == MBU:
            t = mapping[gates[j, 3]]
            if state[t] != (state[a] & state[mapping[gates[j, 2]]]):
                return j
            state[t] = 0
        else:
            return -2 - j
    return -1


def mapped_gates_mbu(gates, state, mapping, inverse):
    if inverse:
        raise AssertionError("a leaf with measured uncompute is never run backwards")
    bad = _run(gates, state, mapping)
    if bad != -1:
        raise AssertionError(
            f"gate {bad if bad >= 0 else -2 - bad}: MBU found t != a AND b, or an unknown kind"
        )


if __name__ == "__main__":
    S4.validate_narrow = validate_either
    V7.mapped_gates = mapped_gates_mbu
    step4_replay.main(*sys.argv[1:])
