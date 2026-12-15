#!/bin/bash
# Internal second stage of all.sh. All result paths are outside the checkout.
set -euo pipefail
cd "${R:?}"
M=results/oracle_cost/m_lock
export ORACLE_COST_SELECTOR=183459,71,62 ORACLE_COST_SELECTOR_COEF=300
OPTS=fold,barrier,topbit,merge,clip,fuse ORACLE_COST_SELECTOR_BUILD=ip TCARGS="60 12 1e-7" \
    bash "$M/rebuild/run_stack.sh" f300
unset ORACLE_COST_SELECTOR_BUILD
D=3792734573687734272
ORACLE_COST_COMBO_D=$D bash "$M/combo/run_stack_combo.sh" fc "$S/f300"
O="$S/reaction" bash "$M/react/run_react.sh"
python3 -m research.oracle_cost.window_feedback "$S/window_feedback.json"
python3 -m research.oracle_cost.phase_oracle check 183459 71 62 >"$S/phase_check.jsonl"
python3 -m research.oracle_cost.combo_checks "$D" 183459 71 "$S/phase_check.json"
python3 -m research.oracle_cost.combo_cuts splice "$S/s4_l145d14/step4_splice.json" \
    "$S/fc/combo_cuts.json" "$S/fc_splice.json"
for name in f300 fc; do
    build="$S/$name"
    if [[ $name == f300 ]]; then
        export ORACLE_COST_SELECTOR_BUILD=ip
        builder=ip
        splice="$S/s4_l145d14/step4_splice.json"
        run_module() { local module=$1; shift; python3 -m "research.oracle_cost.$module" "$@"; }
    else
        unset ORACLE_COST_SELECTOR_BUILD
        export ORACLE_COST_COMBO_D=$D
        builder=fused
        splice="$S/fc_splice.json"
        run_module() { python3 -m research.oracle_cost.combo_run "$@"; }
    fi
    run_module bias_lock "$splice" "$S/f300/fold.json" results/call_count/tail_cert/r1/tail_cert.json "${build}_bias.json"
    python3 -m research.oracle_cost.release_check --check-stage "$S" "$name" bias
    run_module price_fixed "$build" "${build}_cr" "${build}_asm" "${build}_pf" >"${build}_price.log"
    run_module lock_m "${build}_cr" "${build}_pf/price_fixed.json" "${build}_asm" \
        183459,71,62 "$builder" 82950 1 "${build}_lock_m.json"
    for schedule in wv4_s0 wtree_s0; do
        run_module lever_replay "${build}_cr/step_$schedule" 8 "${build}_$schedule.json" 0 "${build}_cr/unlookup"
        python3 -m research.oracle_cost.release_check --check-stage "$S" "$name" "$schedule"
    done
done
unset ORACLE_COST_SELECTOR ORACLE_COST_SELECTOR_COEF ORACLE_COST_COMBO_D
python3 -m research.oracle_cost.release_check --rebuilt "$S"
