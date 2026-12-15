# Call-count levers on the v4 binding cell (7 Dec 2026, branch call-count off oracle-cost 77d0b0e4)

Question (Prithvi): can the call count N = 100,924 be cut by a tighter payoff cap, quantum-side variance reduction
(control variates, importance sampling) or a better estimator constant (IQAE, MLAE)?

Answer: only the cap works. Capping the payoff at S' = 8192/320 = $25.60 (was $38.82) cuts N to 79,944 (−20.8%) and
M to 7.507 multi-target CNOT / 5.456 copies free / 12.752 CX tree (was 9.459 / 6.870 / 16.081). The price is
1.65e-4 of new bias (empirical-Bernstein upper bound 2.00e-4), which fits the spare 2.60e-4 under 0.55ε.
Everything else is flat or makes N larger.

All N come from v4's own rule (`p2_window_constant.delta_phi`, c = 4.179, reproduced N = 100,924 exactly). M uses
the iterate depths of 77d0b0e4 (599 / 827 / 1,410) and the practice_ci overhead model. Payoff statistics come from
an iid sample of the contract (2^24 paths; 2^22 per importance-sampling shift), so tail biases are **estimates**.

## Ranked levers

| Rank | Lever | N | ΔN | M multi | M free | M tree | Bias added | Circuit cost | Label |
|---|---|---:|---:|---:|---:|---:|---|---|---|
| — | v4 now | 100,924 | — | 9.459 | 6.870 | 16.081 | — | — | reproduced |
| 1 | **Cap at 8192/320 = $25.60** | **79,944** | **−20.8%** | **7.507** | 5.456 | 12.752 | 1.65e-4 (EB UCB 2.00e-4) | selector multiply 320 = 2⁸ + 2⁶ (1 add, was 4 for 211) plus an overflow bit OR'd into the flag; likely shorter selector, not built | estimate (tail from sample) |
| 1a | Cap at 8192/300 = $27.31 (safer) | 82,950 | −17.8% | 7.787 | 5.659 | 13.229 | 1.7e-5 (EB 3.8e-5) | same kind | estimate |
| 2 | Importance sampling, common drift 0.025 + cap | 75,155 | −25.5% (−5.5% vs cap on the same 2^22 paths) | 7.061 before its circuit cost | 5.133 | 11.992 | cap tail ~2.3e-4 plus a new term for L's arithmetic | sum of 52 normals, one exp, one multiplier Y·L after the payoff: est. +25 to +50 layers, which cancels the 5.5% | estimate, not built |
| 3 | Estimator constant (best possible window, c 4.1725) | ≥ 100,767 | ≤ −0.16% | ≥ 9.445 | | | — | — | verified: DPSS optimum c = 4.173 |
| 4 | Control variate, geometric cousin | 163,947 to 200,509 | +62% to +99% | 15.38 to 18.79 | 11.18 to 13.65 | 26.14 to 31.95 | caps on each part | one more 416-term sum, one exp, subtract, β multiply: est. +25 to +60 layers, not built | estimate |
| 5 | Layer-cake split (2 to 4 runs) | 148,311 to 307,826 | +47% to +205% | 13.94 to 28.89 | | | top cap | per-layer comparator | estimate |

Cap table (`cap_table.json`, failure 1e-4 for the EB bound, range S_v4 − S'):

| c' | S' | tail (sample) | tail (EB UCB) | total bias est. | N | M multi |
|---:|---:|---:|---:|---:|---:|---:|
| 211 | 38.82 | 0 | 0 | 2.90e-4 | 100,924 | 9.459 |
| 260 | 31.51 | 0 | 1.0e-5 | 2.90e-4 | 89,923 | 8.436 |
| 280 | 29.26 | 8.1e-7 | 1.5e-5 | 2.91e-4 | 86,258 | 8.095 |
| 300 | 27.31 | 1.7e-5 | 3.8e-5 | 3.08e-4 | 82,950 | 7.787 |
| 320 | 25.60 | 1.65e-4 | 2.00e-4 | 4.55e-4 | 79,944 | 7.507 |
| 324 | 25.28 | 2.37e-4 | 2.77e-4 (over) | 5.27e-4 | 79,375 | 7.454 |

## Why the others fail

- **Estimator constant.** The best window any 2N+1-tap estimator can use (DPSS) has c = 4.173 at δ 0.003; v4's
  certified Kaiser has 4.179. Adaptive methods with rigorous constants (IQAE, modified IQAE) convert to c ≈ 900;
  MLAE has no finite-sample guarantee; ChebAE was measured earlier at ~4.3× the calls.
- **Control variate.** v4 prices an arithmetic-average basket call with a knock-out barrier at $140 on the date
  baskets. Its nearest cousin with a textbook formula is the geometric-average basket call without the barrier.
  The barrier breaks the pairing: on knocked-out paths v4 pays $0 while the cousin can pay a lot. Correlation is
  only 0.447, and the best β (0.315) removes 20% of the variance, but the per-path gap Y − β(Zg − E Zg) spans
  −$27.1 to +$23.3 against v4's [0, $38.82] (realised max $30.88). At β = 1 it spans −$86.1 to +$13.2 and the
  variance rises 1.75×. QAE pays for range, so N rises. There is no closed form for a geometric cousin that keeps
  the barrier.
- **Layer cake.** Each layer pays its own √(m(w − m)) and a split failure budget (c 4.557 at two layers), and the
  57% of paths that pay nothing sit in the bottom layer. Every split tried costs more than one run.
- **Importance sampling.** A small upward drift on the common factor narrows the payoff (σ 5.19 → 4.81) but the
  likelihood ratio stretches the top tail; above drift 0.05 the cap rises again (0.075: N 88,595). The best point
  saves 5.5% of calls against the cap alone, about what its extra circuit would add.

## Tradeoffs to flag

- The cap spends bias headroom. 0.55ε − 2.9015e-4 = 2.60e-4 is shared with circuit cuts that loosen arithmetic
  (lever 5 at d = 15 used 4.55e-4 for no M gain). c' = 320 leaves ~0.5e-4 to 0.95e-4; c' = 300 keeps almost all of it.
- The cap bias is a sample estimate. A claim needs a pre-registered fixed-n sample and an empirical-Bernstein bound,
  as U1 does for the mean, plus the A2a bridge argument for the clipped payoff (min(Y, S') is 1-Lipschitz, so the
  arithmetic bias should carry over; needs review).
- Not counted: δ 0.003 → 0.01 (−16% N) and a larger statistical share e (helps quantum only if the classical side
  keeps 0.45ε; raising both hurts quantum). Both are v4 conventions.
- The classical baseline is unchanged by the cap (it samples Y itself).

## Files

`research/call_count/payoff_sample.py`, `n_levers.py`, `cap_table.py`; `n_levers.json`, `cap_table.json`.
Paper check: `/mnt/project-files/call-count-papers/LITERATURE_CHECK.md` (project folder, not in the repo).
New code needs human review: the cap/tail logic in `n_levers.py` and `cap_table.py`.

## Built: the $27.31 cap (c' = 300), 7 Dec 2026

- **Selector** (`research/call_count/cap_selector.py`, `cap_selector.json`): the existing CSA selector with constant
  300 in place of 211. For y >= 2^53 // 300 the comparison flag is always 1, which is an exact clip at
  S' = 8192/300 = $27.307; no new gates. Static check, lane check and exhaustive small-width lanes pass; full-width
  edge and random cases: 4,656 at c = 300 (2,424 in the clip region) and 4,854 at c = 211, 0 failures. c = 211
  reproduces the reference selector costs. Iterate depth change: multi-target CNOT -2 layers, other models 0.
- **Tail certificate** (`research/call_count/tail_cert.py`, `tail_cert/r1/`): pre-registered n = 2^23, fresh seed
  [2026120731, 8, 52], delta_T = 1e-4, protocol.json written before any draw. Range R = 40e^{-rT} - S' = 11.51.
  Sample mean of E[(Y - S')^+] 1.441e-5 (195 of 8,388,608 paths clipped, max payoff $30.02);
  one-sided Maurer-Pontil Thm 4 bound **5.208e-5**.
- **Result** (`research/call_count/cap_final.py`, `cap_final.json`):

| | v4 cap $38.82 | $27.31 cap |
|---|---:|---:|
| N | 100,924 | **82,950** (-17.8%) |
| M copies free | 6.870 | **5.659** |
| M multi-target CNOT | 9.459 | **7.768** |
| M CX tree | 16.081 | **13.229** |
| Bias (oracle-cost 2.9015e-4 + cap tail) | 2.9015e-4 | **3.4223e-4** of 5.5e-4 (2.08e-4 spare) |

- **For review:** (1) A2a's step 1 is pathwise and min(., S') is 1-Lipschitz, so it carries to the capped payoff, but
  H_price is a bound on the uncapped mean and needs its own capped version or argument; (2) delta_T = 1e-4 adds to
  the run's total failure probability, as U1's does; (3) PRNG iid-ness is assumed, as in U1.
- **Not wired into the pipeline.** COEF comes from `research/claim_debts_20261022/c11/u2_wrapper.py`, which is
  hash-pinned by `results/claim_debts_20261022/c11/run001/summary.json`, and it is imported by step6_assemble,
  copy_charged, copy_redesign, carry_save and step5_schedule/assign. Wiring c = 300 in means passing the constant
  through those files, which overlaps the circuit-cuts work on copy pricing and select fan-out.
