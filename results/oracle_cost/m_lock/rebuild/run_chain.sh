#!/bin/bash
# Rebuild the oracle-cost head pipeline (through carry_save) into "$S". Each step logged with wall time.
set -euo pipefail
R=$(cd "$(dirname "$0")/../../../.." && pwd)
export PYTHONPATH="$R"
S=${S:?absolute scratch path required}
C=10000000
RO=$R/results/oracle_cost
mkdir -p "$S"
cd "$R"
step() { local name=$1; shift
  echo "== $name start $(date -u +%T)"; local t0=$(date +%s)
  "$@" > "$S"/log_$name.txt 2>&1 || { echo "FAIL $name"; tail -30 "$S"/log_$name.txt; exit 1; }
  echo "== $name done $(( $(date +%s)-t0 ))s"; }
P="python3 -m research.oracle_cost"
step s2 $P.step2_integrate "$S"/s2 signed-digit-prefix-carry-save $C ladder
step s2c $P.step2_sqrt_integrate "$S"/s2 "$S"/s2c $C tree
step sw1 $P.step2_swap "$S"/s2c "$RO"/step2_run001/lowdepth_check.json "$S"/sw1 $C accef7d1ddc50b31e14b,e82b3b95aeec6ad90fab,6df062000b948f6e088d,e00bb3b9ef11d4232104,7cc2451f189dd5717985,bdac9a9b0786d8e79f4a,7f8858874fe3e7a6cbef,5927b55881bd2d0960cc,15c2bc938573a8d1882a
step sw2 $P.step2_swap "$S"/sw1 "$RO"/step2_run001/lowdepth_check2.json "$S"/sw2 $C bc7cb29c7fc457640cb1,0e53da079f2257cd8c6b,44e04a2a2977eac24772,0d5149452181f9ada528,bb37d8eada9f1cbcbe7e,1e0b2dc8929b29814d9a,dd25b7d5d5630288a79d,beec9f7685f9a71d70a8,bbd36a765722c55bb907,73aeaabccee3f1202a36,758b9e23ff5848f03074,8b42212b3a9fb0f6bb47,703e1e8a74fb803ba042
step sw3 $P.step2_swap "$S"/sw2 "$RO"/step2_run001/lowdepth_check3.json "$S"/sw3 $C 9675cb11f39c5031dac5
step law $P.alias_law "$S"/law
step lawchk $P.check_alias_leaf "$S"/law "$S"/alias_leaf_check.json
step s3 $P.step3_splice "$S"/sw3 "$S"/law "$S"/alias_leaf_check.json "$S"/s3 $C
step s4 $P.step4_lookup_exp "$S"/s3 "$S"/s4_lookup $C
step l1 $P.base2_exp "$S"/s4_lookup "$S"/s4_l1 $C
step l14 $P.loader_fold "$S"/s4_l1 "$S"/s4_l14 $C
step l145 $P.narrow_exp "$S"/s4_l14 "$S"/s4_l145d14 $C 14 13 13
step s4n $P.step4_narrow "$S"/s4_l145d14 "$S"/s4n $C
step sel $P.step5_selector "$S"/s4n "$S"/sel
step s5 $P.step5_assign "$S"/s4n "$S"/sel "$S"/s5_none none $C
echo ALL_UPSTREAM_DONE $(date -u +%T)
step cs $P.carry_save "$S"/s5_none "$S"/cs $C
