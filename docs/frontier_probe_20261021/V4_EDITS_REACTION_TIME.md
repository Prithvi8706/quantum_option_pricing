# Suggested v4 edits: the layer time as a reaction time (11 Dec 2026, not applied)

> **Historical snapshot.** The v4 analysis predates the charged combination result. Its tables, floors and conclusions require re-evaluation. The capped hardware allocation is 0.0068. Read the [capped candidate](../../results/oracle_cost/m_lock/CANDIDATE.md) for current assumptions, figures and release checks.

`FRONTIER_NEGATIVE_RESULT_DRAFT_v4.md` is left unchanged. As with `V3_EDITS_CURRENT.md`, these edits go into the
next version only after the human checks listed in v4's status block (P2, A2a, U1) and, for edit 5, the review
items in `results/oracle_cost/m_lock/LOCKED.md`.

Source for every number below: `results/oracle_cost/m_lock/REACTION_TIME.md` (the M lock at other layer times,
comp by linear scaling) and the sources it lists (lit). v4's own headline (no certified tenfold, M ≤ 1) does not
change: longer layers only raise M.

## Edits

1. **Abstract (v4 line 108).** Replace "100 ns logical layers" with "100 ns logical layers (the time-optimal limit
   of Fowler [arXiv:1210.4626], which assumes instantaneous decoding and feed-forward; assm, q+)".

2. **§2 conventions table, row "Logical layer time" (v4 line 248).** Primary cell becomes "100 ns: Fowler's
   idealised time-optimal limit; one layer is one reaction step (measurement, decode, feed-forward)". Sensitivity
   cell stays "10 ns, 1 µs, 10 µs" and adds "published reaction times are 1 µs (optimistic: Litinski 2019; McArdle
   et al. 2025) to 10 µs (common: Gidney and Ekerå 2021; Gidney 2025; Jin et al. 2026)".

3. **§4.3 hardware coverage (v4 lines 561-562).** After "550 ns at d = 3" add: "A 446 ns decode-feedback loop
   (readout pulse excluded) is reported at d = 3, with under 1 µs projected at d = 21 [Liu et al. 2026]; measured or
   projected decoder latencies at useful distance are 6.5 to 63 µs [Google Quantum AI 2024; Caune et al. 2024; Jin
   et al. 2026]. Latency-hiding methods (speculative window decoding [Viszlai et al.], conditional-correction
   sinking [Cicero et al.]) reduce feed-forward stalls by up to about 2x but not below one readout plus one decode."

4. **§6, "What a hardware programme would have to show" (v4 lines 717-719).** Add after the 550 ns sentence: "Both
   numbers are reaction times: v4's layer is one CCX layer with Cliffords merged, so the code-cycle time is not the
   comparison."

5. **New paragraph, §6 or §8 (only after the lock's review items are cleared).** The December M lock is not in v4.
   If it enters the paper, state it with the layer time as a condition:

   > The December oracle build (`results/oracle_cost/m_lock/`) reaches M = 4.958 (multi-target CNOT price; tree
   > 7.740, copies free 3.929) at the 100 ns layer, so it beats the classical baseline (M < 10) but not tenfold
   > (M ≤ 1). M is linear in the layer time: 49.6 at 1 µs and 495.8 at 10 µs. The build beats classical only if
   > the logical reaction time is at most about 202 ns (tree 129 ns, copies free 268 ns). No published hardware or
   > projection reaches this at a useful code distance.

## Discrepancy to settle before edit 5

v4 §6 item 2 says the project's compiled iterate has a Toffoli depth of 201,263 (window M 2,290) and that "no
construction in this project approaches the all-free floor" (114 layers). The locked build's iterate is 524 layers
(multi) at N = 82,950 calls (the $27.31 cap), against v4's N of 100,924. The lock does not contradict v4's headline
(4.958 > 1, and 524 > 114), but the "compiled iterate" sentence and its M of 2,290 are out of date once the lock is
in the paper. Bringing the lock in therefore needs its own edit list, not only the wording above.
