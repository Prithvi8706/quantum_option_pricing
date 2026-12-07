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
