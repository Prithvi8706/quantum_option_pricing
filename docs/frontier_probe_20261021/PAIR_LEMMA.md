# Pair lemma: the optimal-window ceiling holds for QAE's ± eigenvector pair

This note answers one question about the P2 estimator (`P2_DERIVATION.md`). The optimal-window bound for phase
estimation (van Dam et al. 2007, and the Slepian concentration argument) is stated for a single eigenvector.
QAE's input A|0⟩ is an equal mix of the Grover iterate's two eigenvectors, with phases +φ and −φ, and the
estimate is folded because only sin²(φ/2) matters. Does the single-eigenvector ceiling still bind?

**Answer.** Yes, for the estimator class v4 uses: window estimators with randomised readout and the fold. The
worst case over a ∈ [0, 1] of the pair's failure equals the single-eigenvector failure exactly, and it is
reached at a = 0 and a = 1, where the two eigenphases coincide. So the window ceiling constant c(0.003) is the
same for amplitude estimation as for one eigenvector: 4.172985 at N 100,924 and 4.172981 at N 82,950. Nothing in
the estimator changes, so M is unchanged. For arbitrary measurements of the register the statement is false at
small N (section 5).

**Labels.**
- **proved**: the argument is written out here and was checked line by line.
- **verified**: computed by the scripts in `research/frontier_probe_20261021/pair_lemma/`, outputs in
  `results/frontier_probe_20261021/pair_lemma/`.
- **repo**: taken from this repository at oracle-cost 77d0b0e4.
- **from memory**: not checked in this work.

## 1. Setting

- Q has eigenvectors |ψ₊⟩, |ψ₋⟩ with eigenphases +φ and −φ, φ = 2θ ∈ [0, π], a = sin²(φ/2). (repo)
- A|0⟩ has weight exactly 1/2 on each eigenvector for every θ ∈ (0, π/2). (verified, `check_mixture_sim.py`,
  21 cases, |weight − 1/2| ≤ 2e-16)
- One call is one controlled Q or Q†. N calls give the exponents n = −N..N, so 2N+1 taps. (repo)
- The register state is |w⟩ = Σ w_n |n⟩. For a branch with phase u, the calls leave |w_u⟩ = Σ w_n e^{inu} |n⟩.
- **Readout.** A known random offset, then the inverse QFT. This readout is covariant: for a branch with phase u
  the estimate x has density F(u − x)/2π, where F(v) = |Σ w_n e^{inv}|². (repo, `P2_DERIVATION.md` §1 and §2)
  The discrete readout converges to this formula as the offset lattice grows. (verified,
  `check_lattice_readout.py`: error 5e-5 at K 16, 2e-5 at K 1024)
- **Fold.** φ̂ = arccos(cos x) ∈ [0, π] and â = sin²(φ̂/2). Success means |φ̂ − φ| ≤ Δ.
- **Single-eigenvector success** of window w: λ₀(w) = (1/2π)∫_{−Δ}^{Δ} F. The best window gives λ*, the top
  eigenvalue of the concentration matrix K_mn = sin((m−n)Δ)/(π(m−n)), attained by the DPSS. c(δ) is the c with
  1 − λ*(N, c/N) = δ. (elementary; `pairlib.lam_star` matches scipy's DPSS concentration ratio to 1e-15, verified)

## 2. Reduction to a mixed register state (proved)

Every operation that touches the system is a controlled power of Q, and ψ₊ and ψ₋ are eigenvectors of all of
them. So the joint state stays (1/√2) Σ_s e^{iα_s} |Ψ_{sφ}⟩ ⊗ |ψ_s⟩, where |Ψ_u⟩ is what the same circuit leaves
in the ancillas for a single eigenvector of phase u. Tracing out the system, with ⟨ψ₊|ψ₋⟩ = 0:

  ρ_φ = ½ ( |Ψ_φ⟩⟨Ψ_φ| + |Ψ_{−φ}⟩⟨Ψ_{−φ}| ).

For the window circuit, Ψ_u = w_u. This holds for any circuit in which the system is touched only by the
controlled calls, adaptive or not.

Check: `check_mixture_sim.py` simulates the circuit on the two-dimensional Grover plane and compares the reduced
register state with this mixture. The largest entry difference is 1.5e-16, for N = 3, 6, 10, θ from 1e-3 to
π/2 − 1e-3, and random complex taps. (verified)

## 3. The lemma (proved)

**Lemma.** Fix any register state w (complex taps allowed), any Δ ∈ (0, π/2), the covariant readout and the
fold. Let m(v) = (1/2π)∫_{v−Δ}^{v+Δ} F, and let o(v) be (1/2π) times the integral of F over
[v−Δ, v+Δ] ∩ [−Δ, Δ] (mod 2π). Then for every φ ∈ [0, π]:

  P_fail^pair(φ) = (1 − λ₀(w)) − ½ [ m(2φ) − o(2φ) + m(−2φ) − o(−2φ) ].            (1)

Consequences:

- (a) P_fail^pair(φ) ≤ 1 − λ₀(w) for every φ.
- (b) The maximum over φ ∈ [0, π] of P_fail^pair(φ) equals 1 − λ₀(w), attained at φ = 0 and φ = π
  (a = 0 and a = 1).
- (c) On any sub-range [φ₁, φ₂] ⊂ [Δ, π − Δ], the maximum of P_fail^pair is at least
  (1 − λ₀(w)) · (1 − Δ/(φ₂ − φ₁)).

So the minimum over w of the worst-case pair failure is 1 − λ*, the same as for one eigenvector, and the pair
ceiling constant equals the single-eigenvector one.

**Proof.**
1. Branch +: x = φ − v with v ~ F/2π. The fold puts φ̂ within Δ of φ iff x ∈ [φ−Δ, φ+Δ] ∪ [−φ−Δ, −φ+Δ]
   (mod 2π), that is iff v ∈ [−Δ, Δ] ∪ [2φ−Δ, 2φ+Δ]. Its probability is λ₀ + m(2φ) − o(2φ).
2. Branch −: x = −φ − v, so success iff v ∈ [−Δ, Δ] ∪ [−2φ−Δ, −2φ+Δ], with probability λ₀ + m(−2φ) − o(−2φ).
3. Average the two branches with weight 1/2 each (section 2). This gives (1).
4. (a): m(v) − o(v) is the mass of the part of [v−Δ, v+Δ] outside [−Δ, Δ], which is ≥ 0.
5. (b): at φ = 0 or π, 2φ ≡ 0, so the second window is the band itself, m − o = 0, and the failure is 1 − λ₀.
   With (a) this is the maximum. At these two points the pair is one eigenvector, since both eigenphases are
   equal.
6. (c): for φ ∈ [Δ, π−Δ], v = 2φ ∈ [2Δ, 2π−2Δ], so [v−Δ, v+Δ] does not meet the interior of the band and o = 0.
   Each point of F outside the band is counted in m(v) for a v-interval of length at most 2Δ, so ∫ m(v) dv over
   any v-range inside [2Δ, 2π−2Δ] is at most 2Δ(1 − λ₀). The same holds for m(−v). Averaging (1) over
   φ ∈ [φ₁, φ₂] (with dφ = dv/2) gives a mean gain of at most Δ(1 − λ₀)/(φ₂ − φ₁), and the maximum failure is at
   least the mean. ∎

(1) and (b) need neither real nor symmetric w. (b) and (c) use the fold as the post-processing.

**Direction-select.** van Dam et al. state the single-eigenvector bound for amplitudes that are polynomials of
degree ≤ N in e^{iφ}. With exponents −N..N, multiplying a branch's state by the global phase e^{iNφ} gives a
polynomial of degree ≤ 2N and changes no measurement statistics. So the 2N+1-tap ceiling is their theorem at
degree 2N, applied per branch. (proved, against the degree condition as stated in the fetched text)

## 4. Numerical check at the real sizes (verified)

`pair_worst_case.py` evaluates the folded pair failure exactly on a grid of φ, using an FFT of the antiderivative
of F evaluated at shifted grids, then solves for c by bisection (tolerance 1e-7 in c).

| N | c, one eigenvector (DPSS) | c, pair + fold (DPSS), from the worst case | worst φ | v4 Kaiser β 3.87 at c 4.179: single / pair worst-case failure |
|---:|---:|---:|---:|---:|
| 800 | 4.170396 | 4.170396 | 0 | 2.96409e-3 / 2.96409e-3 |
| 4,000 | 4.172484 | 4.172484 | 0 | 2.96933e-3 / 2.96933e-3 |
| 20,000 | 4.172902 | 4.172902 | 0 | 2.97038e-3 / 2.97038e-3 |
| 82,950 | 4.172981 | 4.172981 | 0 | 2.97058e-3 / 2.97058e-3 |
| 100,924 | 4.172985 | 4.172985 | 0 | 2.97059e-3 / 2.97059e-3 |

Outputs: `s2_small.json` (N 800, 4,000), `s2_large.json` (N 20,000, 82,950), `s2_n100924.json` (N 100,924).

- The two c columns agree to the bisection tolerance.
- The Kaiser failure at N 100,924, 2.97059e-3, matches the value in P2's own certificate run, so the v4
  certificate is valid for the pair. `P2_DERIVATION.md` §1 already says this in words; the lemma's (a) is the
  proof.
- **No new lever from the fold.** The pair is easier only near a = 0 and a = 1 (best-case failure about 1.79e-3
  against 3e-3, within about Δ of the ends) and, in the interior, by at most a relative Δ/(π − 2Δ), which is
  1.6e-5 at N 82,950. If the guarantee were only needed on an interior range, c would move by under 1e-5: the
  proven lower bound from (c) is 4.172972 at N 82,950 and 4.172978 at N 100,924.

## 5. Where it fails: arbitrary measurements (verified at small N, open at large N)

The lemma covers the covariant readout with the fold. A measurement of the register that is not covariant can use
the fact that φ lies in [0, π]. Revealing the branch sign for free shows the pair problem is never harder than one
eigenvector whose phase is known to lie in [0, π]. van Dam et al. cover the full circle (uniform prior, or worst
case over [0, 2π)); a known half circle is not covered.

Small-N results with the DPSS register state, failure target 0.003, worst case over a φ grid of step Δ/20 on
[0, π]. The optimal POVM is found with the Jezek-Rehacek-Fiurasek iteration; the lower bounds are certified by a
dual point shifted to exact feasibility (`bayes_bound.py`, `minimax_bracket.py`).

| N | one eigenvector, full circle | best measurement, pair: certified lower bound / achieved on grid | best measurement, sign known: same |
|---:|---:|---:|---:|
| 10 | 3.0e-3 | 0.94e-3 / 1.08e-3 | 0.83e-3 / 0.86e-3 |
| 20 | 3.0e-3 | 1.58e-3 / 1.77e-3 | not run (too slow) |

Outputs: `s4_minimax.json`, `s4_minimax_N10.log`, `s4_minimax_N20.log`. Bayes bounds with a sin² prior are looser:
failure ≥ 0.70e-3 at N 10 and ≥ 1.42e-3 at N 20 for the pair (`s3_bayes_N10_N20.log`).

- At small N the general version is false. The gain comes from knowing the half circle, not from the ± mixture:
  knowing the sign does at least as well.
- The gain shrinks with N. The best worst-case failure is about 1/3 of the single-eigenvector value at N 10 and
  about 0.55 of it at N 20. Two points do not fix the rate. If the shortfall falls like 1/N, c at N 82,950 could
  drop by about 1e-4; if like N^-0.6 (the two-point fit), by about 2e-3. Either way M would move by under 0.004.
  This is an extrapolation, not a bound.
- At N 82,950 the part of the failure that half-circle knowledge obviously reaches is the mass landing more than
  π/2 from the truth: 1.5e-5 of the 0.003 for DPSS and 2.9e-6 for Kaiser (`tail_profile.py`,
  `s5_tail_profile.json`). A non-covariant measurement could in principle do more than reassign that mass; no
  finite-N bound for this was found.
- The asymptotic literature (the π-corrected Heisenberg limit) says finite prior knowledge does not change the
  leading constant, but for an RMSE cost, not this one. (abstract verified, details from memory)
- Section 5 fixes w to the DPSS. Re-optimising w for a non-covariant measurement could lower the failure further at
  small N, which only strengthens "false at small N". Achieved values are on the φ grid only.

Practical reading: such a measurement would be a tailored POVM on a 2N+1 ≈ 2·10⁵ dimensional register, with no
known circuit and no certificate. It is not a lever for v4. It only limits how strongly a paper may word
"ceiling".

## 6. Suggested wording for Paper A or B

- State it as a lemma for the class v4 uses: "For any register state, with the randomised readout and the fold,
  the worst case over a ∈ [0, 1] of QAE's failure equals the single-eigenvector failure. Hence the optimal-window
  constant applies to amplitude estimation." The proof is section 3, about half a page.
- Pair it with the direction-select remark in section 3.
- Say "optimal among window estimators with covariant readout". Do not claim that no strategy whatsoever beats
  4.173: section 5 shows that is false at small N and unproven at large N.

## 7. Related work

| Paper | What it proves | Covers the pair? | Label |
|---|---|---|---|
| van Dam, D'Ariano, Ekert, Macchiavello, Mosca, "Optimal quantum circuits for general phase estimation", PRL 98, 090501 (2007), arXiv:quant-ph/0609160 | Any circuit with N uses of a phase gate, with ancillas, adaptivity and any POVM, is no better than phase estimation on an optimised register state, for costs depending only on the error, uniform prior on [0, 2π). A random shift makes the worst case equal the uniform-prior case. | No: one eigenvector, exponents 0..N. | verified (fetched) |
| Kristjuhan, Berry, "Quantum phase estimation with optimal confidence interval using three control qubits", arXiv:2601.16474 (2026) | The DPSS control state minimises the confidence half-width at a given failure, using a random phase shift. | No: single eigenstate. | verified (fetched) |
| Mande, de Wolf, "Tight bounds for quantum phase estimation and related problems", arXiv:2305.04908, Quantum (2026) | Θ((1/δ) log(1/ε)) queries for precision δ and failure ε. | No: asymptotic, no constant. | verified (fetched) |
| Wang, Zhang, "Quantum lower bounds by sample-to-query lifting", arXiv:2308.01794 | Ω̃(1/ε) queries for amplitude estimation. | No: success fixed at 2/3, no constant. | verified (fetched) |
| Lu, Lin, "Asymptotically optimal quantum amplitude estimation by generalized qubitization", arXiv:2306.16695 | Error standard deviation asymptotically ≥ about 1.28/L, attained. | No: standard-deviation cost. | verified (abstract) |
| Górecki, Demkowicz-Dobrzański, Wiseman, Berry, "π-corrected Heisenberg limit", PRL 124, 030501 (2020), arXiv:1907.05428 | Finite prior information does not change the leading constant of the precision bound. | Indirectly, for RMSE. | verified (abstract), details from memory |
| Demkowicz-Dobrzański, "Optimal phase estimation with arbitrary a priori knowledge", PRA 83, 061802(R) (2011) | Optimal strategies with partial prior knowledge. | No window cost or mirrored mixtures in the abstract. | verified (abstract) |
| Brassard, Høyer, Mosca, Tapp, "Quantum amplitude amplification and estimation" (2002), arXiv:quant-ph/0005055 | The ± eigenvector decomposition of A\|0⟩. | Setup only. | from memory; weights verified numerically |

No paper found extends the single-eigenvector ceiling to the ± pair or gives an amplitude-estimation bound with a
confidence-width cost and explicit constant.

**Citation note.** The text of van Dam et al. as fetched says uniform amplitudes are optimal for their window cost,
which is likely defined on the discrete QFT grid rather than our randomised-offset readout. The Slepian (DPSS)
optimum for the covariant readout is elementary (success is w†Kw with K the sinc concentration matrix) and should
be cited to the spectral-concentration literature or to Kristjuhan and Berry 2026, not to van Dam et al. alone.
The PDF itself was not read (download blocked); this rests on the fetched text.

## 8. Reproducing

From the repository root, with the packages in `requirements.txt`:

```
cd research/frontier_probe_20261021/pair_lemma
python check_mixture_sim.py out_s1.json
python check_lattice_readout.py
python pair_worst_case.py out_s2.json 800,4000
python pair_worst_case.py out_s2_large.json 20000,82950,100924
python bayes_bound.py out_s3.json 10,20
python minimax_bracket.py out_s4.json 10
python tail_profile.py out_s5.json
```

`pairlib.py` holds the shared helpers (taps, concentration matrix, fold success sets). The large-N runs and the
minimax at N 20 take tens of minutes; N 30 for the minimax and the sign-known case at N 20 were stopped as too slow.
