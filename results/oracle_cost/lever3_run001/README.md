# Lever 3: ZX full_reduce and TODD on the step 7 leaves

Baseline (step 7, measured): iterate 24,306,766 Toffolis, Toffoli depth 940, M 11.109.

Each leaf's CCX gates are written as 4-T temporary ANDs; the measured uncomputes (zero T) are dropped and CNOTs that reach no later AND control are stripped, so any T saving found here would be an upper bound.

| Pass | Coverage (call-weighted share of iterate Toffolis) | T removed |
|---|---|---|
| PyZX full_reduce, whole leaf or 100/200-AND windows | 65.9% (7,998,160 of 12,137,568 forward ANDs; 22 of 23 Toffoli leaves) | 0 |
| TODD (pyzx phase_block_optimize), 8-AND windows | add b8580498 and select 0a6de0d2, 10 windows each (80 ANDs) | 0 (320 to 320 T on each) |

Not covered: most of the three lookup leaves (alias d96fbbe3 29.9%, exp_hi 163f472d 5.7%: only 6 sampled windows each; exp_mid 72bfa3e7 2.9%: none). Their full runs timed out (124) and the W=50 run of 72bfa3e7 failed. TODD timed out at 900 s on ede8eeed, b78dffdb, 751ac346 and d96fbbe3, and was stopped on b46f1d7c. All failures are listed in `lever3_summary.json`.

Effect on M: none measured. Even a full T cut would stop at M 10.743, because the 940-layer depth binds once Toffolis fall 3.32%.

Rerun check: leaf 10f6d76a (positive) gives 284 to 284 T again. Its gate and qubit counts differ from the first row because that row predates the fresh-AND handling now in `zx_leaf.py`; the T count does not.

Run (from `research/oracle_cost/lever3_zx/`, needs pyzx and the step 6 library):
- `python3 zx_leaf.py <s6_mbu_leaves_dir> <key> <zx|todd|both>`
- `python3 zx_window.py <s6_mbu_leaves_dir> <key> <W> <zx|todd> [max_windows]`
- `python3 zx_account.py <s6_asm_dir>/source.json <s6_mbu_leaves_dir> <results.jsonl>...`
