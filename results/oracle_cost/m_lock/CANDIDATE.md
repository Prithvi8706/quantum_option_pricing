# Capped basket oracle | merge candidate

**Hold for a clean end-to-end rebuild and review of the physical assumptions.**
The primary feedback model is `all`. The combo uses 671 logical layers per call on the
archived schedule. The 406-layer figure is the historical zero-wait control. These are
conditional scheduling results. No surface-code runtime has been measured.

## Comparison

Keep the arithmetic basket, 8 assets, 52 monitoring dates, strike 100, discrete
knock-out at basket ≥ 140, error $0.001 per $100 and the fixed 16-core comparator.
The code uses 8.886479314695709 seconds. The display value 8.886 is rounded.
The classical timing includes a transferred speedup and does not establish a hardware optimum.
The ledger uses 82,950 calls and charges 4 T per CCX at an assumed steady supply of
10¹² T/s. For layer duration t in seconds and overhead H in layers,

    M = 10 [82,950 max(d t, 4 CCX / 10¹²) + H t] / 8.886479314695709

Parity is M = 10. Tenfold speedup requires M ≤ 1. With the same historical window,
the charged combo has M = 6.330598 at 100 ns and 63.305982 at 1 µs. Using 8.886
literally gives 6.330940 and 63.309397. The sensitivities below use full precision.

| Schedule and feedback | d | Window H | M at 100 ns | M at 1 µs | Parity ns |
|---|---:|---:|---:|---:|---:|
| Combo multi, all, scalar window wait | 671 | 1,122,062 | 6.389652 | 63.896522 | 156.503 |
| Combo multi, all, historical window | 671 | 597,280 | 6.330598 | 63.305982 | 157.963 |
| Combo tree, all, scalar window wait | 879 | 1,122,062 | 8.331208 | 83.312085 | 120.031 |
| Lock multi, all, scalar window wait | 873 | 1,122,062 | 8.275202 | 82.752021 | 120.843 |
| Lock multi, all, historical window | 873 | 597,280 | 8.216148 | 82.161481 | 121.712 |
| Combo multi, off, historical control | 406 | 597,280 | 3.856981 | 38.569808 | 259.270 |
| Lock multi, off, historical control | 524 | 597,280 | 4.958441 | 49.584406 | 201.676 |

`candidate.json` records the two window policies for every feedback and copy model.
`react/react_*.json` retains the historical window for direct comparison. The
combo multi call adds 606 financial, 33 selector, 2 fuse and phase, and 30 reflection
layers. Its phase count is 8,422,678 − 1,526 + 2 = 8,421,154 CCX. The lock uses
10,344,030 − 813 + 2 = 10,343,219. These integers imply 336.84616 and 413.72876
supply layers at 100 ns. Supply is amortized. Peaks and buffering remain open.

`window_feedback.py` constructs the 18-bit, 40-bit-angle window at N = 82,950
and β = 3.87. The 10,504,010 rows include 524,918 MBUs. In the scalar level
model, charging one tick on all three MBU operands changes preparation from
524,782 to 1,049,564 layers. Other work stays 60,408 + 93 × 130 = 72,498.
This sensitivity does not model X/Z deferral, reset or extra semiclassical feedback.
At 1 µs the maximum integer depth for parity falls from 99 to 93 layers, assuming
sufficient supply. Neither policy establishes a hardware crossover.

## Accuracy and confidence

| Failure event | Allocation | Evidence or condition |
|---|---:|---|
| Estimator | 0.0030 | P2 includes 0.000004 for implementation inside this share |
| U1 mean bound | 0.0001 | U1 run001 |
| Payoff-cap tail bound | 0.0001 | Fixed 8,388,608-path empirical upper confidence bound |
| All hardware failures | 0.0068 | Required premise across preparation, calls and readout |
| Total | 0.0100 | Union bound, conditional on the premises |

The historical uncapped v4 allocation of 0.0069 for hardware would yield 0.0101
here. The new allocation alone cannot validate a hardware failure rate. The
confidence events for U1 and the tail concern construction of the bounds. Reusing
fixed samples does not generate fresh independent confidence trials for each shot.

For P ≥ 0, clipping to S = 8192/300 is 1-Lipschitz, so the existing absolute
payoff error bounds transfer to the clipped payoffs. On surviving paths P ≤ 40
before discounting. Bound the difference from the original contract by the
sum of the positive tail E[(P − S)⁺], the lever envelope and the selector fold
error. The indicator disagreement part still needs a uniform payoff bound on
the surviving side. The combo ledger charges 0.00029770362578143385 +
0.0000009518101498802521 + 0.00005208246679587651 = 0.0003507379027271906
in the recorded floating arithmetic, below 0.00055. The remaining 0.00045 is
statistical error. The tail assumes independent path draws and adequate numerical
accuracy at the barrier. Independent review of barrier rounding and seed provenance
is outstanding. The historical 2.130e-4 comparison is withdrawn pending its source.

### Selector accounting in the f300 comparison

The frozen f300 selector record and the rebuilt selector record differ.
With the flag initially zero, the first CX into it is a copy. With the flag
declared as an input to the reversible XOR selector, the same CX counts as
an ordinary CX. The first convention reproduces the archive. This observation
does not establish the original invocation. The production builder uses the
second convention. The archived gate array is unchanged.

The revised gate requires the complete historical record under the zero-flag
convention and the complete rebuilt record under the input-flag convention.
It checks both on the same reconstructed, hash-verified array. All six depths
must agree exactly. The log discloses the raw difference. The combo selector
and all other compared pricing fields still require direct equality. This
revision is a different reproducibility contract from the original gate.

### Relocated source and schedule records

The schedule contains a fingerprint of its source. Moving scratch changes
both library paths in the source and therefore the schedule fingerprint.
The revised verifier first checks the live library bindings and fingerprint.
It then reconstructs the historical library paths from the pinned pricing
record in memory and requires both reconstructed files to match their
archived SHA-256 digests. It reports the raw hashes separately. No schedule
operations, groups, resources, ordering or other data can be discarded.

## Evidence and release gates

From the repository root, use a full Git checkout, Linux with symlinks, Bash and
Python 3.12. The rebuild directory contains the dependency versions for this check.
The original authors used other versions, listed in [COMBO.md](combo/COMBO.md).
Run the first two commands for the fast checks. The third requires a **new**
scratch path with space for several copies of the financial graph and gate arrays.
The full pipeline can take hours.

```bash
python3 -m unittest -v research.oracle_cost.test_release
python3 -m research.oracle_cost.release_check
bash results/oracle_cost/m_lock/rebuild/all.sh /path/to/new-scratch
```

The historical manifest stays unchanged. The verifier checks 88 pins on disk
and reads the three superseded sources from Git at df7c6f2c. The separate candidate
manifest binds their replacements, the reaction code, launchers, inputs and prices.
The 31 R2 files are a separate byte-identity check. Three JSON files require CRLF
on checkout. The preregistration, manifest and seed remain unchanged.

- [ ] Require a successful `all.sh` log from an empty directory. It must regenerate
  both builds, all ten price_fixed schedules per build, both retained schedules,
  both bias totals, window, phase cases, and all four eight-seed serial replays.
  Require exact stored price rows for off, mbu and all. The toy statevector uses
  its existing absolute threshold of 1e-9 and reports both residuals.
- [ ] Review the 0.0068 hardware premise and tail numerics. Recheck P2, A2a and U1
  before making an unconditional accuracy statement.
- [ ] Before claiming a physical schedule, validate concurrent physical wire use,
  decoder and parity latency, dirty-target CNOT gadgets, reset, and space for
  estimator, controls, factories, buffering and routing. The combo multi financial
  peak of 9,484,129 excludes the joint layout. Serial basis replay cannot establish
  phase coherence under adaptive measurements or validate overlap.
- [ ] Revisit W0 and the v4 conclusion before reusing any historical bound.
  The charged schedules use the old batch choices. No optimality is implied.

See [feedback assumptions](react/REACT.md) for the precise deferral rule.

### Replay and bias evidence

The launcher checks each bias record and replay before starting the next calculation.
The final gate repeats these checks. Replay records must name the correct step and
unlookup directories. All eight integer seeds must appear in order with true JSON
booleans and the pinned per-seed forward, inverse and unlookup counts. Timing is
machine-dependent. The two schedules share their build's source and target.
The historical manifests cover five source/schedule pairs. The lock tree replay
has local consistency and replay checks but no archived schedule digest.

Each bias report must identify exactly the expected splice, fold, tail and lever
inputs. Their digests are recomputed. The verifier checks the archived splice and
lever bytes after restoring only their original provenance paths in memory.
The previous successful rebuild predates these stricter checks.
