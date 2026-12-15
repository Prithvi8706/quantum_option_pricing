# M of the locked build depends on the logical reaction time (11 Dec 2026)

> **Historical snapshot.** Figures below use zero feedback wait unless labelled otherwise. Read the [capped candidate](CANDIDATE.md) for current assumptions, figures and release checks.

This note restates the claim of the M lock (`LOCKED.md`). It changes no code, no circuit and no number in
`LOCKED.md` or `LOCKED.json`. It only adds the layer time as an explicit condition on the claim.

Labels as in `LOCKED.md`: **meas** measured by a run, **comp** computed from measured inputs, **est** an estimate.
**lit** marks a number taken from a published source (list at the end).

## The claim

The locked build beats the classical baseline (M < 10) only if one logical layer takes about 200 ns or less.
At the 100 ns layer that v4 and the lock assume, M = 4.958 (multi-target CNOT price). That 100 ns is the
time-optimal limit of Fowler (2012), in which one non-Clifford layer costs one physical measurement and classical
decoding and feed-forward take no time. It is an idealised lower bound, not a hardware projection. Published
resource estimates use a reaction time of 1 µs (optimistic) to 10 µs (common), and at those times M is 49.6 and
495.8. No published hardware result or projection reaches about 200 ns at a useful code distance: the fastest
closed loops found are 446 ns (decode and feedback, readout pulse excluded) and 550 ns (closed loop), both at
distance 3 only.

So the result is a hardware target, not a demonstrated advantage: **the oracle beats classical once the logical
reaction time reaches about 200 ns**. Tenfold (M ≤ 1) is not reached at any layer time in the table below.

## What M depends on

`research/oracle_cost/lock_m.py`, line 13:

M = 10 (N max(iterate, supply) + 597,280) t / T_C

with N = 82,950 calls, T_C = 8.886479314695709 s, the iterate depth in layers from `LOCKED.json`
(`M_fixed_models.headline`: free 392, multi 524, tree 822), 597,280 overhead layers, and the supply depth
413.72876 layers at t = 100 ns (`f300/lock_m.json`, 4 T per AND at 1e12 T/s). The layer time t enters only as a
factor. The circuit, its depth in layers and N do not change with t.

v4's layer is a reaction step: one layer per CCX layer, with Cliffords merged into it (free price) or charged per
multi-target CNOT round (multi) or CX tree level (tree). So the published number to compare with t is the reaction
time (measurement plus decode plus feed-forward), not the surface-code cycle. This corrects `LOCKED.md` item 4 as
first written, which compared t with a 1 µs code cycle.

## M at other layer times (comp, linear scaling, not a run)

Same circuit, same N, same depths; only t changes. Free is supply-bound at 100 ns and becomes depth-bound
(392 layers) above about 105.5 ns, because the fixed 1e12 T/s supply then delivers more T per layer.

| Layer time t | Backed by | Free | **Multi** (headline) | Tree |
|---|---|---:|---:|---:|
| 100 ns | Fowler 2012, idealised limit (lit) | 3.929 | **4.958** | 7.740 |
| break-even, M = 10 | | 268 ns | **202 ns** | 129 ns |
| 1 µs | optimistic published reaction time: Litinski 2019; McArdle et al. 2025 Table I (lit) | 37.3 | **49.6** | 77.4 |
| 10 µs | common published reaction time: Gidney & Ekerå 2021; Gidney 2025; Litinski 2019 conservative; Jin et al. 2026 "typical" (lit) | 372.6 | **495.8** | 774.0 |

The 100 ns row is the locked value (`LOCKED.json`); the scaled rows reproduce it exactly at t = 100 ns.
Break-even times to one decimal: free 268.4 ns, multi 201.7 ns, tree 129.2 ns.

## The combination build (added 11 Dec, `combo/COMBO.md`, not the lock)

The build with the four depth cuts C3 + S1 + E3 + A1 needs 406 layers per call (multi) and 643 (tree) instead of
524 and 822 (meas). Same formula, same N; its T supply is 336.85 layers at 100 ns, and free is depth bound (302
layers) above about 111.5 ns.

| Layer time t | Free | **Multi** | Tree |
|---|---:|---:|---:|
| 100 ns | 3.211 | **3.857** | 6.069 |
| break-even, M = 10 | 346.5 ns | **259.3 ns** | 164.8 ns |
| 1 µs | 28.9 | **38.6** | 60.7 |
| 10 µs | 288.6 | **385.7** | 606.9 |

All comp from meas depths, linear scaling as above. The break-even time moves from about 202 ns to about 259 ns
(multi). At 1 µs the build is still about 3.9x above M = 10; M = 10 at 1 µs needs about 100 layers per call (comp).

## Why about 1 µs is the shortest defensible layer today

- A layer must still read out, decode and signal the choice. Fowler states that the 100 ns result "is
  fundamentally dependent on the assumption of fast classical processing and signalling" (lit).
- Measured and projected decoder latencies at useful distance are 6.5 µs (ASIC estimate, d = 19; Jin et al. 2026)
  to 63 µs (measured, d = 5; Google Quantum AI 2024); the best measured response at a useful scale found is 9.6 µs
  (Caune et al. 2024) (lit).
- The fastest loops are 550 ns closed loop at d = 3 (Yang et al. 2026) and 446 ns decode-feedback at d = 3,
  readout pulse excluded, projected under 1 µs at d = 21 (Liu et al. 2026; projection, not measured) (lit).
- Latency-hiding methods (speculative window decoding, Viszlai et al.; conditional-correction sinking, qSink, Cicero et al.)
  reduce feed-forward stalls by up to about 2x but do not bring the reaction time below one readout plus one
  decode (lit). v4's reaction-depth convention already merges Cliffords freely, which is the ideal form of the
  second method, so it gives no further gain here.

## Suggested paper wording

> We report M at a logical layer time of 100 ns, the time-optimal limit of Fowler [arXiv:1210.4626], in which one
> non-Clifford layer costs one physical measurement and classical decoding and feed-forward are assumed
> instantaneous. This is an idealised lower bound, not a hardware projection. Published resource estimates assume a
> reaction time of 1 to 10 µs [Litinski 2019; Gidney and Ekerå 2021; Gidney 2025; McArdle et al. 2025], and the best
> measured or projected decoder latencies at useful code distance are 6.5 to 63 µs [Google Quantum AI 2024; Caune et
> al. 2024; Jin et al. 2026]. Since M is linear in the layer time, M = 49.6 at 1 µs and 495.8 at 10 µs for the
> multi-target CNOT price. The oracle beats the classical baseline (M < 10) only if the reaction time is at most
> about 200 ns. Latency-hiding methods (speculative window decoding [Viszlai et al.], conditional-correction sinking
> [Cicero et al.]) reduce feed-forward stalls by up to about 2x but do not bring the reaction time below one readout plus one
> decode; the best projection at distance 21 is under 1 µs [Liu et al. 2026].

## What this note does not change

- The review items in `LOCKED.md` (phase oracle and fuse, batch overlap, A2a with the capped payoff, the tail delta,
  multi_all, the old bias gap) still stand. Human review of P2, A2a and U1 is still the gate for any claim.
- v4's own headline (no certified tenfold, M ≤ 1) is not affected: the locked build is above M = 1 at every layer
  time here. Edits that would bring this condition into the manuscript are listed, not applied, in
  `docs/frontier_probe_20261021/V4_EDITS_REACTION_TIME.md`.

## Sources (lit)

Read on 11 Dec 2026 through a fetch tool that summarises pages, so quotes are short. Details and the full table:
the channel note `layer-time/LAYER_TIME.md` (not in this repository).

| Source | Number used here |
|---|---|
| Fowler, Time-optimal quantum computation, arXiv:1210.4626 (2012) | 100 ns per T layer, instant classical processing |
| Litinski, A Game of Surface Codes, arXiv:1808.02892, Quantum 2019 | reaction 1 µs optimistic, 10 µs conservative |
| Gidney and Ekerå, RSA-2048 in 8 hours, arXiv:1905.09749, Quantum 5, 433 (2021) | 10 µs reaction |
| Gidney, RSA-2048 with less than 1M qubits, arXiv:2505.15917 (2025) | 10 µs reaction |
| McArdle, Dalzell, Kubica, Brandão, arXiv:2510.26078 (2025) | 1 µs reaction (Table I) |
| Google Quantum AI, below threshold, arXiv:2408.13687 (2024) | 63 µs average decoder latency, d = 5 |
| Caune et al., arXiv:2410.05202 (2024) | 9.6 µs decoding response |
| Yang et al., arXiv:2605.04892 (2026), abstract | 550 ns closed loop, d = 3 |
| Jin, Yelin, Gu, arXiv:2611.26447 (2026) | 6.5 µs ASIC estimate at d = 19; about 10 µs "typical" |
| Liu, Lee, Xu, Huang, Wu, arXiv:2603.16203 (2026), partly read | 446 ns decode-feedback at d = 3; under 1 µs at d = 21 projected |
| Viszlai et al., SWIPER, arXiv:2412.05115 (2024, under review) | speculative window decoding, reaction time up to 50% better |
| Cicero, Altamura, Granath, Trancoso, qSink, arXiv:2611.36028 (2026) | up to 1.18x end to end (1.32x with SWIPER) |
