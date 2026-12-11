# Combination C3 + S1 + E3 + A1 built into the gate list (11 Dec 2026)

Branch `combo-c3s1e3a1` off dev `674a8be1`, local only, not pushed. This is a new build next to the lock. It
does not replace the numbers in `../LOCKED.md`, and no file pinned in `../LOCKED.json` was changed.

Labels as in `../LOCKED.md`: **meas** measured by a run in this folder, **comp** computed from measured inputs,
**est** an estimate that was not built. The combination run is `part-research/COMBINED.md` (channel notes, not in
this repository); its numbers were labelled [schedule measured]: real batching and pricing, but each cut entered
as leaf depths from its part report, with no gate list built and no replay.

## The four cuts

| Cut | What changes in the circuit | Calls per iterate |
|---|---|---|
| C3 | The correlation multiply keeps its partial-product rows (no final adder); the rows go straight into the date's prefix carry-save sum. Two new 208-argument csum leaves replace the old ones. | 468 cmul become 468 cmulrows |
| S1 | One-hot exp shift: the clipped shift count is decoded into 32 flags in an earlier batch, then a depth-1 one-hot shifter replaces the barrel shifter. | 416 onehot + 416 ohshift |
| E3 | Linear second table: exp_hi now holds two columns (A0, A1), and t = A0 + ((A1 c) >> 13) with a 28x13 multiply-add replaces the exp_mid lookup and the exp add. | 416 lookup2 + 416 madd; 416 exp_mid lookups gone |
| A1 | Carry-save average compare: the average sum stops before its final add and hands the pair (S, C) to a fused selector that compares S + C with the shifted strike constant D = 3792734573687734272. | 1 avgrows, fused selector |

Leaf calls per Grover iterate: 6,721 before, 6,305 after (meas, `combo_cuts.json`).

## M next to the combination run

Same formula as the lock: M = 10 (N max(iterate, supply) + 597,280) t / 8.886479314695709 s, N = 82,950.

| | Combination run (schedule measured) | **This build** | Lock |
|---|---:|---:|---:|
| Layers per call, multi (with batch overlap) | 403 | **406** (meas) | 524 |
| M multi at 100 ns | 3.829 | **3.857** (comp) | 4.958 |
| M multi at 1 us | 38.3 | **38.6** (comp) | 49.6 |
| Layers per call, tree | 641 | **643** (meas) | 822 |
| M tree at 100 ns | 6.05 | **6.069** (comp) | 7.740 |
| Free: iterate / T supply layers at 100 ns | 302 / 351.2 | **302 / 336.85** (meas) | 392 / 413.73 |
| M free at 100 ns (supply bound) | 3.345 | **3.211** (comp) | 3.929 |
| M free at 1 us (depth bound) | 28.9 | **28.9** (comp) | 37.3 |
| Reaction time for M = 10, multi | 261 ns | **259.3 ns** (comp) | 201.7 ns |
| Reaction time for M = 10, tree | 165.3 ns | **164.8 ns** (comp) | 129.2 ns |
| Reaction time for M = 10, free | 346.5 ns | **346.5 ns** (comp) | 268.4 ns |
| Toffolis per call | -1,563,256 vs lock (est) | **8,422,678** (meas), -1,921,352 vs lock | 10,344,030 |
| Peak logical qubits | 9,466,513 (lock value reused) | **9,484,129** (meas) | 9,466,513 |
| Bias | 3.507e-4 | **3.507e-4** (comp, `bias_lock.json`) | 3.432e-4 |

Other prices of this build (`lock_m.json`): serial (no batch overlap) multi 414 layers, M 3.932; tree 675, M 6.368;
multi_all 11,422 layers, M 106.68 (lock 110.2). Under copy_redesign's older models (`phase_oracle_price.json`):
free 3.211, multi 3.857, tree 5.920 (lock 3.929 / 4.940 / 7.488).

At 1 us multi M is 38.6, so the build is about 3.9x above break-even there (comp). M = 10 at 1 us needs about 100
layers per call (comp).

## Where the build differs from the combination run

1. **The fused compare is 2 layers deeper.** The fused selector (A1) costs free 16, multi 18, tree 24 layers; the
   lock's in-place selector costs 14, 16, 22 (meas, `lock_m.json` against `../f300/lock_m.json`). The
   combination run kept the selector at the lock's depth. The financial part is 371 layers under multi after overlap (370 implied
   by the combination run) and 602 under tree (602 implied). Net: multi +3 layers, tree +2.
2. **More Toffolis saved than estimated.** The built gate list has 1,921,352 fewer Toffolis per call than the lock;
   the combination run estimated 1,563,256. T supply drops to 336.85 layers at 100 ns, so free M at 100 ns is 3.211
   instead of 3.345. Free is depth bound (302 layers) above about 111.5 ns, so the 1 us value and the break-even
   time do not change.
3. **E3's table undo depth is unchanged.** The two-column exp_hi table is undone by measurement at Toffoli depth 6,
   188 Toffolis, the same depth as the lock's exp_hi undo (meas, `unlookup.json` against `../f300/unlookup.json`).
   The combination run assumed this [estimate]; it holds. E3 also removes the exp_mid table and its undo.
4. **E3's error bound, exhaustive instead of sampled.** Over all 8192 x 8192 table inputs the linear table differs
   from the locked one by at most 985 units; alpha rises from 1.03303e-8 to 1.07793e-8, by 4.49e-10 (meas,
   `combo_cuts.json`). The combination run sampled 4.47e-10. The bias total is the same to four digits:
   lever 2.97704e-4 + fold 9.518e-7 + tail 5.208e-5 = 3.50738e-4, headroom 1.993e-4.

## Checks (all meas)

- Leaf checks (`combo_checks.json`): cmulrows for both constants (609 cases each), the two new csum leaves (125 cases
  each), lookup2, madd, onehot (32 cases), ohshift, avgrows (416 terms, width 54), allflags: all ok.
- Graph check on 6 seeds (`combo_cuts.json`): all 4,683 kept values equal the locked graph; exp words equal the E3
  formula (largest difference from the locked formula 951 units); shift, row sums and flags equal; prefix sums stay
  within the C3 pair bound.
- Fused selector: 641 cases at the production constants with 0 failures; the small fused builds checked
  exhaustively over every (S, C, u) in `step6_assemble.json`; the production gate list is the MBU form of a fresh
  fused build. Phase form and fused phase form (`phase_check.json`): 2,632 basis cases, 0 failures; toy statevector
  max difference 8.3e-17.
- 8-seed replay on both best schedules: wv4_s0 8/8 (`replay8_wv4_s0.json`) and wtree_s0 8/8
  (`replay8_wtree_s0.json`): outputs equal the graph, every bit restored, exp words equal the direct formula.
- Control: the locked build rebuilt from dev with `run_chain.sh` and `run_stack.sh f300` gives tail cuts, fold and
  copy-redesign results equal to the committed ones, and `lock_m` on it reproduces the committed `../f300/lock_m.json`
  exactly (524 / 822 / free 3.929; `control_lock_m.json`). The control's own `price_fixed` rerun matched the
  committed one on 9 of its 10 schedules before the run was stopped by a time limit, so `control_lock_m.json` was
  priced from the committed `../f300/price_fixed.json`.
- After the style fixes to the new scripts (ruff check and format: clean), the graph rewrite and its checks were
  rerun: `combo_cuts.json`, `combo_checks.json`, the rewritten graph and the schedule are byte-equal, apart from
  scratch paths.
- All 91 file hashes in `../LOCKED.json` still match.

## How it is built without touching pinned files

`LOCKED.json` pins the sha256 of the scripts the lock ran, so none of them was edited. The new code is five new
files in `research/oracle_cost/`:

- `combo_leaves.py`: the new leaf circuits (cmulrows, onehot, onehot_shift, madd, avgrows, fused_selector).
- `combo_ext.py`: graph evaluation, interval bounds and storage masks for the new ops.
- `combo_cuts.py`: rewrites the locked graph with the four cuts, proves E3 exhaustively, checks leaves and graph,
  and writes the bias splice.
- `combo_run.py`: runs any pinned pipeline module with the combination's hooks patched in at run time (selector
  builder, narrow validators, replay exp formula, bias envelope). Everything in the pipeline after the graph rewrite
  goes through it.
- `combo_checks.py`: the fused selector's phase-oracle check.

This wrapper is the main thing to review: the pinned modules run unchanged, but some of their functions are
replaced in memory while `combo_run` runs.

## Needs human review

1. `combo_run.py` patches pinned modules at run time; check each patch against the module it replaces.
2. The fused selector (`combo_leaves.fused_selector`) is new and is checked on basis states and a toy statevector,
   not by a full-iterate statevector run, like the lock's phase oracle.
3. E3 changes rounding in the exponential; the exhaustive bound and the bias certificate cover it, and the bias
   envelope adds 2 floor units per increment for the extra rounding step (`combo_run.envelope`).
4. Every item in `../LOCKED.md` "Needs human review" still applies, above all the 100 ns layer time
   (`../REACTION_TIME.md`).

## Reproduce

```
S=<scratch>; R=<repo>; cd $R; export PYTHONPATH=.; M=results/oracle_cost/m_lock
# 1. the locked build, as in ../LOCKED.md
run_chain.sh; OPTS=fold,barrier,topbit,merge,clip,fuse ORACLE_COST_SELECTOR_COEF=300 \
ORACLE_COST_SELECTOR_BUILD=ip ORACLE_COST_SELECTOR=183459,71,62 TCARGS="60 12 1e-7" run_stack.sh f300
# 2. the combination (ORACLE_COST_SELECTOR_BUILD must be unset)
unset ORACLE_COST_SELECTOR_BUILD
export ORACLE_COST_COMBO_D=3792734573687734272 ORACLE_COST_SELECTOR=183459,71,62 ORACLE_COST_SELECTOR_COEF=300
export R S; $M/combo/run_stack_combo.sh fc $S/f300   # combo_cuts, step6_mbu, step6_assemble, unlookup, copy_redesign, batch_overlap
C="python3 -m research.oracle_cost.combo_run"
$C price_fixed $S/fc $S/fc_cr $S/fc_asm $S/fc_pf
$C lock_m $S/fc_cr $S/fc_pf/price_fixed.json $S/fc_asm 183459,71,62 fused 82950 1 $M/combo/lock_m.json
$C phase_oracle price $S/fc_cr $S/fc_bo.json $S/fc_asm $M/combo/phase_oracle_price.json 82950 1
$C lever_replay $S/fc_cr/step_wv4_s0 8 $M/combo/replay8_wv4_s0.json 0 $S/fc_cr/unlookup
$C lever_replay $S/fc_cr/step_wtree_s0 8 $M/combo/replay8_wtree_s0.json 0 $S/fc_cr/unlookup
$C combo_cuts splice $M/step4_splice.json $S/fc/combo_cuts.json $M/combo/step4_splice.json
$C bias_lock $M/combo/step4_splice.json $M/f300/fold.json results/call_count/tail_cert/r1/tail_cert.json \
  $M/combo/bias_lock.json
python3 -m research.oracle_cost.combo_checks 3792734573687734272 183459 71 $M/combo/phase_check.json
```

`run_stack_combo.sh` (in this folder) runs the same steps as `run_stack.sh`, each through `combo_run`.
Large inputs that are not committed are listed with their sha256 in `uncommitted_inputs_sha256.json`.
Packages installed in the cloud copy for these runs: numpy 2.5.3, scipy 1.18.1, numba 0.68.1, mpmath 1.4.1.
