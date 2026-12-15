# Reaction charge for measurement-dependent corrections (12 Dec 2026)

> [Current comparison](../CANDIDATE.md) leads with all feedback and shows both window policies.

The original dev scheduler applies the fix-up of a measured uncompute (MBU, kind 7) in the same layer
as its X measurement, and starts the table-undo CZs (kind 9) without waiting for the MX outcomes
they depend on (`research/oracle_cost/react_charged.py` docstring has the file and line numbers;
found in the redesign check of 12 Dec). A CCX costs one layer because its output waits for one
reaction. This folder prices the two corrections the same way, as an opt-in switch, and reprices
the lock (524 layers) and the combination build (406 layers) with it.

Labels: meas = depth from the schedulers on the built gate lists; comp = derived from meas depths
by the M formula; lit = from a cited source. No estimate is used below.

## The option

`react_charged.py`, switch `react`:

- `off`: the repo's rule. Checked equal to the pinned schedulers on every leaf, unlookup, selector
  and reflection of both builds, and every schedule x variant x model row equals the committed
  `lock_m.json` (40 of 40 rows per build).
- `mbu`: an MBU fix-up CZ(a, b) is known one layer after the X measurement, so the next X-type use
  of a or b waits one layer (same rule as a CCX output). Z-type and control uses commute with the
  CZ and do not wait.
- `all`: `mbu` plus every table-undo CZ waits one layer after the last MX before it. This covers the two
  explicit feedback types in these leaf lists.

`react_price.py` composes the call exactly as `lock_m.py` does (financial + selector + 1 if fused
+ 1 + reflection, the same T supply and the same M formula) for every react value.

### Correction placement

The clocks charge a fixed placement policy. They do not exclude cheaper exact propagation.
For a copy a = d and measured AND of a and b, outcome m leaves phase
(-1)^(m a b). Erasing a with CX(d,a) while feedback is pending leaves (-1)^(m d b).
A later CZ(d,b)^m cancels it. The three-layer schedule overlaps the erase with
feedback where the fixed rule charges four. The sign identity holds for all eight
branches. A CCX into a controlled by b and x also permits a quadratic correction,
since (a XOR bx)b = ab XOR bx. With independent controls the extra term may be cubic.
Simply dropping the phase is unsafe. No such savings are taken in the prices.

Measured outcome on both builds: `all` equals `mbu` on every leaf, so the table-undo waits cost
nothing here (the MX of a table comes early and its CZs are off the critical path). All of the
extra cost is the MBU fix-ups.

## 406-layer combination build (C3 + S1 + E3 + A1, `combo/`)

| | off (repo) | charged (mbu = all) |
|---|---|---|
| Layers per call, multi | 406 (meas; financial 371, selector 18, reflection 15, schedule wtree_s0) | **671** (meas; financial 606, selector 33, reflection 30, schedule wv4_s0) |
| M multi at 100 ns / 1 us / 10 us | 3.857 / 38.57 / 385.7 (comp) | **6.331 / 63.31 / 633.1** (comp) |
| Reaction time for M = 10, multi | 259.3 ns (comp) | **158.0 ns** (comp) |
| Layers per call, tree | 643 (meas) | 879 (meas) |
| M tree at 100 ns / 1 us | 6.069 / 60.69 (comp) | 8.272 / 82.72 (comp) |
| Reaction time for M = 10, tree | 164.8 ns (comp) | 120.9 ns (comp) |
| Layers per call, free | 302, supply bound at 336.85 (meas) | 573, depth bound (meas) |
| M free at 100 ns / 1 us | 3.211 / 28.86 (comp) | 5.416 / 54.16 (comp) |
| Reaction time for M = 10, free | 346.5 ns (comp) | 184.6 ns (comp) |
| multi_all layers, M at 100 ns | 11,422, 106.68 (meas, comp) | 11,685, 109.14 (meas, comp) |

## 524-layer lock (`f300/`)

| | off (repo) | charged (mbu = all) |
|---|---|---|
| Layers per call, multi | 524 (meas; financial 491, selector 16, reflection 15, schedule wv4_s0) | **873** (meas; financial 812, selector 29, reflection 30, schedule wv4_s0) |
| M multi at 100 ns / 1 us / 10 us | 4.958 / 49.58 / 495.8 (comp) | **8.216 / 82.16 / 821.6** (comp) |
| Reaction time for M = 10, multi | 201.7 ns (comp) | **121.7 ns** (comp) |
| Layers per call, tree | 822 (meas) | 1,136 (meas) |
| M tree at 100 ns / 1 us | 7.740 / 77.40 (comp) | 10.671 / 106.71 (comp) |
| Reaction time for M = 10, tree | 129.2 ns (comp) | 93.7 ns (comp) |
| Layers per call, free | 392, supply bound at 413.73 (meas) | 747, depth bound (meas) |
| M free at 100 ns / 1 us | 3.929 / 37.26 (comp) | 7.040 / 70.40 (comp) |
| Reaction time for M = 10, free | 268.4 ns (comp) | 142.0 ns (comp) |
| multi_all layers, M at 100 ns | 11,799, 110.20 (meas, comp) | 12,140, 113.39 (meas, comp) |

At 1 us with the historical overhead the largest integer depth at parity is 99. With the
charge the 406 build is 671 layers, about 6.7x that.

Reproduction: `run_react.sh` (needs the copy_redesign and step6_assemble scratch dirs of both
builds, rebuilt on 12 Dec from dev df7c6f2c with the commands in `combo/run_stack_combo.sh` and the
lock's run_stack; the rebuild reproduced every committed value above). Outputs `react_lock.json`,
`react_combo.json`; printed summaries in the `.txt` files.

## Limits

- Schedules are copy_redesign's, chosen under the repo's rule. They were not re-optimised for the
  charge; a batching that knew about the wait could recover some layers.
- The v4 level model (`step6_mbu.depth`) and copy_redesign's older models
  (`phase_oracle_price.json`) are not repriced: they are not X/Z aware.
- The tables above retain the historical step-7 window overhead.
- A table-undo CZ waits for every earlier MX in its leaf, which is conservative within a leaf.
- A correction pending at a leaf's end is charged through the leaf's depth, as the call composes
  leaves in sequence.

### Scope of the comparison

This table deliberately holds the window at 597,280 for historical comparison.
See [the new ledger](../CANDIDATE.md) for a separate scalar window charge and
the revised confidence budget. The implementation permits immediate reuse of a
measured target. A platform needs reset within that slot or replacement wires.
Classical parity and correction selection are assumed to fit within one reaction.
The tree_all and multi_all models still merge stars, so neither establishes
a disjoint two-qubit schedule on arbitrary dirty targets. The 114-layer W0 floor
has no new feedback audit. The v4 manuscript remains historical.
