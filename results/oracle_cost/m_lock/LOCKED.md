# M lock, Dec 7 2026 (branch `lock`, local only, not pushed)

M = quantum time / (classical 8.886479314695709 s / 10), with N calls and iterate depth d:
M = 10 (N d + 597,280) 1e-7 / 8.886479314695709. Labels: **meas** measured by a run in this
folder, **comp** computed from measured inputs, **est** an estimate that was not built.

## Locked build

Head 77d0b0e4 + the review fixes + the five tail cuts (fold, barrier, topbit, merge, clip) + fuse,
the $27.31 payoff cap (c = 300, N = 82,950), the light in-place selector 183459 / 2^71 (yb 62,
9 one-bits, rho 2.38e-8), and the phase oracle (one selector per iterate instead of two).

## Combination build C3 + S1 + E3 + A1 (added 11 Dec, branch `combo-c3s1e3a1`, not the lock)

Four depth cuts on top of this build, built into the gate list and replayed: the correlation multiply without
its final adder (C3), a one-hot exp shift (S1), a linear second exp table (E3) and a carry-save average compare
(A1). Details, checks and reproduce commands: `combo/COMBO.md`. The locked numbers below are unchanged; this
build sits next to them until it is reviewed.

| | Lock | Combination build |
|---|---:|---:|
| Layers per call, multi / tree | 524 / 822 | 406 / 643 (meas) |
| M multi at 100 ns / 1 us | 4.958 / 49.6 | 3.857 / 38.6 (comp) |
| M tree / free at 100 ns | 7.740 / 3.929 | 6.069 / 3.211 (comp) |
| Reaction time for M = 10, multi | 201.7 ns | 259.3 ns (comp) |
| Bias | 3.432e-4 | 3.507e-4 (comp) |
| 8-seed replay, wv4_s0 and wtree_s0 | 8/8, 8/8 | 8/8, 8/8 (meas) |

No file hashed in `LOCKED.json` was edited; the combination runs the pinned modules through a new wrapper,
`research/oracle_cost/combo_run.py`, which is the first thing to review.

## M under the review-fixed depth models (copies and erases charged, fixed tree rule)

| Price | Rebuilt gates (serial) | With batch overlap (pricing only) |
|---|---:|---:|
| free (copies free) | 3.929 | 3.929 (supply bound) |
| **multi** (multi-target CNOT, headline) | 5.052 (d 534) | **4.958** (d 524) |
| tree (2-qubit CX doubling trees) | 8.039 (d 854) | 7.740 (d 822) |
| multi_all (every 2-qubit Clifford charged) | 110.30 | 110.20 |

All comp from meas depths (`f300/lock_m.json`). Same circuit priced by copy_redesign's older
models: free 3.929, multi 4.940, tree 7.488 (`f300/phase_oracle_price.json`).
Without the fuse (`p300`): multi 5.005, tree 7.777 under the older models.

Head for comparison, same fixed models (`head_fixed/price_fixed.json`, meas): free 6.825,
multi 9.437, tree 16.433, multi_all 144.2. Under the older models: 6.870 / 9.459 / 16.081.

## Bias (`bias_lock.json`, hash-tied)

| Term | Dollars | Label |
|---|---:|---|
| Lever envelope (includes the base-2 ln2 floor term) | 2.9015e-4 | comp, exact rational |
| Selector fold, 40 rho | 9.52e-7 | comp |
| Cap tail, Maurer-Pontil UCB, 8.4M paths, delta 1e-4 | 5.208e-5 | meas |
| **Total** | **3.432e-4** of 5.5e-4 (headroom 2.07e-4) | comp |

## Checks

- 8-seed replay of the fused build on both best schedules, wv4_s0 and wtree_s0: 8/8 each (outputs
  equal the graph, every bit restored, exp words equal the direct formula)
  (`f300/replay8_wv4_s0.json`, `f300/replay8_wtree_s0.json`, meas). The unfused build also passes
  8/8 on wv4_s0 (`p300/replay8_wv4_s0.json`).
- Phase oracle identity: toy statevector max difference 8.3e-17; the selector's phase form and the
  fused form are exact on 848 basis cases each, for both builders (`phase_check.jsonl`, meas).
- Selector gate list in the assembled build equals the MBU form of a fresh 183459/71/62 ip build
  (asserted in `lock_m.py`).
- Cuts reproduce on this branch: 4.766 / 6.711 / 10.266 exactly (`cuts_repro_phase_oracle_price.json`).
- Tail leaf checks: 11 of 11 ok (`f300/tail_checks.json`).
- ruff check and ruff format on research/oracle_cost: clean. The reformat leaves every file's AST
  equal up to docstring whitespace, removed unused imports and three local renames.

## Needs human review before any claim

1. The phase oracle and the fuse (new this lock): checked on basis states and a toy statevector,
   not by a full-iterate statevector run.
2. Batch overlap and consts are pricing changes (`batch_overlap.py`); the serial column is what the
   replay sees.
3. A2a with the capped payoff bound H_price; the tail delta adds to the failure probability; PRNG
   independence is assumed (as in U1).
4. The 100 ns layer time v4 assumes. (Updated 11 Dec, see `REACTION_TIME.md`.) 100 ns is Fowler's
   2012 idealised limit with instant decoding. v4's layer is a reaction step, and published reaction
   times are 1 us (optimistic) to 10 us (common), giving multi M 49.6 to 495.8 (comp, linear scaling).
   The build beats classical (M < 10) only at a layer time of about 202 ns or less (multi).
5. multi_all: if every 2-qubit Clifford costs a layer, M is about 110.
6. From the cuts work: the old bias gap 1.777e-4 vs 2.130e-4 is still unexplained.

## Option not taken: $25.60 cap (c = 320, N = 79,944)

est: the same depths give multi 4.781 (with overlap) or 4.871 (serial), tree 7.462. It needs a
c = 320 selector constant rebuilt and its fold term added to a bias of 5.117e-4 (headroom about
3.7e-5). Not built.

## Reproduce

```
S=<scratch>; R=<repo>
OPTS=fold,barrier,topbit,merge,clip,fuse ORACLE_COST_SELECTOR_COEF=300 \
ORACLE_COST_SELECTOR_BUILD=ip ORACLE_COST_SELECTOR=183459,71,62 TCARGS="60 12 1e-7" \
  run_stack.sh f300        # tail_cuts, step6_mbu, step6_assemble, unlookup, copy_redesign, batch_overlap
python3 -m research.oracle_cost.price_fixed $S/f300 $S/f300_cr $S/f300_asm $S/f300_pf
python3 -m research.oracle_cost.lock_m $S/f300_cr $S/f300_pf/price_fixed.json $S/f300_asm \
  183459,71,62 ip 82950 1 f300/lock_m.json
python3 -m research.oracle_cost.phase_oracle price $S/f300_cr $S/f300_bo.json $S/f300_asm \
  f300/phase_oracle_price.json 82950 1
python3 -m research.oracle_cost.phase_oracle check 183459 71 62
python3 -m research.oracle_cost.lever_replay $S/f300_cr/step_wv4_s0 8 out.json 0 $S/f300_cr/unlookup
python3 -m research.oracle_cost.bias_lock step4_splice.json f300/fold.json \
  results/call_count/tail_cert/r1/tail_cert.json bias_lock.json
```

`$S/cs` is the head carry-save step-5 dir. Large inputs that are not committed are listed with
their sha256 in `uncommitted_inputs_sha256.json`; every committed file and script is hashed in
`LOCKED.json`.
