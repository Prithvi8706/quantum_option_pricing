# Pre-registration: certify the $25.60 cap (c' = 320), Dec 7 2026

Written and committed before any draw of the certification sample.

- Choice: c' = 320, S' = 8192/320 = $25.60. Picked on the exploration sample (payoff_sample.py, seed 20261207,
  2^24 paths; `results/error_budget/budget.json`): predicted EB bound 2.258e-4, and its selector is shorter than
  c' = 300's (popcount 2; multi 22 vs 27 layers, tree 23 vs 34; `results/error_budget/sel_scan.json`).
- Certificate: `research/error_budget/tail_cert_c.py`, n = 2^23, seed [2026120732, 8, 52] (unused before),
  delta_T = 1e-4, one-sided Maurer-Pontil Thm 4, range 40 e^{-rT} - S'. No pilot, no stopping rule.
- Pass rule: oracle bias 2.9015348537607025e-4 + UCB <= 5.5e-4, i.e. UCB <= 2.5984651462392975e-4.
- If it fails: report the failure as found. No rerun with another seed, no other c' certified on this sample.
- Not counted: an "ln2 term" of 1.25857e-4. The outside review of 77d0b0e4 gives 1.25857e-4 as the corrected
  total for the old natural-log baseline (it replaces 1.2581e-4) and says the base-2 lever stack already counts its
  constant errors, so it does not add to 2.9015e-4.
