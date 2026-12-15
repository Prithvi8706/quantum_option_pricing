# Spending the spare bias budget (7 Dec 2026, local branch error-budget off call-count c5224683)

Question (Prithvi): v4 uses only part of its 0.55 eps bias reserve. Spend the rest on (1) coarser loader, exp tables or
fewer bits, or (2) a larger sampling share, if v4's split allows it.

Answer: coarser tables buy nothing; a larger sampling share is a convention change that only helps if the classical
side is held back; the one in-convention way to spend the bias is a tighter payoff cap. Built and certified:
**cap $25.60 (c' = 320), N 79,944, M 5.420 free / 7.399 multi / 12.554 tree** (was 5.659 / 7.768 / 13.229 at $27.31),
total bias 5.117e-4 of 5.5e-4.

Labels: **meas** = measured by a script in this branch; **comp** = computed from repo inputs; **mem** = from earlier
notes, not re-derived here.

## 1. The split and the true spare

- e = 0.45 eps is a convention, not a lemma (comp, read from the repo). P2 (`docs/frontier_probe_20261021/P2_DERIVATION.md`)
  takes any e: N = ceil(c / Delta) with sqrt(m(S - m)) Delta + S Delta^2 / 4 + 2^-39 <= e. The 0.45 is fixed in
  `docs/r2_scope44/PREREGISTRATION.md` §5, the C05 allocation grid kept it (`research/independent_110_20261004/C05`),
  and the classical comparator uses the same share (`research/frontier_classical_20261001/fit.py` SHARE = 0.45, used
  by `c2_timing.t_c`). `headline_m_probe.py` already lists e = eps as a named departure (zero_bias_e_eq_eps).
- Used before this branch (meas): oracle 2.9015348537607025e-4 (`lever5_narrow_exp/d14_on_levers124/bias.json`,
  reproduced exactly by `auxiliary/bias_grid.py`) + $27.31 cap tail 5.2082e-5 (`results/call_count/tail_cert/r1`) =
  3.4224e-4. Spare 2.0776e-4.
- The "ln2 term 1.25857e-4" is not extra (read in the review text pasted on Dec 7). The review gives 1.25857e-4 as the
  corrected total of the old natural-log baseline (replacing 1.2581e-4) and says the base-2 lever stack already counts
  its constant errors. Our channel notes had recorded it as an add-on; that was a misreading.

## 2. Option B: coarser loader, exp tables, fewer bits (meas)

| Change | Bias (B8x52, cert) | Layers saved | Verdict |
|---|---:|---|---|
| Exp d = 15 (tables 13+12 or 12+13 bits) | 4.548e-4 (mem, dec7_levers) | 0: the two lookups run side by side and one stays 13 bits (29 multi / 45 tree either way, `lookup_depth.json`) | no gain |
| Loader h = 2^-13, alias q = 17 | 6.382e-4 | 1 to 2 in batch 1 (not built) | over budget |
| Coin bits 22 -> 18 | 2.9015e-4 (unchanged) | 0 (comparator depth equal for 17 to 24 bits) | free but useless |
| Coin bits 22 -> 16 | 3.125e-4 | about 2 per iterate (comparator 15 -> 13 in compute+uncompute form) | about 0.2% of M |
| Fraction bits 40 -> 36 / 32 (envelope term only, scaled) | 3.118e-4 / 6.575e-4 | 0 at 36 (adders stay 7 levels until words <= 64); 32 over budget | no gain |

Each iterate layer is about 0.12% of M, so even a free table cut moves M little. Bias spent this way buys far less
than the same bias spent on the cap.

## 3. Option A: give the spare to the sampling share (comp, $27.31 cap, depths of that build)

| Version | e / eps | N | M free | M multi | M tree |
|---|---:|---:|---:|---:|---:|
| v4 now | 0.45 | 82,950 | 5.659 | 7.768 | 13.229 |
| A1 one-sided: quantum e = eps - 3.4224e-4, classical T_C unchanged | 0.658 | 56,750 | 3.863 | 5.306 | 9.042 |
| A2 symmetric: classical also spends its own spare (e_C = 0.9 eps, T_C x (0.45/0.9)^(1/0.600)) | 0.658 | 56,750 | 12.264 | 16.845 | 28.707 |

A2 is modelled (pure power law at the fitted preint rate r = 0.600, `docs/c10_challengers_20261022/STATUS.md`; the
fixed part of T_C ignored, which favours quantum). Classical RQMC cost falls faster in e (power 1/0.6) than QAE's
(power 1), so a fair split moves M the wrong way. A1 is the shape of v4's existing "zero_bias_e_eq_eps" departure.
Mixing A1 with a tighter cap: best at the $27.31 cap (A1 alone), because a larger e beats clipping.

## 4. The cap (bias spent as clipping tail, e fixed at 0.45 eps)

Grid c' = 300 to 340 on an exploration sample (seed 20261207, 2^24; `budget.json`); EB bound predicted at n = 2^23.
Selector depth by constant (meas, `sel_scan.json`): popcount matters. 300, 308, 312: multi 27; 311: 30; 320: 22
(tree 23 vs 34); 321: 24.

Chosen c' = 320 (largest predicted fit with margin, and the shortest selector). Pre-registered in
`research/error_budget/PREREG_cap320.md` and committed before the draw.

| | $27.31 (c' 300) | **$25.60 (c' 320)** |
|---|---:|---:|
| N | 82,950 | **79,944** (-3.6%) |
| Iterate depth free / multi / tree | 597 / 825 / 1,410 | 595 / 815 / 1,388 |
| M copies free | 5.659 | **5.420** |
| M multi-target CNOT | 7.768 | **7.399** (-4.8%) |
| M CX tree | 13.229 | **12.554** |
| Tail bound (Maurer-Pontil Thm 4, delta 1e-4, n 2^23) | 5.208e-5 | **2.215e-4** (mean 1.614e-4, 1,701 clipped) |
| Total bias | 3.422e-4 | **5.117e-4** of 5.5e-4 (spare 3.8e-5) |

Selector checks for 320 (meas, `cap320_final.json`): c = 211 reproduces 77d0b0e4; static MBU proof, lane checks,
6 exhaustive small cases and 4,626 full-width cases (2,544 in the clip region): 0 failures.

## Tradeoffs

- The $25.60 cap leaves 3.8e-5 of bias. Any later cut that loosens arithmetic (the cuts task, the review fixes'
  re-certification) has almost no room. The $27.31 build keeps 2.08e-4.
- Overlap with the main chat's cuts task: "fold end constants into the selector" changes the selector constant, so
  the popcount-2 advantage of 320 (10 of the 12 multi layers saved) may not survive it. Wiring the cap needs the same
  files as before (u2_wrapper COEF, step6_assemble, copy pricing).
- Review items still open: A2a carries to a capped payoff only with a capped H_price argument; delta_T 1e-4 adds to
  the failure union; iid PRNG assumed. Tree M uses the copy model the review says undercounts.
- A1 would cut M multi to 5.31, but it changes the comparison convention and a referee would ask why the classical side
  keeps 0.45 eps when its own bias is under eps/10. The literature check found no paper giving the quantum side the
  larger share (`/mnt/project-files/error-budget-papers/LITERATURE_CHECK.md`). It is a framing decision, not a build.
- Option B levers need new loader or table certificates and hash-pinned files for almost no M.

## Files

`research/error_budget/`: budget.py, tail_cert_c.py, cap320_final.py, PREREG_cap320.md, auxiliary/ (bias_grid.py,
lookup_depth.py, lt_depth.py, sel_scan.py). `results/error_budget/`: budget.json, bias_grid.json, lookup_depth.json,
sel_scan.json, cap320_final.json, tail_cert/r1/. Nothing outside these folders was edited. Needs human review:
tail_cert_c.py (a copy of the reviewed-in-principle call_count script), the A2 modelling, and the cap's A2a bridge.
