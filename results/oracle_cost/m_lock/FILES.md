# Review guide: every file on dev since 966ba3c9

> **Historical snapshot.** Figures below use zero feedback wait unless labelled otherwise. Read the [capped candidate](CANDIDATE.md) for current assumptions, figures and release checks.

Base: dev `966ba3c9`. Everything here comes from the oracle-cost branch (77d0b0e4), the M lock and
the pair-lemma doc. 352 files besides this guide; 352 are new and 0 existing files changed.
No file that was on dev before is modified, so nothing here can change an earlier result.

Branch `combo-c3s1e3a1` (11 Dec, local) adds the combination build: 5 new scripts and the folder
`results/oracle_cost/m_lock/combo/`, listed under "Combination build" below, plus edits to `LOCKED.md`,
`REACTION_TIME.md` and this guide. The counts above are for the dev push.

Labels: **meas** measured by a run (a built circuit, a replay or a Monte Carlo sample), **comp** computed
from measured inputs or exact arithmetic, **est** an estimate that was never built. For results the label
is set per folder; for scripts it says what the script's outputs carry.

Review column: **R1..R6** read these first, in order. **new** is new code that only AI review has seen.
**analysis** is measured but not part of the locked build. **doc** is text.

## Historical zero-wait comparison (from `results/oracle_cost/m_lock/LOCKED.md`)

M multi-target CNOT 4.958 with batch overlap (5.052 serial), CX tree 7.740, copies free 3.929,
multi_all with merged stars 110.2; bias 3.432e-4 of 5.5e-4. All comp from meas depths.

These M values hold at a 100 ns logical layer, Fowler's 2012 idealised limit with instant decoding. At published
reaction times of 1 us and 10 us, multi M is 49.6 and 495.8; the build beats classical (M < 10) only at about 202 ns
or less (comp, linear scaling; `results/oracle_cost/m_lock/REACTION_TIME.md`, added 11 Dec).

Combination build C3 + S1 + E3 + A1 (11 Dec, `results/oracle_cost/m_lock/combo/COMBO.md`, not the lock): multi 406
layers, M 3.857 at 100 ns and 38.6 at 1 us; tree 643, M 6.069; free 3.211; bias 3.507e-4; 8/8 replays on both
schedules. Break-even moves to about 259 ns (multi). All comp from meas depths.

## Suggested review order

1. `research/oracle_cost/selector_ip.py`: the in-place carry-save selector (the one part to hand-check).
2. `research/oracle_cost/phase_oracle.py`: one selector per iterate (phase oracle, CZ, inverse).
3. `research/oracle_cost/tail_cuts.py`: the fuse (option `fuse`) and the five tail cuts.
4. `research/oracle_cost/batch_overlap.py`: pricing only; the serial column is what the replay sees.
5. `research/oracle_cost/clifford_charged.py` and `price_fixed.py`: the review-fixed depth models.
6. `research/oracle_cost/bias_lock.py`: the hash-tied bias certificate.

## Open items (from LOCKED.md, not resolved by this push)

- [ ] Phase oracle and fuse: checked on 848 basis cases and a toy statevector, not a full-iterate statevector run.
- [ ] Batch overlap and consts are pricing changes; only the serial schedule is replayed.
- [ ] A2a with the capped payoff bound H_price; the tail delta (1e-4) adds to the failure probability; PRNG
      independence is assumed (as in U1).
- [ ] 100 ns layer time. It is Fowler's 2012 idealised limit; published reaction times are 1 to 10 us (multi M 49.6
      to 495.8). Break-even M = 10 needs about 202 ns (multi), 129 ns (tree), 268 ns (free). See `REACTION_TIME.md`.
- [ ] multi_all: with merged Clifford stars, M is about 110.
- [ ] Withdraw the 2.130e-4 comparison pending recovery of its source.
- [ ] Human review of P2, A2a and U1 remains the gate for any claim.
- [ ] Combination build: `combo_run.py` replaces functions of pinned modules in memory while it runs; each patch
      needs checking against the function it replaces. The fused selector is checked on 641 + 2,632 basis cases and a
      toy statevector, not a full-iterate statevector run.

`LOCKED.json` pins selected result and script bytes. It contains no hash for `LOCKED.md`.
The 91 historical pins describe df7c6f2c. The new manifest covers the revised sources.

## Checks rerun on this tree before the push

- `bias_lock` rerun: total 3.43188e-4, headroom 2.068e-4, lever file byte-identical to the committed one.
- All 91 sha256 entries in `LOCKED.json` matched the original tree; the 9 in `bias_lock.json` match too.
- `phase_oracle check 183459 71 62`: toy max difference 8.3e-17; 848/848 exact for ip, ip fused, fresh,
  fresh fused.
- Not rerun here: the 8-seed replays and `lock_m` (they need the large scratch builds listed in
  `uncommitted_inputs_sha256.json`).

## Combination build C3 + S1 + E3 + A1 (branch `combo-c3s1e3a1`, 11 Dec) (5 scripts)

Read `results/oracle_cost/m_lock/combo/COMBO.md` first. No file hashed in `LOCKED.json` was edited.

| File | What it is | Numbers | Review |
|---|---|---|---|
| `research/oracle_cost/combo_run.py` | Runs a pinned pipeline module with the combination's hooks patched in at run time (fused selector builder, narrow validators for the new ops, the E3 exp formula in the replay). | builds circuits; its outputs are meas | **C1** (read first) |
| `research/oracle_cost/combo_leaves.py` | The new leaf circuits: cmulrows, onehot, onehot_shift, madd, avgrows and the fused selector, with simulators. | builds circuits; its outputs are meas | **C2** |
| `research/oracle_cost/combo_cuts.py` | Rewrites the locked graph with C3, S1, E3 and A1; exhaustive E3 error proof; leaf and graph checks; the bias splice. | builds circuits; E3 proof is meas | **C3** |
| `research/oracle_cost/combo_ext.py` | Graph evaluation, interval bounds and storage masks for the new ops, without editing the pinned modules. | builds circuits; its outputs are meas | new |
| `research/oracle_cost/combo_checks.py` | Phase-oracle check of the fused selector (basis cases and a toy statevector). | meas (pass or fail) | new |

## Oracle circuit code (gates that go into the locked build, and earlier build steps) (30)

| File | What it is | Numbers | Review |
|---|---|---|---|
| `research/oracle_cost/alias_leaf.py` | Step 3 (branch oracle-cost): low-depth select-swap table lookup for the alias loader. | builds circuits; its outputs are meas | new |
| `research/oracle_cost/base2_exp.py` | Lever 1 (branch oracle-cost): base-2 exponential, with 1/ln2 folded into the log-price constants. | builds circuits; its outputs are meas | new |
| `research/oracle_cost/carry_save.py` | Carry-save sums (branch oracle-cost, Dec 7): every chain of adds becomes one multi-operand sum leaf. | builds circuits; its outputs are meas | new |
| `research/oracle_cost/copy_leaves.py` | Copies charged, redesign (branch oracle-cost, Dec 7): the leaves that bind once fan-out copies are charged. | builds circuits; its outputs are meas | new |
| `research/oracle_cost/csum_ext.py` | Graph evaluation, interval bounds and storage masks for the oracle-cost ops (csum, clip, allflags), without editing the hash-pinned modules. | builds circuits; its outputs are meas | new |
| `research/oracle_cost/loader_fold.py` | Lever 4 (branch oracle-cost, Dec 7): fold the alias loader's offset X0 into the drift. | builds circuits; its outputs are meas | new |
| `research/oracle_cost/lowdepth_leaves.py` | Step 2d (branch oracle-cost): low-Toffoli-depth replacements for serial leaves of the B8x52 source. | builds circuits; its outputs are meas | new |
| `research/oracle_cost/narrow_exp.py` | Lever 5 (branch oracle-cost, Dec 7): a narrower base-2 exponential, spending the bias headroom. | builds circuits; its outputs are meas | new |
| `research/oracle_cost/payoff_cap.py` | The payoff cap of the oracle's final comparison (branch oracle-cost, Dec 7): selector constant c. | builds circuits; its outputs are meas | new |
| `research/oracle_cost/phase_oracle.py` | The selector once per iterate: phase oracle in place of selector, CZ(control, flag), selector inverse (branch oracle-cost, Dec 7 squeeze). | builds circuits; its outputs are meas | **R2** |
| `research/oracle_cost/prefix_sqrt.py` | Step 2: non-restoring root with an out-of-place prefix (carry-lookahead) add in every stage. | builds circuits; its outputs are meas | new |
| `research/oracle_cost/selector_ip.py` | In-place carry-save selector (branch oracle-cost, Dec 7 squeeze): step5_selector's flag from copy_leaves' pieces. | builds circuits; its outputs are meas | **R1** |
| `research/oracle_cost/step2_integrate.py` | Step 2b (branch oracle-cost): put the three low-depth coefficient leaves into the compiled B8x52 source, re-pack the memory-capped batches at the same 4,460,479-qubit cap, and recount the Grover iterate with the C11 acco ... | builds circuits; its outputs are meas | new |
| `research/oracle_cost/step2_leaves.py` | Step 2a (branch oracle-cost): exact low-depth leaves for the three serial B8x52 coefficients. | builds circuits; its outputs are meas | new |
| `research/oracle_cost/step2_reflection.py` | Step 2: log-depth controlled reflection, a drop-in for make_reflection's linear ladder. | builds circuits; its outputs are meas | new |
| `research/oracle_cost/step2_sqrt_integrate.py` | Step 2c: swap the A11 ripple-add root leaf for the prefix-add root (prefix_sqrt.py) in a step-2 source. | builds circuits; its outputs are meas | new |
| `research/oracle_cost/step2_swap.py` | Step 2d (branch oracle-cost): swap checked low-depth leaves into a step-2 source and recount the iterate. | builds circuits; its outputs are meas | new |
| `research/oracle_cost/step3_splice.py` | Step 3c (branch oracle-cost): splice the alias loader into a step-2 compiled oracle and recount the iterate. | builds circuits; its outputs are meas | new |
| `research/oracle_cost/step4_exp_splice.py` | Step 4 idea 2 (branch oracle-cost): swap the degree-12 Taylor exponential for the A13-certified d4_s4 polynomial. | builds circuits; its outputs are meas | new |
| `research/oracle_cost/step4_lookup_exp.py` | Step 4 idea 4 (branch oracle-cost): bit-decomposed exponential from three small table lookups. | builds circuits; its outputs are meas | new |
| `research/oracle_cost/step4_narrow.py` | Step 4, narrow words (branch oracle-cost): range-proved narrow add/sub/lt and multipliers on a spliced source. | builds circuits; its outputs are meas | new |
| `research/oracle_cost/step5_assign.py` | Step 5, cuts 1-3 together (branch oracle-cost): fan-out leaves on chosen calls, critical-path batches, CSA selector. | builds circuits; its outputs are meas | new |
| `research/oracle_cost/step5_fanout.py` | Step 5, depth cut 3 (branch oracle-cost): narrow add/sub/lt leaves with a Sklansky prefix and CX fan-out copies. | builds circuits; its outputs are meas | new |
| `research/oracle_cost/step5_schedule.py` | Step 5, depth cut 2 (branch oracle-cost): group leaf calls by critical path instead of by call-count wave. | builds circuits; its outputs are meas | new |
| `research/oracle_cost/step5_selector.py` | Step 5, depth cut 1 (branch oracle-cost): a carry-save selector with the same flag as the U2 selector. | builds circuits; its outputs are meas | new |
| `research/oracle_cost/step6_assemble.py` | Step 6, assembly (branch oracle-cost): the measured-uncompute leaves in the step 5 circuit, re-batched, and M. | builds circuits; its outputs are meas | new |
| `research/oracle_cost/step6_mbu.py` | Step 6 (branch oracle-cost): measured uncompute of Toffoli pairs (Gidney, Quantum 2, 74 (2018), "temporary AND"). | builds circuits; its outputs are meas | new |
| `research/oracle_cost/step7_window.py` | Step 7 (branch oracle-cost): the window state by table lookup and a phase-gradient rotation, built and checked. | builds circuits; its outputs are meas | new |
| `research/oracle_cost/tail_cuts.py` | Tail cuts (branch oracle-cost, Dec 7): fold the end constants, the barrier as one AND of per-date flags, top-bit comparators against round constants, and the positive part merged into the barrier select. | builds circuits; its outputs are meas | **R3** (the fuse lives here (tail_cuts option fuse)) |
| `research/oracle_cost/unlookup.py` | Lever 2 (branch oracle-cost, Dec 7): measurement-based unlookup of every table lookup in the inverse pass. | builds circuits; its outputs are meas | new |

## Checks and replays (exactness checks and full replays of built circuits) (8)

| File | What it is | Numbers | Review |
|---|---|---|---|
| `research/oracle_cost/check_alias_leaf.py` | Exactness check for the step 3 select-swap alias lookup leaf (branch oracle-cost). | meas (pass or fail on built circuits) | new |
| `research/oracle_cost/check_lowdepth.py` | Exactness check for the step 2d low-depth leaves (branch oracle-cost). | meas (pass or fail on built circuits) | new |
| `research/oracle_cost/lever_replay.py` | Full replay of a lever build (Dec 7 levers: base-2 exp, unlookup, loader fold, narrowed exp) on random inputs. | meas (pass or fail on built circuits) | new |
| `research/oracle_cost/step2_replay.py` | Step 2 full replay (branch oracle-cost): run the whole compiled financial circuit, archived and new. | meas (pass or fail on built circuits) | new |
| `research/oracle_cost/step3_replay.py` | Step 3 full replay (branch oracle-cost): the spliced alias-loader circuit against the graph semantics. | meas (pass or fail on built circuits) | new |
| `research/oracle_cost/step4_replay.py` | Step 4 full replay (branch oracle-cost): a spliced step-4 exponential circuit against the graph semantics. | meas (pass or fail on built circuits) | new |
| `research/oracle_cost/step5_replay.py` | Full replay of a step 5 directory: step4_replay, with the narrow validator accepting the fan-out lowering. Run: python -m research.oracle_cost.step5_replay <step5_dir> <n_inputs> <out.json> [first_seed] | meas (pass or fail on built circuits) | new |
| `research/oracle_cost/step6_replay.py` | Full replay of a step 6 directory: step5_replay with an executor gate loop that knows MBU (kind 7). | meas (pass or fail on built circuits) | new |

## Pricing models (depth, copies and M) (8)

| File | What it is | Numbers | Review |
|---|---|---|---|
| `research/oracle_cost/batch_overlap.py` | Batch copies overlapped with the neighbouring batch (branch oracle-cost, Dec 7, cut 3 of "the last known cuts"). | comp (M from meas depths) | **R4** |
| `research/oracle_cost/clifford_charged.py` | Clifford-charged depth (branch oracle-cost, review fixes of Dec 7): a stricter schedule than copy_charged. | comp (M from meas depths) | **R5** |
| `research/oracle_cost/copy_charged.py` | Copies charged (branch oracle-cost): the step 7 iterate depth and M with every CX fan-out copy charged. | comp (M from meas depths) | new |
| `research/oracle_cost/copy_redesign.py` | Copies charged, redesign and regroup (branch oracle-cost, Dec 7): rebuild the binding leaves, re-batch, price M. | comp (M from meas depths) | new |
| `research/oracle_cost/ledger.py` | Oracle cost ledger (step 1 of the cheaper-oracle plan, branch oracle-cost). | comp (M from meas depths) | new |
| `research/oracle_cost/ledger_step7.py` | Stage ledger at step 7 (analysis only). Splits the step-7 iterate's Toffoli (CCX) count, supply depth and batched Toffoli depth over the six floor-model stages, using the step 6 assembly (which step 7 reuses unchanged).  ... | comp (M from meas depths) | new |
| `research/oracle_cost/lock_m.py` | M of the locked build under the review-fixed depth models (price_fixed), with the phase oracle. | comp (M from meas depths) | new |
| `research/oracle_cost/price_fixed.py` | Reprice a copy_redesign build with the review fixes of Dec 7 (clifford_charged.py): M under six depth models. | comp (M from meas depths) | **R5** |

## Call count (N) and the payoff cap (6)

| File | What it is | Numbers | Review |
|---|---|---|---|
| `research/call_count/cap_final.py` | N, M and total bias for the built $27.31 cap (c' = 300), from the selector check and the tail certificate. | comp | new |
| `research/call_count/cap_selector.py` | Cap lever, circuit side: the CSA selector with c' = 300 instead of 211 (span S' = 8192/300 = $27.307). | meas (selector checks) | new |
| `research/call_count/cap_table.py` | Cap lever table: for caps S' = 8192/c', the clipped-tail bias E[(Y - S')^+] (sample mean, and a one-sided empirical-Bernstein upper bound at failure 1e-4, Maurer-Pontil 2009 Thm 4, range S_v4 - S'), N and M under v4's ru ... | comp from a meas sample | new |
| `research/call_count/n_levers.py` | Call-count levers for the v4 binding cell (B8x52, eps $0.001): how far N and M move under v4's window rule. | comp | new |
| `research/call_count/payoff_sample.py` | Call-count levers (Dec 7): iid payoff sample for the B8x52 knock-out basket Asian, plus the extra variables the call-count analysis needs (geometric-average control, common-factor sum for importance sampling). | meas (Monte Carlo sample) | new |
| `research/call_count/tail_cert.py` | Certificate for the clipping bias of the $27.31 payoff cap (selector constant c' = 300, S' = 8192/300). | meas sample, comp bound | new |

## Error budget (spending the spare bias) (7)

| File | What it is | Numbers | Review |
|---|---|---|---|
| `research/error_budget/auxiliary/bias_grid.py` | Bias certificate (alias_law via bias_scan.certify) for coarser loader / fewer fraction bits, on the d=14 lever stack. Reproduces 2.9015348537607025e-4 at (q18 p22 h14, per 4.6287e-12, init 8.78e-14, alpha 1.0330e-8) firs ... | comp (helper scan) | new |
| `research/error_budget/auxiliary/lookup_depth.py` | Depth of the exp lookup leaves (redesigned select-swap, copy_leaves) for d = 14 and d = 15 splits. Tables built from narrow_exp's formulas; leaf priced with copy_charged.all_modes (free / multi / tree). | comp (helper scan) | new |
| `research/error_budget/auxiliary/lt_depth.py` | (no docstring) | comp (helper scan) | new |
| `research/error_budget/auxiliary/sel_scan.py` | (no docstring) | comp (helper scan) | new |
| `research/error_budget/budget.py` | Error-budget levers (Dec 7): how far M moves when the spare bias reserve is spent, under v4's own rules. | comp | new |
| `research/error_budget/cap320_final.py` | The $25.60 cap (c' = 320): selector checks, N, M and total bias. | comp; the $25.60 M is est (selector not rebuilt) | new |
| `research/error_budget/tail_cert_c.py` | Certificate for the clipping bias of a payoff cap S' = 8192/c' (copy of research/call_count/tail_cert.py with c' and the seed taken from the environment, CAP_C and CAP_SEED, and output under results/error_budget/tail_cer ... | meas sample, comp bound | new |

## Bias certificate (4)

| File | What it is | Numbers | Review |
|---|---|---|---|
| `research/oracle_cost/alias_law.py` | Step 3 (branch oracle-cost): the alias loader's law, its exact table and its bias certificate (R1 desk). | comp (exact rational bounds), tail term meas | new |
| `research/oracle_cost/bias_lock.py` | Hash-tied bias certificate for the locked M build. | comp (exact rational bounds), tail term meas | **R6** |
| `research/oracle_cost/bias_scan.py` | Bias certificate of the alias-loader oracle as a function of the exponential's relative error (R1 desk). | comp (exact rational bounds), tail term meas | new |
| `research/oracle_cost/lever_bias.py` | Bias certificate for a lever build (base-2 exponential and its successors), via bias_scan.certify. | comp (exact rational bounds), tail term meas | new |

## Analysis-only levers (measured, not part of the locked build) (9)

| File | What it is | Numbers | Review |
|---|---|---|---|
| `research/oracle_cost/lever2_fourier.py` | Lever 2, Fourier route: extra amplitude-estimation work for g(A) = disc*max(A-K,0) on survival (A in [0,H)). Cosine series on [0,H] (even extension, so no jump at the ends): g = c0 + sum_k c_k cos(k pi A / H). Each k>=1  ... | meas or comp, see the folder note | analysis |
| `research/oracle_cost/lever2_payoff.py` | Lever 2 (analysis only): the step-7 iterate with payoff-only calls made free, barrier kept. Fixed schedule: dropped calls leave their batch; a batch's depth is its slowest remaining call. The last block is an estimate on ... | meas or comp, see the folder note | analysis |
| `research/oracle_cost/lever3_zx/and4.py` | Check a 4-T temporary AND (Gidney 2018 style) into a fresh /0> target, exactly, on all 4 inputs. | meas or comp, see the folder note | analysis |
| `research/oracle_cost/lever3_zx/zx_account.py` | Step 3 accounting: weight each leaf's measured T change by its forward-call count in the step 6 iterate. Run: python3 zx_account.py <source.json> <leaves_dir> <results.jsonl>... (later files override earlier for a key) | meas or comp, see the folder note | analysis |
| `research/oracle_cost/lever3_zx/zx_leaf.py` | Lever 3 (analysis only): optimiser pass on one step-7 leaf. Each CCX in a leaf targets a fresh /0> qubit and is later uncomputed by measurement (kind 7, zero T), so the v4 count is 4 T per CCX (temporary AND). Here each  ... | meas or comp, see the folder note | analysis |
| `research/oracle_cost/lever3_zx/zx_window.py` | Lever 3, windowed: the same circuit as zx_leaf.py (4-T ANDs, measured uncomputes dropped, dead CNOTs stripped), cut into consecutive windows of W ANDs (with the CNOTs between them); each window is optimised on its own, a ... | meas or comp, see the folder note | analysis |
| `research/oracle_cost/lever4_chebae.py` | Lever 4: ChebAE (Rall & Fuller, Quantum 7, 937 (2023), arXiv:2207.08628v3) under v4's conventions. | meas or comp, see the folder note | analysis |
| `research/oracle_cost/lever5_census.py` | Lever 5: census of the carry-over levers not yet measured on the step 7 circuit (branch oracle-cost). | meas or comp, see the folder note | analysis |
| `research/oracle_cost/practice_ci.py` | Practice-style confidence on the quantum side at the binding cell (B8x52, $0.001, e = 0.45 eps). | meas or comp, see the folder note | analysis |

## Pair lemma (doc patch, separate from the oracle work) (17)

| File | What it is | Numbers | Review |
|---|---|---|---|
| `docs/frontier_probe_20261021/PAIR_LEMMA.md` | Pair lemma: the optimal-window ceiling holds for QAE's ± eigenvector pair | see the file | doc |
| `research/frontier_probe_20261021/pair_lemma/bayes_bound.py` | Arbitrary register measurements, Bayes bound (small N). Usage: python bayes_bound.py OUT.json N1,N2,... | comp (numerical) | new |
| `research/frontier_probe_20261021/pair_lemma/check_lattice_readout.py` | Usage: python check_lattice_readout.py (prints to stdout) | comp (numerical) | new |
| `research/frontier_probe_20261021/pair_lemma/check_mixture_sim.py` | Usage: python check_mixture_sim.py OUT.json | comp (numerical) | new |
| `research/frontier_probe_20261021/pair_lemma/minimax_bracket.py` | Usage: python minimax_bracket.py OUT.json N1,N2,... | comp (numerical) | new |
| `research/frontier_probe_20261021/pair_lemma/pair_worst_case.py` | Covariant readout at the real sizes. Usage: python pair_worst_case.py OUT.json N1,N2,... | comp (numerical) | new |
| `research/frontier_probe_20261021/pair_lemma/pairlib.py` | Shared helpers for the QAE +/- pair window-ceiling check (7 Dec 2026). | comp (numerical) | new |
| `research/frontier_probe_20261021/pair_lemma/tail_profile.py` | Usage: python tail_profile.py OUT.json | comp (numerical) | new |
| `results/frontier_probe_20261021/pair_lemma/s1_exact_qae.json` | (no docstring) | comp (numerical) | new |
| `results/frontier_probe_20261021/pair_lemma/s2_large.json` | (no docstring) | comp (numerical) | new |
| `results/frontier_probe_20261021/pair_lemma/s2_n100924.json` | (no docstring) | comp (numerical) | new |
| `results/frontier_probe_20261021/pair_lemma/s2_small.json` | (no docstring) | comp (numerical) | new |
| `results/frontier_probe_20261021/pair_lemma/s3_bayes_N10_N20.log` | (no docstring) | comp (numerical) | new |
| `results/frontier_probe_20261021/pair_lemma/s4_minimax.json` | (no docstring) | comp (numerical) | new |
| `results/frontier_probe_20261021/pair_lemma/s4_minimax_N10.log` | (no docstring) | comp (numerical) | new |
| `results/frontier_probe_20261021/pair_lemma/s4_minimax_N20.log` | (no docstring) | comp (numerical) | new |
| `results/frontier_probe_20261021/pair_lemma/s5_tail_profile.json` | (no docstring) | comp (numerical) | new |

## Docs and folder notes (8)

| File | What it is | Numbers | Review |
|---|---|---|---|
| `research/error_budget/PREREG_cap320.md` | Pre-registration: certify the $25.60 cap (c' = 320), Dec 7 2026 | plan, no numbers | doc |
| `results/call_count/README.md` | Call-count levers on the v4 binding cell (7 Dec 2026, branch call-count off oracle-cost 77d0b0e4) | see the file | doc |
| `results/error_budget/RESULTS.md` | Spending the spare bias budget (7 Dec 2026, local branch error-budget off call-count c5224683) | see the file | doc |
| `results/oracle_cost/dec7_levers/README.md` | Dec 7 levers on the step-7 oracle: base-2 exp, unlookup, loader fold, narrowed exp | see the file | doc |
| `results/oracle_cost/dec7_levers/copies_charged/README.md` | Dec 7: the lever stack with fan-out copies charged | see the file | doc |
| `results/oracle_cost/lever3_run001/README.md` | Lever 3: ZX full_reduce and TODD on the step 7 leaves | see the file | doc |
| `results/oracle_cost/lever5_run001/README.md` | Lever 5: the remaining carry-over levers at step 7 | see the file | doc |
| `results/oracle_cost/m_lock/LOCKED.md` | M lock, Dec 7 2026 (branch `lock`, local only, not pushed); 11 Dec: section on the combination build added | see the file | doc |
| `results/oracle_cost/m_lock/REACTION_TIME.md` | Added 11 Dec: the lock's claim restated with the layer time as a condition (M at 100 ns, 1 us, 10 us; break-even about 202 ns) | comp (linear scaling of the locked M) | doc |
| `results/oracle_cost/m_lock/combo/COMBO.md` | Added 11 Dec: the combination build C3 + S1 + E3 + A1, measured next to the combination run's numbers | meas depths, comp M | doc |

## Results (JSON, logs, numpy tables) (255)

### `results/call_count/` (4): Call-count levers and the $27.31 cap

Numbers: comp (tail sample meas).

- `cap_final.json`
- `cap_selector.json`
- `cap_table.json`
- `n_levers.json`

### `results/call_count/tail_cert/` (2): Tail certificate of the $27.31 cap (used by the lock)

Numbers: meas sample, comp bound.

- `r1/protocol.json`
- `r1/tail_cert.json`

### `results/error_budget/` (5): Error budget: spending the spare bias

Numbers: comp; $25.60 M is est.

- `bias_grid.json`
- `budget.json`
- `cap320_final.json`
- `lookup_depth.json`
- `sel_scan.json`

### `results/error_budget/tail_cert/` (2): Tail certificate for the $25.60 cap

Numbers: meas sample, comp bound.

- `r1/protocol.json`
- `r1/tail_cert.json`

### `results/oracle_cost/dec7_levers/` (53): Dec 7 levers: base-2 exp, unlookup, loader fold, narrowed exp

Numbers: meas circuit counts, comp M (est only where a README says so).

- `bias_scan_base.json`
- `lever1_base2/bias.json`
- `lever1_base2/replay8.json`
- `lever1_base2/step4_splice.json`
- `lever1_base2/step6_assemble.json`
- `lever1_base2/step6_leaves.json`
- `lever2_unlookup/alone/leaves/163f472d2372cedcd11b.json`
- `lever2_unlookup/alone/leaves/72bfa3e77b8a1a5ad826.json`
- `lever2_unlookup/alone/leaves/d96fbbe34ee835f4192f.json`
- `lever2_unlookup/alone/replay8.json`
- `lever2_unlookup/alone/unlookup.json`
- `lever2_unlookup/on_lever1/leaves/5f067cbfb1bc73f9c9d9.json`
- `lever2_unlookup/on_lever1/leaves/d96fbbe34ee835f4192f.json`
- `lever2_unlookup/on_lever1/leaves/e3a78ee20a41b5a6ac08.json`
- `lever2_unlookup/on_lever1/leaves/fd3955d65abd5e23f4e6.json`
- `lever2_unlookup/on_lever1/replay8.json`
- `lever2_unlookup/on_lever1/unlookup.json`
- `lever4_loader_fold/alone/replay8.json`
- `lever4_loader_fold/alone/step4_splice.json`
- `lever4_loader_fold/alone/step6_assemble.json`
- `lever4_loader_fold/alone/step6_leaves.json`
- `lever4_loader_fold/on_levers12/bias.json`
- `lever4_loader_fold/on_levers12/leaves/5f067cbfb1bc73f9c9d9.json`
- `lever4_loader_fold/on_levers12/leaves/d96fbbe34ee835f4192f.json`
- `lever4_loader_fold/on_levers12/leaves/e3a78ee20a41b5a6ac08.json`
- `lever4_loader_fold/on_levers12/leaves/fd3955d65abd5e23f4e6.json`
- `lever4_loader_fold/on_levers12/replay8.json`
- `lever4_loader_fold/on_levers12/step4_splice.json`
- `lever4_loader_fold/on_levers12/step6_assemble.json`
- `lever4_loader_fold/on_levers12/step6_leaves.json`
- `lever4_loader_fold/on_levers12/unlookup.json`
- `lever5_narrow_exp/alpha_scan/bias_alpha_1.04e-8.json`
- `lever5_narrow_exp/alpha_scan/bias_alpha_2.07e-8.json`
- `lever5_narrow_exp/alpha_scan/bias_alpha_2.6e-8.json`
- `lever5_narrow_exp/alpha_scan/bias_alpha_4.13e-8.json`
- `lever5_narrow_exp/d14_on_levers124/bias.json`
- `lever5_narrow_exp/d14_on_levers124/leaves/37282c74167f6bd51997.json`
- `lever5_narrow_exp/d14_on_levers124/leaves/627b3e26e7804bc9c9c4.json`
- `lever5_narrow_exp/d14_on_levers124/leaves/d96fbbe34ee835f4192f.json`
- `lever5_narrow_exp/d14_on_levers124/replay8.json`
- `lever5_narrow_exp/d14_on_levers124/step4_splice.json`
- `lever5_narrow_exp/d14_on_levers124/step6_assemble.json`
- `lever5_narrow_exp/d14_on_levers124/step6_leaves.json`
- `lever5_narrow_exp/d14_on_levers124/unlookup.json`
- `lever5_narrow_exp/d15_on_levers124/bias.json`
- `lever5_narrow_exp/d15_on_levers124/leaves/351e9d61bdd4a5f3e1a3.json`
- `lever5_narrow_exp/d15_on_levers124/leaves/627b3e26e7804bc9c9c4.json`
- `lever5_narrow_exp/d15_on_levers124/leaves/d96fbbe34ee835f4192f.json`
- `lever5_narrow_exp/d15_on_levers124/replay_partial.log`
- `lever5_narrow_exp/d15_on_levers124/step4_splice.json`
- `lever5_narrow_exp/d15_on_levers124/step6_assemble.json`
- `lever5_narrow_exp/d15_on_levers124/step6_leaves.json`
- `lever5_narrow_exp/d15_on_levers124/unlookup.json`

### `results/oracle_cost/dec7_levers/copies_charged/` (7): Lever stack with every fan-out copy charged

Numbers: meas circuit counts, comp M.

- `cc_base.json`
- `cc_l1.json`
- `cc_l12.json`
- `cc_l124.json`
- `cc_l1245d14.json`
- `cc_l2.json`
- `cc_nc3.json`

### `results/oracle_cost/dec7_levers/copies_charged/carry_save/` (9): Carry-save sums on the copies-charged stack

Numbers: meas circuit counts, comp M.

- `binds.py`
- `binds.txt`
- `carry_save_checks.json`
- `copy_redesign.json`
- `replay8_wmulti_s0.json`
- `replay8_wmulti_s2.json`
- `step5_assign.json`
- `step6_assemble.json`
- `unlookup.json`

### `results/oracle_cost/dec7_levers/copies_charged/cut3_removed_on_levers1245/` (5): Cut 3 removed on levers 1+2+4+5 (M 12.833), with replay

Numbers: meas.

- `replay8.json`
- `step5_assign.json`
- `step6_assemble.json`
- `step6_leaves.json`
- `unlookup.json`

### `results/oracle_cost/dec7_levers/copies_charged/redesign/` (4): Leaf redesign and regroup with copies charged

Numbers: meas circuit counts, comp M.

- `copy_redesign.json`
- `leaf_checks.json`
- `replay8_wmulti_s0.json`
- `replay8_wtree_s2.json`

### `results/oracle_cost/dec7_levers/copies_charged/tail_cuts/` (81): The five tail cuts one by one and stacked (fold, barrier, topbit, merge, clip)

Numbers: meas circuit counts, comp M.

- `barrier/batch_overlap.json`
- `barrier/copy_redesign.json`
- `barrier/step5_assign.json`
- `barrier/step6_assemble.json`
- `barrier/tail_checks.json`
- `barrier/tail_cuts.json`
- `barrier/unlookup.json`
- `binds.py`
- `clip/batch_overlap.json`
- `clip/copy_redesign.json`
- `clip/step5_assign.json`
- `clip/step6_assemble.json`
- `clip/tail_checks.json`
- `clip/tail_cuts.json`
- `clip/unlookup.json`
- `fold/batch_overlap.json`
- `fold/copy_redesign.json`
- `fold/fold.json`
- `fold/step5_assign.json`
- `fold/step6_assemble.json`
- `fold/tail_checks.json`
- `fold/tail_cuts.json`
- `fold/unlookup.json`
- `head_batch_overlap.json`
- `merge/batch_overlap.json`
- `merge/copy_redesign.json`
- `merge/step5_assign.json`
- `merge/step6_assemble.json`
- `merge/tail_checks.json`
- `merge/tail_cuts.json`
- `merge/unlookup.json`
- `stack_all5/batch_overlap.json`
- `stack_all5/binds.txt`
- `stack_all5/copy_redesign.json`
- `stack_all5/fold.json`
- `stack_all5/replay8_wtree_s0.json`
- `stack_all5/replay8_wv4_s0.json`
- `stack_all5/step5_assign.json`
- `stack_all5/step6_assemble.json`
- `stack_all5/tail_checks.json`
- `stack_all5/tail_cuts.json`
- `stack_all5/unlookup.json`
- `stack_all5_light_selector/batch_overlap.json`
- `stack_all5_light_selector/copy_redesign.json`
- `stack_all5_light_selector/fold.json`
- `stack_all5_light_selector/step5_assign.json`
- `stack_all5_light_selector/step6_assemble.json`
- `stack_all5_light_selector/tail_checks.json`
- `stack_all5_light_selector/tail_cuts.json`
- `stack_all5_light_selector/unlookup.json`
- `stack_no_clip/batch_overlap.json`
- `stack_no_clip/copy_redesign.json`
- `stack_no_clip/fold.json`
- `stack_no_clip/step5_assign.json`
- `stack_no_clip/step6_assemble.json`
- `stack_no_clip/tail_checks.json`
- `stack_no_clip/tail_cuts.json`
- `stack_no_clip/unlookup.json`
- `stack_no_clip_no_merge/batch_overlap.json`
- `stack_no_clip_no_merge/copy_redesign.json`
- `stack_no_clip_no_merge/fold.json`
- `stack_no_clip_no_merge/step5_assign.json`
- `stack_no_clip_no_merge/step6_assemble.json`
- `stack_no_clip_no_merge/tail_checks.json`
- `stack_no_clip_no_merge/tail_cuts.json`
- `stack_no_clip_no_merge/unlookup.json`
- `stack_no_merge/batch_overlap.json`
- `stack_no_merge/copy_redesign.json`
- `stack_no_merge/fold.json`
- `stack_no_merge/step5_assign.json`
- `stack_no_merge/step6_assemble.json`
- `stack_no_merge/tail_checks.json`
- `stack_no_merge/tail_cuts.json`
- `stack_no_merge/unlookup.json`
- `topbit/batch_overlap.json`
- `topbit/copy_redesign.json`
- `topbit/step5_assign.json`
- `topbit/step6_assemble.json`
- `topbit/tail_checks.json`
- `topbit/tail_cuts.json`
- `topbit/unlookup.json`

### `results/oracle_cost/ledger_run001/` (1): Cost ledger, step 1

Numbers: comp.

- `ledger.json`

### `results/oracle_cost/ledger_step7_run001/` (1): Stage ledger at step 7

Numbers: comp.

- `ledger_step7.json`

### `results/oracle_cost/lever2_run001/` (2): Lever 2: payoff-only calls made free

Numbers: comp (analysis only).

- `fourier_ratio.json`
- `lever2_payoff.json`

### `results/oracle_cost/lever3_run001/` (6): Lever 3: ZX and TODD on the step-7 leaves

Numbers: meas (analysis only).

- `lever3_summary.json`
- `todd_w8.jsonl`
- `zx_all.jsonl`
- `zxf_full.jsonl`
- `zxs_sample.jsonl`
- `zxw_full_partial.jsonl`

### `results/oracle_cost/lever4_run001/` (1): Lever 4: ChebAE under v4's rules

Numbers: comp (analysis only).

- `lever4_chebae.json`

### `results/oracle_cost/lever5_run001/` (1): Lever 5: census of carry-over levers

Numbers: meas (analysis only).

- `lever5_census.json`

### `results/oracle_cost/m_lock/` (7): Lock summary, hash list, bias certificate, phase-oracle check, cuts reproduction

Numbers: see LOCKED.md (each number labelled there).

- `LOCKED.json`
- `bias_lock.json`
- `bias_lock_lever.json`
- `cuts_repro_phase_oracle_price.json`
- `phase_check.jsonl`
- `step4_splice.json`
- `uncommitted_inputs_sha256.json`

### `results/oracle_cost/m_lock/combo/` (20): Combination build C3 + S1 + E3 + A1 (11 Dec): cuts, checks, assembly, unlookup, redesign, batch overlap, price_fixed, lock_m, bias, 8/8 replays, control

Numbers: meas depths, checks and replays, comp M and bias. See COMBO.md.

- `batch_overlap.json`
- `bias_lock.json`
- `bias_lock_lever.json`
- `combo_checks.json`
- `combo_cuts.json`
- `control_lock_m.json`
- `copy_redesign.json`
- `lock_m.json`
- `phase_check.json`
- `phase_oracle_price.json`
- `price_fixed.json`
- `replacements.json`
- `replay8_wtree_s0.json`
- `replay8_wv4_s0.json`
- `run_stack_combo.sh`
- `step4_splice.json`
- `step5_assign.json`
- `step6_assemble.json`
- `uncommitted_inputs_sha256.json`
- `unlookup.json`

### `results/oracle_cost/m_lock/f300/` (14): THE LOCKED BUILD (fused, $27.31 cap): tail cuts, assembly, unlookup, redesign, batch overlap, price_fixed, lock_m, 8/8 replays

Numbers: meas depths and replays, comp M.

- `batch_overlap.json`
- `copy_redesign.json`
- `fold.json`
- `lock_m.json`
- `phase_oracle_price.json`
- `price_fixed.json`
- `replacements.json`
- `replay8_wtree_s0.json`
- `replay8_wv4_s0.json`
- `step5_assign.json`
- `step6_assemble.json`
- `tail_checks.json`
- `tail_cuts.json`
- `unlookup.json`

### `results/oracle_cost/m_lock/head_fixed/` (1): Head 77d0b0e4 priced with the review-fixed models (6.825 / 9.437 / 16.433)

Numbers: meas depths, comp M.

- `price_fixed.json`

### `results/oracle_cost/m_lock/p300/` (11): Same build without the fuse, kept for comparison (multi 5.005 under the older models)

Numbers: meas depths and replays, comp M.

- `batch_overlap.json`
- `copy_redesign.json`
- `fold.json`
- `phase_oracle_price.json`
- `replacements.json`
- `replay8_wv4_s0.json`
- `step5_assign.json`
- `step6_assemble.json`
- `tail_checks.json`
- `tail_cuts.json`
- `unlookup.json`

### `results/oracle_cost/practice_ci_run001/` (1): Practice-style confidence

Numbers: comp (analysis only).

- `practice_ci.json`

### `results/oracle_cost/step2_run001/` (10): Step 2: low-depth leaves, reflection, root

Numbers: meas.

- `lowdepth_check.json`
- `lowdepth_check2.json`
- `lowdepth_check3.json`
- `reflection_tree.json`
- `replay20_swap2_446.json`
- `replay40_swap3_1e7.json`
- `swap2_446/replacements.json`
- `swap2_446/step2_swap.json`
- `swap3_1e7/replacements.json`
- `swap3_1e7/step2_swap.json`

### `results/oracle_cost/step3_run001/` (5): Step 3: alias loader splice

Numbers: meas.

- `alias_law.json`
- `alias_leaf_check.json`
- `replay8_alias_1e7.json`
- `s3_alias_1e7/replacements.json`
- `s3_alias_1e7/step3_splice.json`

### `results/oracle_cost/step4_run001/` (10): Step 4: exponential ideas 2 and 4, narrow words

Numbers: meas.

- `idea2_d4s4_1e7/replacements.json`
- `idea2_d4s4_1e7/replay8_d4s4_1e7.json`
- `idea2_d4s4_1e7/step4_splice.json`
- `idea4_lookup_1e7/replacements.json`
- `idea4_lookup_1e7/replay8_lookup_1e7.json`
- `idea4_lookup_1e7/step4_splice.json`
- `narrow_1e7/narrow_checks.json`
- `narrow_1e7/replacements.json`
- `narrow_1e7/replay8_narrow_1e7.json`
- `narrow_1e7/step4_narrow.json`

### `results/oracle_cost/step5_run001/` (7): Step 5: selector, schedule, fan-out cuts

Numbers: meas.

- `all_cuts_1e7/fanout_checks.json`
- `all_cuts_1e7/replacements.json`
- `all_cuts_1e7/replay8_s5all_1e7.json`
- `all_cuts_1e7/step5_assign.json`
- `schedule_1e7/replay8_s5sched_1e7.json`
- `schedule_1e7/step5_schedule.json`
- `selector/step5_selector.json`

### `results/oracle_cost/step6_run001/` (3): Step 6: measured uncompute

Numbers: meas.

- `replay8_s6_1e7.json`
- `step6_assemble.json`
- `step6_leaves.json`

### `results/oracle_cost/step7_run001/` (2): Step 7: window state

Numbers: meas.

- `s7.log`
- `step7_window.json`
