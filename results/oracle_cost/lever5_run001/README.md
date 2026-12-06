# Lever 5: the remaining carry-over levers at step 7

Baseline (step 7, measured): iterate 24,306,766 Toffolis, Toffoli depth 940, D_eff 972.27 (supply binds), M 11.109.
M 10 needs D_eff <= 874.59, so both at most 21,864,847 Toffolis and depth at most 874. M 1 needs D_eff <= 82.13.

| Lever (carry-over rows) | Measured or derived fact | Effect on M |
|---|---|---|
| Select-swap / QROAM lookups (12, 61) | `lever5_census.json`: all three lookup leaves (alias q 18, exp_hi q 14, exp_mid q 13) are built at the split s that minimises forward Toffolis for their own table size and data width. Lookups are 38.4% of iterate Toffolis. | None at fixed table size (meas). |
| Carry runways, coset representation (56) | add/sub/lt leaves are 16.4% of iterate Toffolis (3,977,816). Even with every one replaced by a 71-Toffoli ripple adder (no depth limit), the iterate drops to 21,403,038 Toffolis, and M stops at 10.743 because the 940-layer depth then binds. Runways and ripple adders raise depth, which M 10 also needs cut. Coset representation is for modular arithmetic, which the oracle does not use. | Ceiling 10.743; M 10 is not reachable this way (meas census, derived ceiling). |
| Any Toffoli-only lever (ZX/TODD, factories, CCZ as 2 T) | Depth binds once Toffolis fall 3.32% (to 23.5M). | Floor 10.743 (derived from meas counts). |
| Window-state rotations (47, 64-66, 145) | Step 7 already cut the overhead; M with zero overhead is 11.042 (`step7_window.json`, M_no_overhead). | Ceiling 11.04 (meas). |
| Quantum multilevel Monte Carlo (34) | The contract is discretely monitored on its own 12 or 52 dates (v4 §2), so there is no time-discretisation error for levels to remove. | None (derived from the contract). |
| Power-law / early-fault-tolerant AE (4, 85-87) | Under one quantum lane M scales with N x D_eff; shorter circuits with more calls do not lower N x D_eff at fixed error. | None under v4's one-lane convention (derived). |
| Factories, cultivation, layout, decoders (2, 48-59, 72-73, 112-114, 144, 153) | v4 holds 1e12 T/s and 100 ns fixed as conventions. | Not an M lever under v4 (convention). |

Run: `python3 research/oracle_cost/lever5_census.py <s6_asm_dir> <s6_mbu_leaves_dir> results/oracle_cost/ledger_step7_run001/ledger_step7.json <out.json>`
