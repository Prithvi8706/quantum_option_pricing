"""The payoff cap of the oracle's final comparison (branch oracle-cost, Dec 7): selector constant c.

The selector flips the flag when uniform < c * Y on B = 53 bits (step5_selector.build_csa_selector).
Since c * Y never
wraps (the register is wide enough), every Y with c * Y >= 2^53 reads as the clip value, so the
circuit estimates
E[min(Y$, S)] / S with span S = 8192 / c dollars. A larger c is a lower cap: fewer QAE calls N, more
clipping bias.

  c = 211  span $38.82, v4 (U2 wrapper's constant; N 100,924)
  c = 300  span $27.31, the committed cap (N 82,950; clipping bias certified at 5.208e-5,
           results/call_count/tail_cert/r1 on branch call-count)
  c = 320  span $25.60, the option (N 79,944; bias 5.1166e-4 total, 3.8e-5 headroom; error-budget
  branch)

Every production build reads SELECTOR_COEF from here. The U2 cross-check in step5_selector.main
keeps the U2
wrapper's own constant, since it compares two circuits for the same c.
For an option build set ORACLE_COST_SELECTOR_COEF (an integer) in the environment; every result file
that
builds a selector records the constant it used, so a build cannot silently mix two caps.
"""

import os

from research.claim_debts_20261022.c11.u2_wrapper import C as U2_COEF

DEFAULT_COEF = 300
SELECTOR_COEF = int(os.environ.get("ORACLE_COST_SELECTOR_COEF", DEFAULT_COEF))
assert SELECTOR_COEF >= 1
SPAN_DOLLARS = 8192 / SELECTOR_COEF


def describe():
    return dict(selector_coef=SELECTOR_COEF, span_dollars=SPAN_DOLLARS, u2_coef=U2_COEF)
