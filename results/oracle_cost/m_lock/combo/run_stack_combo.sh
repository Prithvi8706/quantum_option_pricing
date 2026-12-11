#!/bin/bash
# The combination build C3 + S1 + E3 + A1 on top of the locked f300 step-5 dir, the same steps as
# run_stack.sh with every module run through combo_run (no pinned file edited):
#   run_stack_combo.sh <name> <f300_dir> (R, S exported)   (env: ORACLE_COST_COMBO_D, ORACLE_COST_SELECTOR,
#   ORACLE_COST_SELECTOR_COEF; ORACLE_COST_SELECTOR_BUILD unset). Output $S/<name>*.
set -euo pipefail
R=${R:?set R to the repository}
S=${S:?set S to the scratch dir}
N=$1; BASE=$2
C=10000000
cd $R
step() { local name=$1; shift; if [ -e "$S/.done_${N}_$name" ]; then echo "skip $name"; return; fi
  echo "== $N $name start $(date -u +%T)"; local t0=$(date +%s)
  "$@" > $S/log_${N}_$name.txt 2>&1 || { echo "FAIL $N $name"; tail -30 $S/log_${N}_$name.txt; exit 1; }
  echo "== $N $name done $(( $(date +%s)-t0 ))s"; touch $S/.done_${N}_$name; }
P="python3 -m research.oracle_cost.combo_run"
echo "env D=${ORACLE_COST_COMBO_D} sel=${ORACLE_COST_SELECTOR:-none} coef=${ORACLE_COST_SELECTOR_COEF:-default}"
step cc $P combo_cuts $BASE $S/$N $C
step mbu $P step6_mbu $S/$N $S/${N}_mbu
step asm $P step6_assemble $S/$N $S/${N}_mbu $S/${N}_asm $C
step ul $P unlookup $S/${N}_asm $S/${N}_ul
step cr $P copy_redesign $S/$N $S/${N}_mbu $S/${N}_asm $S/${N}_ul $S/${N}_cr
step bo $P batch_overlap $S/${N}_cr $S/${N}_bo.json
echo "ALL_DONE $N $(date -u +%T)"
