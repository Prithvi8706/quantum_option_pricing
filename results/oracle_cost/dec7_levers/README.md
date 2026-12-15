# Dec 7 levers on the step-7 oracle: base-2 exp, unlookup, loader fold, narrowed exp

All numbers below are measured on built circuits (B8x52, cap 10,000,000 logical qubits) unless marked
"estimate". M uses the step-7 window: M = 10 (N_CALLS D_eff + 597,280) 1e-7 / T_C with
D_eff = max(iterate Toffoli depth, 4 CCX / 1e5). Baseline (rebuilt from committed code, reproduces step 6/7
exactly): CCX 24,306,766, depth 940, supply 972.27, M 11.109.

| Build | CCX / iterate | Toffoli depth | Supply | M | Bias B8x52 (target 5.5e-4) |
|---|---:|---:|---:|---:|---:|
| Baseline | 24,306,766 | 940 | 972.27 | 11.109 | 1.2581e-4 (step-4 alpha) |
| Lever 1 alone (base-2 exp) | 21,192,486 | 840 | 847.70 | 9.695 | 1.2549e-4 |
| Lever 2 alone (unlookup) | 20,297,358 | 915 | 811.89 | 10.459 | unchanged (no arithmetic change) |
| Lever 4 alone (loader fold) | 24,135,686 | 926 | 965.43 | 11.032 | not run (natural-log circuit) |
| 1 + 2 | 16,956,358 | 808 | 678.25 | 9.244 | 1.2549e-4 |
| 1 + 4 | 20,918,238 | 826 | 836.73 | 9.570 | 1.2553e-4 |
| 1 + 2 + 4 | 16,682,110 | 794 | 667.28 | 9.085 | 1.2553e-4 |
| 1 + 4 + 5 (d = 14) | 18,096,926 | 756 | 723.88 | 8.653 | 2.9015e-4 |
| **1 + 2 + 4 + 5 (d = 14)** | **14,255,998** | **726** | 570.24 | **8.312** | **2.9015e-4** |
| 1 + 2 + 4 + 5 (d = 15, alternative) | 14,122,878 | 726 | 564.92 | 8.312 | 4.5482e-4 |

After lever 2 the Toffoli depth binds, not the T supply, so further CCX cuts no longer move M.

## Levers

1. **Base-2 exponential** (`research/oracle_cost/base2_exp.py`). The log-price chain carries y = x / ln2;
   the coefficients, drift, initial log spot and clip bounds are rescaled once (exact model values, mpmath,
   tie margins checked; clips become exactly -16 and 12). Removed per exponential: cmul 1/ln2, bits, cmul ln2,
   sub, add; added one 13-bit lookup (2^(c/2^40) - 1 is not the identity). Proved alpha 4.092e-12 (sampled
   2.806e-12).
2. **Measurement-based unlookup** (`research/oracle_cost/unlookup.py`). In the inverse pass every lookup
   (alias 18-bit, exp tables) is erased by X-basis measurement plus a phase fix-up through two one-hot decoders
   and classically chosen CZs. Per call: alias 7,748 to 1,020 CCX (depth 17 to 8); exp_hi 1,652 to 252;
   exp_mid 857 to 188. New accounting: per batch forward max depth + inverse max depth.
4. **Loader fold** (`research/oracle_cost/loader_fold.py`). The alias offset X0 = -6.75 * 2^40 is folded into
   the drift: D = round((a + b) X0 / 2^40 + Mu*). Removes the 468 X0 adds. The (bin << 26) + fine add stays
   (no carry-free op in the IR); removing it too would need a new promise validator.
5. **Narrowed exponential** (`research/oracle_cost/narrow_exp.py`). Drop the low d bits of f and use two lookups
   (13 + 13 bits at d = 14) and one product. d = 14: alpha 1.0330e-8; d = 15: alpha 2.0659e-8. Both give the
   same M because depth binds; d = 14 keeps more bias headroom, so it is the committed choice.

## Checks

- Replay (full executor, outputs equal the graph, every bit restored, exp words equal the direct table formula):
  see `*/replay8*.json` in each folder (8/8 seeds everywhere). The d = 15 alternative was replayed on
  seeds 0 and 1 only (`d15_on_levers124/replay_partial.log`), both passing.
- Bias: `lever_bias.py` rebuilds the log-prefix envelope from the new literal errors (per-increment
  (e_a + e_b) B + e_mu + 2 ln2 eps) and reruns alias_law.certificate through `bias_scan.py`.
- Lever 5 alpha scan on levers 1 + 4 (`lever5_narrow_exp/alpha_scan`): 1.04e-8 2.913e-4, 2.07e-8 4.555e-4,
  2.6e-8 5.400e-4, 4.13e-8 7.839e-4 (fails).

## Found while doing this

- Bias at alpha 3.258e-9 rebuilds as 1.777e-4; the earlier notes said 2.130e-4 (that scan script was not
  saved, so the gap is not explained). The idea-4 point (3.1832e-12, 1.2581e-4) reproduces exactly.
- The step-4 idea-4 alpha (3.18e-12) does not include the LN2 literal's rounding in r = x - k LN2
  (up to about 2.9e-12 relative for |k| up to 17). Lever 1 removes this term.

## New code that needs human review

`bias_scan.py`, `lever_bias.py` (envelope formula, clamp choice), `base2_exp.py` (constants, error bound),
`unlookup.py` (gate kinds 8 and 9, lane proof, new inverse-pass accounting), `lever_replay.py` (inverse-pass
hook, precondition check), `loader_fold.py` (fold constant and its error), `narrow_exp.py` (error bound).
