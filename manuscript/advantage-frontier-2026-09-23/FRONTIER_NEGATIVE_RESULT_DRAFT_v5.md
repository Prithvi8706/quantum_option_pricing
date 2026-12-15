# A scoped negative result for quantum pricing of a knock-out basket: a built oracle reaches classical parity only at an idealised reaction time

**Draft manuscript v5.** 15 December 2026. Affiliation: VIT Vellore.

**Authors:** [PLACEHOLDER: author list, to be decided by the author].
**AI-use statement:** [PLACEHOLDER: to be written by the author; the project log is `AI_USE_LOG.md`].

This is an **AI-assisted draft**. It asserts no review outcome and no submission. It replaces the conclusions of
`FRONTIER_NEGATIVE_RESULT_DRAFT_v4.md`, which stays in the repository unchanged as the historical record.

## Status

- **What changed since v4.** v4 priced an idealised oracle floor. v5 prices an oracle that is built as a gate list,
  basis-replayed and charged for the reaction time of its measurement-based corrections. The release gates are in
  [CAND] L101-114. [PLACEHOLDER: the clean-rebuild log that passed these gates is in the reviewer's rebuild dossier
  of 15 December, not in the repository; [CAND] L122 still lists that gate as open. Commit the log or keep this
  wording.]
- **Open gates** ([CAND] L122-135): a physical schedule (wire use, decoder latency, reset, factories, routing);
  review of the 0.0068 hardware premise and the cap-tail numerics; a recheck of P2, A2a and U1 before any
  unconditional accuracy statement; human review of the items in §8.
- **Single source of numbers.** `results/oracle_cost/m_lock/candidate.json` and `results/v5_departures/run001/
  departures.json`. Every number below comes from a file named by a source key, or is a product or ratio of such
  numbers; derived values are marked (derived) and are recomputed by the number check in Appendix B.

**Number rule** (unchanged from v4). Each number carries a label and a direction:
- labels: **meas** (measured), **mod** (modelled), **assm** (assumed), **lit** (literature, with citation);
- directions: **q+** (quantum-favourable), **q−** (against quantum), **0** (neutral).

Where a measured input was uncertain, the quantum-favourable (QF) end is taken, as the Stage C specification
requires ([SPC] §0.5). The classical comparator is the one exception: it is a minimum over validated methods
([SPC] §0.3), a classical-favourable (CF) choice, and is labelled.

### Source keys

Paths are relative to the repository root. Keys kept from v4 point to the files listed in v4's source table.

| Key | File | Producer |
|---|---|---|
| [CAND] | `results/oracle_cost/m_lock/CANDIDATE.md`, `candidate.json`, `candidate.sha256.json` | `research/oracle_cost/release_check.py` |
| [REACT] | `results/oracle_cost/m_lock/react/REACT.md`, `react_combo.json`, `react_lock.json`, `window_feedback.json` | `research/oracle_cost/react_charged.py`, `react_price.py`, `window_feedback.py` |
| [COMBO] | `results/oracle_cost/m_lock/combo/COMBO.md`, `combo_cuts.json`, `combo_checks.json`, `phase_check.json`, `replay8_wv4_s0.json`, `replay8_wtree_s0.json` | `research/oracle_cost/combo_*.py` |
| [LOCK] | `results/oracle_cost/m_lock/LOCKED.md`, `LOCKED.json`, `f300/lock_m.json` | `research/oracle_cost/lock_m.py` |
| [RT] | `results/oracle_cost/m_lock/REACTION_TIME.md` | literature record (11 Dec 2026) |
| [CAP] | `results/call_count/README.md`, `cap_final.json`, `tail_cert/r1/tail_cert.json` | `research/call_count/` |
| [DEP5] *new* | `results/v5_departures/run001/departures.json` | `research/v5_departures/departures_build.py` |
| [OV6] | `results/c10_challengers_20261022/overrides_run006.json` | `build_overrides_run006.py` (v4) |
| [P2] | `results/frontier_probe_20261021/p2/run002/p2_window.json`; `docs/frontier_probe_20261021/P2_DERIVATION.md` | v4 |
| [U1C], [A2A], [C10], [C09], [H16F], [P1], [SM], [LIT2], [REV], [KF], [EC], [SPC], [W0C] | as in v4 | v4 |
| [L1], [L2] | `manuscript/advantage-frontier-2026-09-23/literature/L1_PRIOR_ART.md`, `L2_VENUES.md` | literature screens |

---

## Abstract

We ask whether quantum amplitude estimation can price a discretely monitored knock-out basket (8 assets, 52
monitoring dates, one price to $0.001 at 99% confidence) ten times faster than the fastest classical method we
measured: preintegrated randomized quasi-Monte Carlo on a 16-core CPU, which takes **8.886 s** (meas, CF).

On the quantum side we built the oracle. It is a Clifford+T gate list with a phase-form payoff, a $27.31 payoff
cap and a fused carry-save selector. It was replayed on basis states (8 of 8 seeds on each of two schedules) and
scheduled in logical reaction layers. Measured corrections are charged one layer of reaction time before
dependent gates, as for a Toffoli output. One controlled Grover call then takes **671 reaction layers** and
**8,421,154 Toffolis** (meas). A certified window estimator needs **82,950 calls** (mod).

We report M, the quantum wall time divided by one tenth of the classical time: M = 10 is parity, M ≤ 1 is tenfold.

- **At Fowler's idealised 100 ns reaction step, M = 6.33** (6.39 with the more conservative window charge). The
  build is about 1.6× faster than classical, not ten times (mod).
- **Parity needs a reaction step of at most 158 ns** (156.5 ns). Published resource estimates assume 1 to 10 µs.
  There M = 63.3 and 633, so the build is 6.3× and 63× slower than classical (mod, lit).
- **Tenfold is out of reach at 10¹² T/s at any reaction time.** T supply alone keeps M ≥ 3.14 (mod).
- **Requirements.** Parity at 1 µs needs at most 93 to 99 reaction layers per call, against 671 built (mod).

These results use our primary convention, in which the classical comparator is left unchanged: practice
confidence intervals on one 16-core CPU. Section 5 reports, as a sensitivity analysis only, how M would move if
that convention changed. The sensitivity rows are not part of the result. The symmetric-confidence row in
particular rests on a distribution-free classical certificate that has not been reviewed (§4.3, §8).
The accuracy statement is conditional on an assumed 0.0068 share for all hardware failures and on human review of
the estimator certificate, the bias certificate and the mean bound, which is pending.

---

## 1. Introduction and scope

The project's foundation document, [WHY_NO_ADVANTAGE.md](WHY_NO_ADVANTAGE.md), explains why six constructions
failed to produce a significant advantage. The sixth, Failure 6, is the discretely monitored knock-out basket that
Stage C measured ([STAGE_C_STATUS.md](STAGE_C_STATUS.md)). v4 turned that construction into a frontier statement
against an idealised oracle floor. v5 replaces the floor by a built oracle.

This paper is a measured instantiation, for option pricing, of the published break-even argument (Babbush et al.
2021; Hoefler, Häner and Troyer 2023) [L1] N1. Its inputs are measured where earlier pricing analyses assumed
them:
- the classical side is the fastest timed method at the target accuracy and confidence;
- the quantum side is a built, replayed oracle with its reaction depth and Toffoli count counted from the gate list.

The **scope** of the claim is the conjunction of four things:
1. **This construction family.** A coherent fixed-point oracle for the capped payoff, in phase form, wrapped in
   certified window amplitude estimation (§4.2).
2. **The fixed task.** One discounted price of the contract in §2 at the binding cell, B8x52 at ε = $0.001.
3. **The strongest tested classical method.** Preintegration plus RQMC with faster arithmetic (§4.3) on a 16-core
   CPU, with practice confidence intervals.
4. **A logical cost model.** Reaction layers, a steady T supply and a stated hardware failure share. There is no
   physical schedule (§8).

**What the claim does not say.**
- It does not say that quantum advantage in option pricing is impossible.
- It does not say that the build is optimal. The charged schedules reuse the uncharged batch choices ([CAND] L134).
- It does not cover other tasks, other access models or untested classical challengers (§7, §8).
- The other three v4 decision cells (B4x12 at $0.01 and $0.001, B8x52 at $0.01) were not rebuilt. v4 placed them
  above the binding cell (mod).

---

## 2. The task and its conventions

**Contract** (unchanged from v4). An equal-weight basket knock-out call, with S0 = K = 100, barrier H = 140,
σ = 0.3, ρ = 0.4, r = 0.03 and T = 1. The payoff is e^{−rT}(A − K)⁺·1{every date basket < H}, where A averages over
all assets and dates. B8x52 monitors 8 assets on 52 dates.

**Payoff and error.**
- **Cap.** The payoff is clipped at S = 8192/300 = $27.307 (v4 used the support [0, 38.818]). The clipped tail is
  charged as bias (below) [CAP].
- The quantum-side payoff standard deviation is σ_q = 5.18340 (meas, uncapped) [EC].
- The output is one price within ε = $0.001 at 99% confidence.

**Conventions.** Fixed in [W0C] on 11 October 2026, with three additions for the built oracle. The primary value is
used for the claim; every other value is a sensitivity column.

| Convention | Primary | Sensitivity columns |
|---|---|---|
| Parallelism matching | One quantum machine against one 16-core classical machine | 1 lane vs 1 core |
| Classical confidence | Practice confidence intervals (Student-t over 16 RQMC scrambles; not a guaranteed 99%). This is the convention that departs from symmetry (q−) | Distribution-free 99%, symmetric with the quantum worst-case guarantee, measured (§4.3) |
| Logical layer time t | 100 ns, read as one reaction step (measure, decode, feed forward); Fowler's idealised limit (§4.4) | 10 ns, 1 µs, 10 µs |
| Magic-state supply | 10¹² T states per second, steady, 4 T per Toffoli | 10¹³ |
| Feedback charge *new* | **all**: a measurement-based correction delays dependent gates by one layer | off (corrections free; the v4 and lock rule) |
| Fan-out copies *new* | **multi**: one layer per multi-target CNOT round | free (copies merged), tree (CX doubling trees) |
| Window preparation *new* | historical rule, H = 597,280 layers | scalar window wait, H = 1,122,062 layers |
| Statistical split | e = 0.45ε | e = ε (zero bias) |

**Bias** (mod) [CAND] L63-73, [COMBO]. The clipped payoff differs from the contract by the clipped tail, the
lever envelope of the fixed-point arithmetic and the selector fold error:

| Term | Value | Source |
|---|---:|---|
| Lever envelope | 2.97704e-4 | `combo/bias_lock.json` |
| Selector fold | 9.518e-7 | `combo/bias_lock.json` |
| Cap tail, upper confidence bound | 5.208e-5 | `tail_cert/r1/tail_cert.json` (2²³ paths, Maurer-Pontil, δ = 1e-4) |
| **Total** | **3.507e-4** | below the target 0.55ε = 5.5e-4 |

The remaining 0.45ε = $0.00045 is statistical error. The tail bound assumes independent path draws and adequate
numerical accuracy at the barrier (assm). The indicator-disagreement part of the clipping argument still needs a
uniform payoff bound on the surviving side ([CAND] L66-67). The A2a certificate [A2A] was proved for the uncapped
payoff; its transfer to the capped payoff is a review item (§8).

**The classical time** (meas, CF) [C10], [OV6]. T_C = **8.886 s** (8.886479314695709 s in the code). It is the
1 October Stage C time (22.529 s) divided by two same-state speedups measured on 22 October: fast kernel over
Stage C 2.078 and float32 over fast 1.220, product 2.535. Multiplying the two ratios assumes they carry over to the
1 October machine state (assm). Absolute 22 October times are CF sensitivities only (v4 §2, machine-state caveat).

---

## 3. Cost model

For N controlled calls of iterate depth d layers, CCX Toffolis per call, window preparation H layers and layer
time t (seconds), the quantum wall time is

    T_Q = N max(d t, 4 CCX / R) + H t,        R = 10¹² T/s,

and M = 10 T_Q / T_C [CAND] L17, `release_check.projection`. The supply term amortises T production over each
call; peaks and buffering are open (§8).

Two differences from v4's inequality:
- **H is now in T_Q.** v4 counted Grover iterates only (q+). H adds 597,280 layers (historical rule) or 1,122,062
  layers (scalar window wait) [REACT] `window_feedback.json`.
- **d is a measured reaction depth.** v4 used a modelled floor D_eff. The build's d is read from the scheduler on
  the built gate list.

**Thresholds** (derived from the formula, R = 10¹²).
- **Parity (M ≤ 10)** at layer time t needs N d t + H t ≤ T_C and N · 4 CCX / R + H t ≤ T_C. At 1 µs that is
  d ≤ 99.9 (historical H) or 93.6 (scalar H), so at most **99 or 93 whole layers** [CAND] L45. The Toffoli condition
  allows up to about 2.5e7 Toffolis per call there; the build has 8.4e6.
- **Tenfold (M ≤ 1)** needs the same with T_C/10. At 100 ns: d ≤ 99.9 or 93.6 layers and at most about 2.5e6
  Toffolis per call (1.0e7 T). The build's 8,421,154 Toffolis alone give M ≥ 10 · N · 4 CCX / (R T_C) = **3.144** at
  any t. Tenfold therefore needs both a faster supply and a shorter reaction step: with unlimited supply, t ≤ 15.8 ns.

---

## 4. Results

### 4.1 The built oracle

**Construction** (meas) [LOCK], [COMBO]. The oracle starts from the v4 emitted circuit (commit 77d0b0e4) and adds:
- review fixes and five tail cuts (fold, barrier, topbit, merge, clip);
- the $27.31 payoff cap (c' = 300) with a light in-place selector;
- a **phase oracle**: one selector per Grover iterate instead of a compute and uncompute pair, plus a fuse;
- four depth cuts (the "combo" build):
  - **C3**, the correlation multiply keeps its partial-product rows and feeds them into the date's carry-save sum;
  - **S1**, a one-hot exponent shift replaces the barrel shifter;
  - **E3**, a linear second exponent table with a 28×13 multiply-add replaces the middle lookup;
  - **A1**, the average sum stays in carry-save form and goes to a fused selector that compares S + C with the
    shifted strike.

Leaf calls per forward or inverse pass fall from 6,721 to 6,305 [COMBO].

**Reaction charge** (meas) [REACT]. A Toffoli costs one layer because its output waits for one reaction. The
original scheduler applied a measured uncompute's fix-up in the same layer as its X measurement. The charged
scheduler makes the next X-type use of a corrected qubit wait one layer, and makes every table-undo CZ wait for the
measurements before it. On both builds the table-undo waits cost nothing; all of the extra depth comes from the
measured-uncompute fix-ups. The scheduler charges a fixed placement policy; cheaper exact propagation of the
corrections exists for some patterns and is not taken (q−) [REACT].

**Cost per controlled call** (meas, primary conventions):

| Part | Charged (all) | Uncharged (off) |
|---|---:|---:|
| Financial arithmetic | 606 | 371 |
| Selector | 33 | 18 |
| Fuse and phase | 2 | 2 |
| Reflection | 30 | 15 |
| **Layers per call** | **671** | **406** |
| Toffolis per call | 8,421,154 | 8,421,154 |
| Peak logical qubits (financial part) | 9,484,129 | 9,484,129 |

The peak excludes the estimator, the controls, the factories, buffering and routing ([CAND] L131-132).

**Checks** (meas) [COMBO].
- Leaf checks on every new leaf (cmulrows 609 cases per constant, the two new csum leaves 125 cases each, lookup2,
  madd, onehot, ohshift, avgrows): all pass.
- Graph check on 6 seeds: all 4,683 kept values equal the reference graph.
- E3 bounded exhaustively over all 8192 × 8192 table inputs: at most 985 units from the previous table.
- Fused selector: 641 cases at the production constants, 0 failures. Phase form: 2,632 basis cases, 0 failures;
  toy statevector maximum difference 8.3e-17.
- Serial replay on 8 seeds for both best schedules (wv4_s0, wtree_s0): 8 of 8 each; every bit is restored.
- Clean rebuild: see the placeholder in the Status section.

**What was not checked.** The phase oracle and the fused selector are checked on basis states and a toy
statevector, not by a full-iterate statevector run. Serial basis replay cannot establish phase coherence under
adaptive measurements or validate overlap ([CAND] L133-134).

**M of the build** (mod, from meas depths) [CAND]:

| Build, feedback, copies | d | M at 100 ns | M at 1 µs | Parity layer time |
|---|---:|---:|---:|---:|
| **Combo, all, multi, historical H (headline)** | **671** | **6.331** | **63.31** | **158.0 ns** |
| Combo, all, multi, scalar H | 671 | 6.390 | 63.90 | 156.5 ns |
| Combo, all, free | 573 | 5.416 | 54.16 | 184.6 ns |
| Combo, all, tree | 879 | 8.272 | 82.72 | 120.9 ns |
| Combo, off, multi (uncharged control) | 406 | 3.857 | 38.57 | 259.3 ns |
| Lock, all, multi (without the four cuts) | 873 | 8.216 | 82.16 | 121.7 ns |
| Lock, off, multi | 524 | 4.958 | 49.58 | 201.7 ns |

At 100 ns the headline build is reaction-bound: 671 layers against 336.85 supply layers per call.

### 4.2 The estimator constant and the call count

**Access model** (unchanged from v4) [EC] §1. Black-box state preparation A, controlled Q, Q⁻¹ or
direction-select, plus query-free operations. Guarantee |μ̂ − μ| ≤ e with probability ≥ 1 − δ for every payoff law
on [0, S]. Cost unit: one controlled Grover iterate. Estimator failure share δ = 0.003.

**Certified window constant** (mod) [P2]. The Kaiser window w_n = I0(β√(1−(n/N)²)) with half-weight end taps and
β = 3.87, certified for all N ≥ 800 with parts 1-4 explicit (concentration, finite readout, implementation precision):
c(0.003) = **4.179**, c(0.01) = 3.510. The derivation is in `docs/frontier_probe_20261021/P2_DERIVATION.md`. It has
had an AI R2 review only [REV].

**Call count** (mod) [CAP]. With the cap S = 8192/300, e = 0.45ε and the certified mean bound below:
**N = 82,950** calls (v4: 100,924 at S = 8192/211). In v4's k units, k = N/(σ/e) = 7.20 with the uncapped σ_q
(derived; v4 8.762).

**Mean bound U1** (mod; meas sample) [U1C]. With probability ≥ 1 − 1e-4, E[g] ≤ 3.28804, below the 3.32682 the
window rule assumes. Premises: iid generator draws and a 1e-9 float slack (assm).

**Call-count levers tested and closed** (mod) [CAP]: other caps, a layer-cake split, a geometric-average control
variate and importance sampling. None beats the cap at c' = 300 under the bias budget.

**Other estimator classes.** v4's certified-today (BHMT Theorem 12 with medians) and canonical explicit classes are
more than 20× costlier than the window class at the binding cell [KF], [EC]. They were not repriced on the build;
under them the build is further from parity (q−).

**Literature** (lit) [LIT2], unchanged from v4: none of the eight further primary sources checked gives a
worst-case coverage constant below the canonical one. The window certificate is this work's derivation.

### 4.3 The classical comparator and the measured classical factors

**The comparator (C10)** (meas) [C10], unchanged from v4. The Stage C preintegrated estimator integrates the first
canonical PCA direction analytically, with closed-form date roots, a compiled inverse normal (Wichura AS241) and
single-precision GEMM admitted by the ε/10 rule. Per-point agreement with the Stage C kernel is |Δ| ≤ 9.5e-13.
Control variates under RQMC, two-direction smoothing, rare-event importance sampling and barrier-surface isolation
were tested and gave no gain. GPU was not tested (no device; q−).

**Two measured classical factors** at the binding cell (meas) [OV6]. They are used only in the sensitivity
analysis of §5.2 and §5.3; the comparator above is unchanged in every headline number.
- **Symmetric confidence (C09).** The distribution-free 99% classical price (two-sided empirical-Bernstein bound,
  δ = 0.01, range 17.30 from the analytic bound on the preintegrated payoff) takes **17.35×** the practice time.
  It is the minimum over two timed methods (iid and replicated RQMC); the replicated-RQMC run met its bound with
  a 0.34% margin [C09]. A sharper distribution-free bound would lower this factor and raise M (q−).
- **One classical core (H16).** The 1-worker over 16-worker time ratio of the fast method is **9.62** [H16F].

### 4.4 Reaction time and hardware

A layer in this cost model is a reaction step: measurement, decoding and feed-forward [RT].

| Source | Reaction or loop time | Label |
|---|---|---|
| Fowler, arXiv:1210.4626 (2012) | 100 ns per non-Clifford layer, with instantaneous classical processing (the idealised limit) | lit |
| Litinski, arXiv:1808.02892, Quantum (2019) | 1 µs optimistic, 10 µs conservative | lit |
| McArdle, Dalzell, Kubica, Brandão, arXiv:2510.26078 (2025) | 1 µs (Table I) | lit |
| Gidney and Ekerå, Quantum 5, 433 (2021); Gidney, arXiv:2505.15917 (2025) | 10 µs | lit |
| Liu et al., arXiv:2603.16203 (2026) | 446 ns decode-feedback at d = 3, readout excluded; under 1 µs projected at d = 21 | lit |
| Yang et al., arXiv:2605.04892 (2026) | 550 ns closed loop at d = 3 | lit |
| Jin, Yelin, Gu, arXiv:2611.26447 (2026) | 6.5 µs ASIC decoder estimate at d = 19 | lit |
| Caune et al., arXiv:2410.05202 (2024) | 9.6 µs decoding response | lit |
| Google Quantum AI, arXiv:2408.13687 (2024) | 63 µs average decoder latency at d = 5 | lit |

Latency-hiding methods, speculative window decoding (Viszlai et al., arXiv:2412.05115) and conditional-correction
sinking (Cicero et al., arXiv:2611.36028), reduce feed-forward stalls by up to about 2× but do not bring a reaction
below one readout plus one decode (lit). The cost model already merges Cliffords freely, which is the ideal form of
the second method. The sources were read through a fetch tool that summarises pages [RT].

So 100 ns is defensible only as an idealised limit; about 1 µs is the shortest reaction time with published
support at a useful code distance [RT].

**Hardware failure share** (assm). The ledger reserves 0.0068 for all hardware failures across preparation, calls
and readout. Spread over the 82,950 × 33,684,616 = 2.79e12 T gates of one estimate, that is at most 2.4e-15 per T
gate, read the same way as v4 (window T not included; derived). No software certificate can discharge this share.

---

## 5. Decision tables

### 5.1 M across layer time and conventions

Binding cell, primary conventions except where a row says otherwise (mod) [CAND], [DEP5]:

| | 10 ns | 100 ns | 1 µs | 10 µs |
|---|---:|---:|---:|---:|
| Combo, all, multi, historical H | 3.151 | **6.331** | 63.31 | 633.1 |
| Combo, all, multi, scalar H | 3.157 | 6.390 | 63.90 | 639.0 |
| Combo, off, multi (uncharged control) | 3.151 | 3.857 | 38.57 | 385.7 |

Below about 50 ns the build is supply-bound and M approaches 3.144.

[FIGURE F1, to be generated from `candidate.json` and [DEP5]: M against layer time, 10 ns to 10 µs, log-log;
lines at M = 10 and M = 1; the 1-10 µs band shaded; marks at 100 ns (Fowler), 446 ns and 550 ns.]

### 5.2 Sensitivity: one favourable departure at a time

This section is a sensitivity analysis and is not part of the result. It changes one convention at a time to show
how far each moves M. The two classical-side rows change the comparator, which the headline keeps fixed; the
symmetric-confidence row also waits on review of its distribution-free certificate (§8). Each departure applied alone to the headline row (mod) [DEP5]. The script reproduces the no-departure row of
`candidate.json` to 1e-12 before applying any departure.

| Departure | What changes | 100 ns | 1 µs | 10 µs |
|---|---|---:|---:|---:|
| None (headline) | | 6.331 | 63.31 | 633.1 |
| Symmetric confidence (pending review) | T_C × 17.35 (C09, meas) | 0.365 | 3.650 | 36.50 |
| One lane vs one core | T_C × 9.62 (H16, meas) | 0.658 | 6.580 | 65.80 |
| Zero bias, e = ε | N 82,950 → 37,330 | 2.856 | 28.56 | 285.6 |
| Feedback off | d 671 → 406 | 3.857 | 38.57 | 385.7 |
| Estimator failure 0.01 | c 4.179 → 3.510, N → 69,671; total failure then exceeds 0.01 | 5.328 | 53.28 | 532.8 |
| Copies free | d 671 → 573 | 5.416 | 54.16 | 541.6 |
| Supply 10¹³ T/s | supply term ÷ 10 | 6.331 | 63.31 | 633.1 |

Layer time is the column. At 10 ns with no other departure M = 3.151 (supply-bound); with supply 10¹³ as well,
M = 0.633.

Under these changed conventions, either classical-side row alone would reach tenfold at 100 ns. At 1 µs, only the
symmetric reading would beat classical (3.65), and no single row would reach tenfold. None of these rows is a
claim of advantage. The departures compose measured classical factors with the
built depth; that the factors carry over between machine states and between departures is assumed (assm).

### 5.3 Sensitivity: stacked departures

Also a sensitivity analysis, not part of the result.

Smallest number of departures that reaches each bound, searched over all 128 subsets of the seven departures in §5.2
other than layer time (mod) [DEP5]:

| Layer time | Fewest departures to tenfold (M ≤ 1) | Fewest departures to parity (M ≤ 10) |
|---|---|---|
| 10 ns | 1: symmetric (0.182), one lane (0.327) or supply 10¹³ (0.633) | 0 |
| 100 ns | 1: symmetric (0.365) or one lane (0.658) | 0 |
| 1 µs | 2: symmetric + one lane (0.379) | 1: symmetric (3.65) or one lane (6.58) |
| 10 µs | 5: symmetric + one lane + zero bias + feedback off + copies free (0.783) | 2: symmetric + one lane (3.79) |

### 5.4 Sensitivities that move the classical time

- **Stage C classical time** (22.529 s, q+): M = 2.497 at 100 ns, 24.97 at 1 µs (derived).
- **Absolute 22 October times** (CF): faster than T_C above, so M rises (v4 §8).

---

## 6. Requirements

The build is 6.7× deeper than parity at 1 µs allows: 671 layers per call against at most 99 (historical H) or 93
(scalar H) (mod) [CAND]. The requirements, at the primary conventions:

| Target | Reaction layers per call | Toffolis per call | Reaction time |
|---|---:|---:|---|
| Parity at 1 µs | ≤ 99 (93) | ≤ about 2.5e7 | 1 µs |
| Parity with the build as it is | 671 | 8,421,154 | ≤ 158.0 ns (156.5 ns) |
| Tenfold at 100 ns | ≤ 99 (93) | ≤ about 2.5e6 | 100 ns |
| Tenfold with the build's depth | 671 | 8,421,154, with supply above 3.14e12 T/s | ≤ 15.8 ns |

Values in brackets use the scalar window charge. All derived from the formula in §3.

[FIGURE F2, to be generated: largest layers per call against layer time for parity and for tenfold, with the
build (671) and the uncharged control (406) marked.]

[FIGURE F3, to be generated from `react_combo.json`: per-call layers by part (financial, selector, fuse and phase,
reflection), off against all.]

**Future work.** A redesign that keeps fewer arithmetic stages per date is estimated, not built, at about 245
charged layers per call (M about 23.5 at 1 µs), still above parity at 1 µs (est; not built). [PLACEHOLDER: the
source is a channel record, not a repository file; add it or drop this sentence.]

---

## 7. Closed escapes

### 7.1 Closed for this task

- **Control-variate residual and preintegrated oracles (F20, F04)** (mod) [P1], unchanged from v4. The payoff jumps
  by $38.6 across the basket barrier, where every closed-form control is continuous; no route reaches a net factor
  of 4.
- **Bayesian or likelihood estimators (E25).** No worst-case coverage theorem in the sources checked [LIT2].
- **Call-count levers** (mod) [CAP]: a layer-cake split, a geometric-average control variate and importance
  sampling do not beat the cap.
- **Classical-side challengers (C10)** (meas): control variates under RQMC, two-direction smoothing, F06, F07
  (§4.3).
- **From v3 and v4:** log-domain QSP (E22, 0 of 3,106 predicates eligible); the latency lines H14, H04 and H07.
- [PLACEHOLDER: estimator-constant survey and magic-state supply survey. The channel notes record a 55-paper
  estimator survey with no constant below 4.179 and a magic-state supply lever of about 3%; neither has a
  repository file yet. Add the files or drop the bullet.]

### 7.2 Outside the claim

- **σ-normalised estimators.** Kothari and O'Donnell is σ-normalised and not explicit [LIT2].
- **Parked as a different task.** 25 register items (T6), unchanged from v3.

---

## 8. Limitations

- **No physical schedule.** The results are logical scheduling results. Concurrent wire use, decoder and parity
  latency, dirty-target CNOT gadgets, reset, and space for the estimator, controls, factories, buffering and
  routing are not modelled ([CAND] L129-133).
- **The 100 ns layer** is Fowler's idealised limit (§4.4). Every claim at 100 ns is conditional on it.
- **Hardware failure share.** 0.0068 is a premise (assm). The v4 share 0.0069 would bring the total to 0.0101.
- **Accuracy ledger** (union bound, conditional on the premises) [CAND] L50-56:

  | Failure event | Allocation | Status |
  |---|---:|---|
  | Estimator (implementation reserve 4e-6 inside) | 0.0030 | certified (P2; AI R2 review only) |
  | U1 mean bound | 0.0001 | certified at R1 (premises assm) |
  | Payoff-cap tail bound | 0.0001 | empirical bound on 2²³ fixed paths |
  | All hardware failures | 0.0068 | **assm** |
  | **Total** | **0.0100** | |

  The U1 and tail confidence events concern the construction of the bounds; reusing fixed samples does not give
  fresh independent trials for each shot [CAND] L58-60.
- **Needs human review** [LOCK], [COMBO]:
  1. P2_DERIVATION.md (the window constant);
  2. A2a for the capped payoff, and the cap-tail numerics (barrier rounding, seed provenance);
  3. the U1 premises;
  4. the phase oracle and fuse, and the fused selector;
  5. `research/oracle_cost/combo_run.py`, which patches pinned modules at run time;
  6. batch overlap in the pricing;
  7. the 100 ns layer and the 0.0068 premise.

  [PLACEHOLDER: name of the human reviewer and the date of review.]
- **Optimality.** The charged schedules reuse the uncharged batch choices; a scheduler that is aware of the
  reaction charge may save layers. No optimality is claimed ([CAND] L134).
- **Classical side.** The classical time composes two same-state speedups (assm). The symmetric factor is a
  minimum over two methods that met its bound by 0.34%. GPU is untested (q−).
- **Other cells.** Only the binding cell is rebuilt (§1).
- **Literature.** The reaction-time sources were read through a summarising fetch tool [RT]. The prior-art screen
  is selective, not exhaustive [L1].
- **Scope.** One contract, one construction family, one access model.

---

## 9. Related work

Following [L1] N1-N5:
- **Break-even argument.** Babbush et al., PRX Quantum 2, 010103 (2021); Hoefler, Häner and Troyer, CACM 66(5)
  (2023). This paper instantiates their argument for option pricing with measured inputs.
- **Pricing resource estimates.** Chakrabarti et al., Quantum 5, 463 (2021), hand-count an autocallable and a TARF
  at T-depth 5.4×10⁷; Stamatopoulos and Zeng, Quantum 8, 1322 (2024), reduce payoff encoding with QSP. Both assume
  the classical target. Their cost unit is T-depth, ours is reaction layers, so the oracle depths are comparable in
  kind but not directly (N3: no priority wording).
- **Pricing arithmetic.** Sharma and Lau, arXiv:2611.04431 (2026), keep compact path state across dates and clear
  carries by measurement in reverse order, reporting Toffoli count times peak qubits for an autocallable and a TARF
  but no depth. Our charge for measurement-based fix-ups prices the reaction cost of that kind of clearing.
  Cibrario et al., arXiv:2507.19039 (2025), load exponential amplitudes by integration for autocallables; this does
  not remove the price arithmetic of a 416-price arithmetic average. Kashif et al., arXiv:2509.09432 (IEEE QAI 2025),
  evaluate amplitude estimation for European multi-asset baskets in simulation, with no fault-tolerant numbers.
- **Clock-speed requirements.** McArdle et al., arXiv:2510.26078 (2025), work backward from workflow time to the
  required clock; Beverland et al., arXiv:2211.07629 (2022), find practical advantage needs superquadratic speedups
  and sub-µs operations; Dalzell et al., arXiv:2310.03011, survey the option-pricing case.
- **Measured-comparator templates (N5).** Campbell, Khurana and Montanaro, Quantum 3, 167 (2019); Brehm and
  Weggemans, Quantum 10, 1975 (2026); Incudini and Mazzola, arXiv:2607.22818 (2026).
- **Illustrative pricing crossover.** Laura et al., Information 17(9):908 (2026) (full text unread [L1]).
- **Calculators (N4).** Mejia et al., IEEE QCE 2025; Choi, Moses and Thompson, Proc. IEEE 2025.

---

## 10. Discrepancies with v4 (the v5 value is used)

1. **Oracle.** v4: modelled floor D_eff 2,296 layers and 229,603,168 T per iterate (W0). v5: built, 671 charged
   layers and 33,684,616 T per call (8,421,154 Toffolis at 4 T) [CAND]. The built oracle is below v4's floor, so
   v4's floor was not a lower bound for this construction family.
2. **Compiled iterate.** v4: compiling the floor "can only raise M" (C11: Toffoli depth 201,263, window M 2,290).
   v5: the built and charged oracle gives M 6.331 [CAND]. C11 stays in v4 as history.
3. **Headline M.** v4: window class 26.1 at 100 ns. v5: 6.331 (historical H) or 6.390 (scalar H) [CAND].
4. **Window overhead.** v4 counted Grover iterates only. v5 adds H [REACT].
5. **Payoff cap and call count.** v4: support 38.818, N 100,924. v5: cap 27.307, N 82,950 [CAP].
6. **Bias.** v4: 3.634e-4 (A2a, uncapped). v5: 3.507e-4 including the cap tail [CAND].
7. **Failure budget.** v4: 0.003 + 1e-4 + 0.0069. v5: 0.003 + 1e-4 + 1e-4 (cap tail) + 0.0068 [CAND].
8. **Departures (sensitivity only).** v4: two departures needed for tenfold (closest 0.075). v5: at 100 ns one suffices (symmetric
   0.365); at 1 µs two are needed (0.379) [DEP5].
9. **Tenfold threshold.** v4: 88 layers and 8.8e6 T per iterate at 100 ns. v5: 99.9 (93.6) layers and about 1.0e7 T
   per call, now including H (derived).
10. **Layer time.** v4: 100 ns primary without qualification. v5: 100 ns as Fowler's idealised limit, with 1 to
    10 µs as the published range [RT].
11. **Hardware per-T bound.** v4: ≤ 2.98e-16 per T at the floor. v5: ≤ 2.4e-15 per T on the build (derived).

---

## Appendix A. Historical floors

v4 §4.1 (the W0 and N1 floors, the P3 design table) and the C11 compile are kept in v4 and not repeated. They are
superseded as bounds by the build (§10 items 1-2).

## Appendix B. Reproduction

From the repository root on a checkout of the release candidate:

```
python3 -m unittest -v research.oracle_cost.test_release
python3 -m research.oracle_cost.release_check
bash results/oracle_cost/m_lock/rebuild/all.sh /path/to/new-scratch
python3 -m research.v5_departures.departures_build results/v5_departures/run001
python3 -m research.v5_departures.v5_check
```

The first three are the release gates [CAND] L110-114. The fourth writes [DEP5]. The last recomputes every derived
number in this draft from the source files and checks them against the values printed here.

Original package versions: numpy 2.5.3, scipy 1.18.1, numba 0.68.1, mpmath 1.4.1 [COMBO].
