#!/bin/bash
# Usage: bash results/oracle_cost/m_lock/rebuild/all.sh /new/scratch/path
set -euo pipefail
R=$(cd "$(dirname "$0")/../../../.." && pwd)
mkdir -- "${1:?supply a new scratch directory}"
S=$(cd "$1" && pwd)
cd "$R"
export R S PYTHONPATH="$R" PYTHONDONTWRITEBYTECODE=1
unset ORACLE_COST_SELECTOR_BUILD ORACLE_COST_SELECTOR ORACLE_COST_SELECTOR_COEF ORACLE_COST_COMBO_D
python3 -c 'if not __debug__: raise SystemExit("disable Python optimization")'
M=results/oracle_cost/m_lock
python3 -m research.oracle_cost.release_check
bash "$M/rebuild/run_chain.sh"
bash "$M/rebuild/finish.sh"
