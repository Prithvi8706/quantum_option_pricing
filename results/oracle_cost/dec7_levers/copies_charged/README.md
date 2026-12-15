# Dec 7: the lever stack with fan-out copies charged

Question (Prithvi, Dec 7): does M stay under 10 once the free CX fan-out copies are paid for?
Answer: no. With cut 3 removed M is 12.83; with every copy charged it is 18.99 at best (multi-target CNOT) and 27.87
with 2-qubit CX trees. Every number here is measured on built circuits; nothing is estimated.

## 1. Cut 3 removed (the reviewer packet's method)

`step5_assign ... none` (new mode: no fan-out leaf, every narrow add, sub and lt stays Brent-Kung), then step6_mbu,
step6_assemble and unlookup, on levers 1 + 4 + 5 (d = 14) with lever 2. Counting is v4's (copies elsewhere still free).

| Build | CCX / iterate | Toffoli depth | Supply | M (step 7) |
|---|---:|---:|---:|---:|
| Levers 1+2+4+5, all cuts (committed, 4fc44e6d) | 14,255,998 | 726 | 570.24 | 8.312 |
| **Levers 1+2+4+5, cut 3 removed** | 13,487,838 | **1,124** | 539.51 | **12.833** |
| (packet: no levers, cut 3 removed) | 23,304,142 | 1,402 | 932.17 | 15.990 |

Removing cut 3 costs 398 layers here (the packet measured 462 on the no-lever circuit). The levers still take
3.16 off M (15.99 to 12.83), but the result is above 10. Replay: `cut3_removed_on_levers1245/replay8.json`.

## 2. Every copy charged (`research/oracle_cost/copy_charged.py`)

A copy is a CX whose target holds |0> before it (it writes a copy) or after it (it erases one), decided exactly by
step6_mbu.Tracker value labels. That covers the step 2d and step 3 doubling trees, cut 3's prefix copies, the
decoders and pool copies, the copy of a result into its out wires, and the batch argument fan-out (the most calls in
one batch that read one variable, up to 468). The script reschedules every gate list ASAP under commutation and
prices copies two ways:

- **multi**: every fan-out from one value is one round of one layer (one multi-target CNOT, lattice surgery),
  whatever shape it was written in (tree, chain or star). The cheapest honest price.
- **tree**: the i-th copy of a round lands ceil(log2(i + 1)) layers in (2-qubit CX doubling tree).

Copy layers never share a wire with a Toffoli layer; every other Clifford stays free, as in v4. Batches are the step 6
schedule unchanged. "free" is the same commutation schedule with copies free, kept as a check: it is below v4's
list-order count everywhere, so the charged numbers are not inflated by the scheduler.

| Build | v4 count | free (same scheduler) | multi | tree |
|---|---:|---:|---:|---:|
| No levers (step 7 branch) | 11.109 | 11.109 (supply binds) | 25.780 | 40.862 |
| Lever 2 alone | 10.459 | 9.982 | 25.189 | 39.771 |
| Lever 1 | 9.695 | 9.695 | 23.599 | 37.954 |
| Levers 1+2 | 9.244 | 8.903 | 22.827 | 36.501 |
| Levers 1+2+4 | 9.085 | 8.744 | 22.327 | 35.456 |
| Levers 1+2+4+5 (all cuts) | 8.312 | 7.994 | 20.760 | 33.457 |
| **Levers 1+2+4+5, cut 3 removed** | 12.833 | 9.698 | **18.988** | **27.869** |

Iterate depths (multi / tree): all cuts 1,822 / 2,940; cut 3 removed 1,666 / 2,448. The T supply (539.5 to 972.3)
no longer binds anywhere.

What survives: every lever still lowers M under both prices (lever 1 by 2.2, lever 2 by 0.6 to 0.8, lever 4 by
0.5, lever 5 by 1.6 under multi). Cut 3 does not: with copies charged its fan-out leaves are slower than Brent-Kung,
so the best charged build drops it.

What binds now: copy layers, not Toffolis. In the cut-3-removed build under multi, the per-batch tallest leaves are
the Brent-Kung adders (313 + 313 layers over both passes), the lookups (208 forward, 120 unlookup), the constant
multipliers (123 + 123) and the comparators (54 + 54); batch argument fan-out adds 56.

## Checks

- `copy_charged.py` reproduces the v4 count exactly (financial, selector, reflection, iterate) for every build.
- The cut-3-removed circuit: step6_mbu static proofs and lane checks, step6_assemble's own step 5 assert, unlookup
  lane proofs, and an 8-seed replay (`cut3_removed_on_levers1245/replay8.json`). Bias is unchanged (same arithmetic,
  2.9015e-4).
- The charged models change no gates, so the existing replays of each build stand.

## Limits

- Batches are not re-optimised for charged depths, and no leaf was redesigned for charged copies (for example a
  copy-light adder). Both could lower the charged numbers; neither is measured.
- An erase made from a different copy of the value than the one that wrote it is not recognised by the labels and
  counts as a free XOR, so charged depths can only be low by those gates, never high.

## Needs human review

`copy_charged.py` (copy definition, commutation rules, the two prices, re-rooting) and the `none` mode in
`step5_assign.py`.

## 3. Redesign and regroup with copies charged (Dec 7, measured)

Built on 73dbf7c7 (levers 1+2+4+5, cut 3 removed) and priced with `copy_charged.py`. Code:
`research/oracle_cost/copy_leaves.py` (new leaf builders) and `research/oracle_cost/copy_redesign.py` (builder
identification, equivalence checks, MBU rewrite, unlookup, regroup, pricing). Output: `redesign/`.

Leaf redesign rule: take gates off the critical wires or move them to fresh wires; never only reorder gates so a copy
label becomes an XOR. Changes:

- Brent-Kung adders and comparators: in-place prefix node (G written into the high G wire, P on a fresh wire and
  emitted first so the P chain runs ahead of G); comparator propagate kept in place in the inverted wire.
- Wallace multipliers (plain and constant): 1-Toffoli in-place full adder (Cuccaro MAJ form, fresh carry wire),
  in-place half adder, in-place final rows.
- Lookups and unlookups: decoder low child computed in place (CCX into the high child, CX back into the level wire).
- Fan-out shift: one copy register and one difference register per stage, so fan-outs run in parallel at the start
  and clears at the end.

Per leaf, MBU form, depth before -> after (multi / tree): add64 17 -> 13 multi; sub56 17 -> 13; lt48 14 -> 9;
multiplier 47 -> 25 / 61 -> 35 (Toffolis 7,714 -> 5,510); constant multiplier 41 -> 22 / 46 -> 26; exp lookup
31 -> 17 / 45 -> 31; shift tree 114 -> 60 (multi 26 unchanged, qubits 1,568 -> 2,432). Every other redesigned leaf
uses fewer qubits.

Regroup: batches re-packed with `step5_schedule` under depth weights for each price (v4, multi, tree) and slack 0 or 2;
every schedule priced under every model.

| Schedule | v4 count | multi | tree |
|---|---:|---:|---:|
| wv4_s0 | 9.323 | 12.515 | 20.464 |
| wv4_s2 | 9.459 | 12.628 | 20.305 |
| **wmulti_s0** | **9.119** | **12.253** | 19.851 |
| wmulti_s2 | 9.187 | 12.401 | 20.419 |
| wtree_s0 | 9.800 | 13.003 | 19.579 |
| **wtree_s2** | 9.618 | 12.798 | **19.374** |

Against section 2 (cut 3 removed): v4 count 12.833 -> 9.119, multi 18.988 -> 12.253, tree 27.869 -> 19.374.

Best builds: multi (wmulti_s0, 41 batches) iterate 1,073 = financial 1,001 (of which batch fan-out 56) + 2 x
selector 28 + 1 + reflection 15. Tree (wtree_s2, 44 batches) iterate 1,700 = financial 1,616 (batch fan-out 308) +
2 x 34 + 1 + 15. Toffolis per iterate 13,487,838 -> 11,853,996; T supply depth 474.2, so depth binds everywhere.
Logical qubits 9,727,839 (cap 10M). The redesigned alias lookup is small enough that all 476 calls fit one batch.

What binds after (wmulti_s0, per-batch tallest leaves summed over both passes):
- multi: adders 237 + 237 of 1,001 (the sequential add waves in batches 6-13 and the 416 -> 1 add reduction tree in
  batches 23-31), constant multipliers 64 + 64, batch fan-out 56, comparators 53 + 53, lookup 39 / unlookup 18,
  shift 26 + 26, multiplier 25 + 25, select 24 + 24.
- tree: batch fan-out 328, select 208 + 208 (16 per pass, flag fanned out to 72 copies), adders 163 + 163, lookup 80 /
  unlookup 34, constant multipliers 78 + 78, shift 60 + 60.

M 10 under multi needs iterate about 875, about 199 layers fewer. Not built and not estimated: carry-save
accumulation for the add chain and reduction tree (a graph change, not a leaf change), and a cheaper select fan-out
under tree.

### Checks (redesign)

- Each new leaf matches its original on every input: lookups over all 2^q addresses, others on 256 lanes (all zeros,
  all ones, random, dirty outputs); same outputs, both leaves' private wires clean, arguments restored
  (`redesign/leaf_checks.json`, 16 leaves + 3 unlookups, all pass).
- MBU rewrite of each new leaf passes the step6_mbu static proof; unlookups pass the static proof and
  `unlookup.lane_proof` (seeds 31, 32) and use no more qubits than their forward leaf.
- `price()` reproduces the section 2 numbers exactly on the old leaves.
- 8-seed replay of both best schedules: `redesign/replay8_wmulti_s0.json`, `redesign/replay8_wtree_s2.json`.
- Bias unchanged: same arithmetic map, outputs bit-equal (2.9015e-4).

### Limits (redesign)

- Still a resource estimate on v4's machine, not hardware. Copies-free count (9.119) is below 10 but copies are not
  free on any real layout.
- Only local leaf redesigns and regrouping were tried; the add chain and reduction tree keep their graph shape.

### Needs human review (redesign)

`copy_leaves.py` (in-place prefix node, 1-Toffoli full adder, in-place decoder, shift registers) and
`copy_redesign.py` (builder identification, equivalence harness, regroup weights).

## 4. Carry-save sums (Dec 7, measured)

Question (Prithvi, Dec 7): build carry-save on the path sums and the 416-term sum, and measure it with copies charged.
Answer: with multi-target CNOT copies charged, M is **9.459** (was 12.253). With CX-tree copies it is 16.081 (was
19.374); copies free, 6.870 (was 9.119). Measured on built circuits, same pipeline and same copy pricing as section 3.

What changed: `research/oracle_cost/carry_save.py` adds the IR op `csum` (out_j = sum of listed arguments +
constant_j, mod 2^72) and rewrites every chain of two-operand adds into one csum node. The graph has three kinds:

| Chain | Count | Adds replaced | Leaf | Proved width w |
|---|---:|---:|---|---:|
| log-price prefix (per asset: inc, drift, 6-level prefix) | 8 | 354 each | 104 args -> 52 outputs, Sklansky in carry-save form | 47 |
| basket sum (per date) | 52 | 7 each | 8 args -> 1 | 52-57 |
| 416-term average | 1 | 415 | 416 args -> 1, Wallace | 63 |

Each leaf keeps the partial sums as two rows (in-place one-Toffoli full adders from `copy_leaves.py`) and runs one
Brent-Kung carry-propagate add per output at the end. 884 single adds with no add neighbour stay as they are.

| Model | Best schedule | Iterate | M before (section 3) | **M carry-save** |
|---|---|---:|---:|---:|
| copies free (v4 count) | wmulti_s2 | 599 | 9.119 | **6.870** |
| multi-target CNOT | wmulti_s2 | 827 | 12.253 | **9.459** |
| CX tree | wmulti_s0 | 1,410 | 19.374 | **16.081** |

All six schedules (`carry_save/copy_redesign.json`): multi 9.459 to 9.891, tree 16.081 to 16.580, all below the
section 3 best. Batches 41 -> 32. Toffolis per iterate 11,853,996 -> 10,769,684. T supply depth 430.8, so depth
still binds everywhere. Logical qubits 9,727,839 -> 9,501,471: the rewrite uses 226,368 fewer, not more (3,144
fewer SSA values, 13,919 -> 10,775, since intermediate sums are no longer held between batches; the largest leaf, the 416-term sum, needs 51,646 scratch).

What binds after (wmulti_s2, tallest leaf per batch, forward pass, `carry_save/binds.txt`):
- multi (376 per pass): carry-save sums 84 (prefix 38, average 28, basket 18), constant multipliers 65,
  comparators 62, lookup 39, select 36, shift 26, multiplier 25, remaining two-operand adds 24. Adders were 237 per pass before.
- tree (618 per pass): select 144 (flag fanned out to 72 copies), carry-save sums 112, constant multipliers 81,
  lookup 80, comparators 62, shift 60.

### Checks (carry-save)

- Rewrite: `ir.evaluate` of old and new graph on 12 random inputs; the output and every kept SSA value are equal.
- Each csum leaf (9 distinct) exact on full random 72-bit words, edge words and dirty outputs, arguments unchanged,
  scratch clean, literal inverse restores (`carry_save/carry_save_checks.json`); small shapes also checked.
- Width promise: `carry_save_bits` w is proved on `interval_bounds.bound_graph` for every call before storage
  (`validate_csum`, through the same narrow-validator hook), else the compile stops.
- step6_mbu static proof and lane check pass on every csum leaf (it asserts both for every leaf).
- 8-seed replay of both best schedules (`carry_save/replay8_wmulti_s2.json`, `carry_save/replay8_wmulti_s0.json`):
  all pass, circuit equals graph, exponent words match, every input and workspace bit restored.
- Bias unchanged: same arithmetic map (every value equal), outputs bit-equal in the replay (2.9015e-4).

### Limits (carry-save)

- Still a resource estimate on v4's machine, not hardware. Multi-target CNOT pricing assumes one layer per fan-out
  round; under 2-qubit CX trees M is 16.08.
- The select fan-out (tree) and the end constant multipliers were not touched.

### Needs human review (carry-save)

`carry_save.py` (graph rewrite, leaf builder, `validate_csum`) and the three additive hooks: `ir.py` (csum
evaluate), `interval_bounds.py` (csum bounds), `step4_narrow.narrow_validators` (csum contract check).

## 5. Tail cuts and batch copies (Dec 7, measured)

Question (Prithvi, Dec 7): fully exhaust the known circuit cuts (fold the end constants, top-bit comparators, batch
copies, cut the select fan-out that binds under CX trees), each alone and stacked, with copies charged.
Answer: stacking all five tail cuts with batch copies gives M **6.711** with multi-target CNOT copies (was 9.459),
**10.266** with CX-tree copies (was 16.081) and **4.766** with copies free (was 6.870). Measured on built circuits,
same pipeline and pricing as sections 3 and 4. Under CX trees M is still above 10 (iterate 898; M 10 needs about 875).

Start: head 77d0b0e4 rebuilt from committed code, matched 6.870 / 9.459 / 16.081 exactly (`head_batch_overlap.json`).

What the cuts are (`research/oracle_cost/tail_cuts.py`; the tail is
Y = select(max_j basket_j < H, cmul_d(positive(cmul_a(A) - K)), 0) with A the 416-term sum):
- **fold**: the two end constant multipliers and the sub leave the circuit; n K goes into the csum constant (exact)
  and the scale d / n goes into the selector constant (c' = 8,258,101, b' = 77, yb 62; was 211, 53, 46). Rounding
  c' is a literal error rho = 9.264e-9, at most 40 rho = 3.71e-7 dollars on the payoff.
- **barrier**: max_j basket_j < H == AND_j (basket_j < H). The 102-node select/lt tournament becomes 52 compares
  against H and one AND-tree leaf (IR op `allflags`). Exact.
- **topbit**: x < C == floor(x / 2^k) < C / 2^k when C has k trailing zeros. Applied to the compares against H
  (k = 42; 6 leaf widths, 49 to 54 bits). Exact. The 468 alias compares are input against input and are untouched.
- **merge**: select(f, g(positive(z)), 0) == select(f AND z >= 0, g(z), 0); the positive leaf leaves the critical
  path and z's sign bit joins the AND tree. Exact.
- **clip**: the 416 clamp pairs min(max(x, -2^44), 3 2^42) become one leaf each: both flags by top-bit compares in
  parallel, keep = [lo <= x < hi], one fan-out of keep (and of each flag to the 1-bits of its constant), one Toffoli
  layer out ^= x AND keep. Exact. This is the cut for the select fan-out under CX trees: it removes one of the two
  serial 72-wire select fan-outs per clamp and runs the two compares side by side.
- **batch copies** (`research/oracle_cost/batch_overlap.py`): constants read by many calls are set on each reader
  by X gates (free in every model) instead of fanned out, and a batch's fan-out or erase overlaps its neighbour
  when the neighbour does not touch the copied variables and the copy layers fit in its depth (qubit peak checked
  against the 10,000,000 cap). Pricing only; the circuit is the same.

### Each cut alone, then stacked (best schedule per price; "+ batch" adds batch copies)

| Build | Free | Multi | Multi + batch | Tree | Tree + batch | Logical qubits |
|---|---:|---:|---:|---:|---:|---:|
| Head (carry-save, section 4) | 6.870 | 9.459 | 9.232 | 16.081 | 14.332 | 9,501,471 |
| fold | 6.302 | 8.914 | 8.687 | 15.853 | 14.150 | 9,501,182 |
| barrier | 5.575 | 7.915 | 7.620 | 13.787 | 11.788 | 9,497,800 |
| topbit | 6.847 | 9.437 | 9.210 | 16.081 | 14.377 | 9,501,471 |
| merge | 6.938 | 9.573 | 9.346 | 16.035 | 14.286 | 9,501,401 |
| clip | 6.734 | 9.141 | 9.096 | 14.036 | 13.923 | 9,470,615 |
| fold + barrier + topbit | 4.843 | 6.984 | **6.688** | 12.696 | 10.697 | 9,497,511 |
| fold + barrier + topbit + merge | 4.843 | 6.984 | **6.688** | 12.515 | 10.516 | 9,497,441 |
| fold + barrier + topbit + clip | 4.767 | 6.825 | 6.711 | 10.811 | 10.448 | 9,466,655 |
| **all five** | **4.766** | 6.825 | 6.711 | 10.629 | **10.266** | 9,466,585 |

Iterates for all five: free 409 (T supply 413.8 binds, so M uses 413.8), multi 595 / 585 with batch, tree 930 / 898
with batch. Batches 32 -> 18, forward calls 8,027 -> 6,723, Toffolis per iterate 10,769,684 -> 10,344,444.

Notes on the table:
- merge alone is worse than the head under free and multi (cause not traced); in the stack it helps under CX
  trees (10.448 -> 10.266) and changes nothing else.
- clip costs 0.023 under multi in the stack (6.688 without it, 6.711 with it) and helps under free and CX trees.
  All five is the committed choice: best under free and tree, 0.023 off the best under multi.
- topbit alone moves M by at most 0.02 and is 0.045 worse under tree + batch (cause not traced). Its leaves have
  Toffoli depth 10 to 12.
- The fold makes the selector longer (free 9 -> 14 layers, multi 28 -> 36, tree 34 -> 47) because c' has 11 one
  bits; the net is still a gain because the two end multipliers and the sub leave the iterate.
- Under copies free, T supply now binds (413.8 vs depth 409), so Toffoli count matters again in that model.

### Alternative: lighter selector constant (measured, not replayed)

`tail_cuts` with max_rho 2e-6 picks c' = 129,033, b' = 71 (8 one-bits instead of 11), rho 1.341e-6, so the fold's
literal term is at most 5.37e-5 dollars and the bias bound becomes 2.9015e-4 + 5.37e-5 <= 3.44e-4 (target 5.5e-4).
The selector gets shorter (free 14 -> 11 layers, multi 36 -> 34, tree 47 -> 42). With batch copies: multi
**6.666** (was 6.711), tree **10.152** (was 10.266), free 4.766 unchanged (T supply binds)
(`tail_cuts/stack_all5_light_selector/`). It spends about a fifth of the remaining bias headroom for these gains,
and it has not had the 8-seed replay, so it is not the committed choice.

### What binds after (all five, tallest leaf per batch, forward pass, `tail_cuts/stack_all5/binds.txt`)

- multi (256 per pass, was 376): carry-save sums 67 (prefix 38, basket sums and the 416-term sum in one batch 29), lookup 39, shift 26, multiplier 25,
  two-operand adds 24, constant multipliers 23, clip 20, compares 15, select 8, allflags 7.
- tree (411 per pass, was 618): carry-save sums 95, lookup 80, shift 60, multiplier 35, select 32 (the 468 alias
  selects), clip 32, constant multipliers 29, adds 24.

### Checks (tail cuts)

- Rewrite: `ir.evaluate` of old and new graph on 40 random inputs (18 paying); every kept SSA value (9,416) and Y
  equal; with fold, the selector probability gap is at most 3.48e-9 and the payoff gap 1.35e-7 dollars, inside
  the 3.71e-7 bound (`stack_all5/tail_cuts.json`).
- Each new leaf exact against its definition on random and edge words with dirty outputs, arguments restored,
  scratch clean, literal inverse restores: 6 topbit, 3 clip, 1 allflags, 1 csum (`stack_all5/tail_checks.json`).
  The folded selector: 1,692 cases, 0 failures.
- Width promises proved on `interval_bounds.bound_graph` before storage (topbit, clip, allflags through the
  narrow-validator hook), else the compile stops.
- 8-seed replay of both best schedules of the all-five stack (`stack_all5/replay8_wtree_s0.json`, `stack_all5/replay8_wv4_s0.json`): every seed passes, circuit
  equals graph, exponent words match, every input and workspace bit restored.
- Bias: barrier, topbit, merge and clip are exact (same arithmetic map). The fold adds at most 3.71e-7 dollars, so
  the bound is 2.9015e-4 + 3.71e-7 <= 2.9052e-4 (target 5.5e-4). This is an outward sum; the certificate was not
  rerun. The old 1/416 and floor terms of the removed multipliers stay in the certificate as over-counts.

### Limits (tail cuts)

- Still a resource estimate on v4's machine, not hardware. Under CX-tree copies M is 10.27, above 10.
- The fold's 3.71e-7 bias term uses the 40-rho cap the A2a certificate uses for the discount literal; that cap
  should be checked by a person for the new constant.
- Batch copies is a pricing pass: it assumes X-gate constant loads and overlap of copy layers with independent
  neighbours, which the schedule files do not yet spell out gate by gate.

### Needs human review (tail cuts)

New: `research/oracle_cost/tail_cuts.py` (rewrites, five leaf builders, validators, fold selector choice),
`research/oracle_cost/batch_overlap.py` (copy pricing with constants and overlap). Edits: `ir.py` (allflags and
clip evaluate), `interval_bounds.py` (allflags, clip and the barrier select bounds), `compact_storage.py`
(allflags mask), `step4_narrow.narrow_validators` (topbit, allflags, clip contracts), `step5_selector.py`
(ORACLE_COST_SELECTOR override), the selector shift `+ 53` -> `+ B` in step6_assemble, copy_redesign,
copy_charged, step5_schedule, step5_assign and carry_save, and `copy_redesign.builders` (new lowerings).
