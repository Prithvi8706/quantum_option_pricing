"""Full replay of a step 5 directory: step4_replay, with the narrow validator accepting the fan-out
lowering.
Run: python -m research.oracle_cost.step5_replay <step5_dir> <n_inputs> <out.json> [first_seed]
"""

import sys

from research.oracle_cost import step4_narrow as S4  # noqa: N812
from research.oracle_cost import step4_replay
from research.oracle_cost.step5_assign import validate_either

if __name__ == "__main__":
    S4.validate_narrow = validate_either
    step4_replay.main(*sys.argv[1:])
