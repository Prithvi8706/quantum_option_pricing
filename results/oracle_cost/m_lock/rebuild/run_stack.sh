#!/bin/bash
# Build the tail-cuts stack on top of the head carry-save dir: run_stack.sh <name> (env: ORACLE_COST_SELECTOR_COEF,
# ORACLE_COST_SELECTOR_BUILD, ORACLE_COST_SELECTOR must be set by the caller). Output "$S"/<name>*.
set -euo pipefail
R=$(cd "$(dirname "$0")/../../../.." && pwd)
export PYTHONPATH="$R"
S=${S:?absolute scratch path required}
N=$1; OPTS=${OPTS:-fold,barrier,topbit,merge,clip}
C=10000000
cd "$R"
step() { local name=$1; shift
  echo "== $N $name start $(date -u +%T)"; local t0=$(date +%s)
  "$@" > "$S"/log_${N}_$name.txt 2>&1 || { echo "FAIL $N $name"; tail -30 "$S"/log_${N}_$name.txt; exit 1; }
  echo "== $N $name done $(( $(date +%s)-t0 ))s"; }
P="python3 -m research.oracle_cost"
echo "env coef=${ORACLE_COST_SELECTOR_COEF:-default} build=${ORACLE_COST_SELECTOR_BUILD:-default} sel=${ORACLE_COST_SELECTOR:-none}"
step tc $P.tail_cuts "$S"/cs "$S"/$N $OPTS $C ${TCARGS:-}
step mbu $P.step6_mbu "$S"/$N "$S"/${N}_mbu
step asm $P.step6_assemble "$S"/$N "$S"/${N}_mbu "$S"/${N}_asm $C
step ul $P.unlookup "$S"/${N}_asm "$S"/${N}_ul
step cr $P.copy_redesign "$S"/$N "$S"/${N}_mbu "$S"/${N}_asm "$S"/${N}_ul "$S"/${N}_cr
step bo $P.batch_overlap "$S"/${N}_cr "$S"/${N}_bo.json
echo "ALL_DONE $N $(date -u +%T)"
