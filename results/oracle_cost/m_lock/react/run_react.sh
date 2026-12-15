#!/bin/bash
# Recompute reaction depths from the actual arrays every time. Compare off against
# the immutable historical prices. Write only to the supplied scratch directory.
set -euo pipefail
R=${R:?repository root required}
S=${S:?absolute scratch path required}
O=${O:-$S/reaction}
cd "$R"
mkdir -p "$O"
export PYTHONPATH="$R" ORACLE_COST_SELECTOR_COEF=300 ORACLE_COST_SELECTOR=183459,71,62
L=results/oracle_cost/m_lock
unset ORACLE_COST_COMBO_D
ORACLE_COST_SELECTOR_BUILD=ip python3 -m research.oracle_cost.react_price \
  "$S/f300_cr" "$S/f300_asm" "$L/f300/price_fixed.json" "$L/f300/lock_m.json" \
  183459,71,62 ip 82950 1 "$O/react_lock.json"
unset ORACLE_COST_SELECTOR_BUILD
export ORACLE_COST_COMBO_D=3792734573687734272
python3 -m research.oracle_cost.combo_run react_price \
  "$S/fc_cr" "$S/fc_asm" "$L/combo/price_fixed.json" "$L/combo/lock_m.json" \
  183459,71,62 fused 82950 1 "$O/react_combo.json"
