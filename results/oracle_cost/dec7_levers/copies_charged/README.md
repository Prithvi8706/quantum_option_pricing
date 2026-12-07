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
