# Regime-scaled tier band replay — preregistration (2026-12-20, written BEFORE computing)

Follows the NOT-PASS ACI replay (2026-12-20-aci-tier-replay-preregistration.md). Same data/score/tiers/causality.
Arm R (one parameter set, fixed now): multiplier m_d = m_ctrl_d * (v_d / vbar_d)^0.5, clipped to [0.6, 1.6], where
  m_ctrl_d = 0.8-quantile of tier scores over last 7 resolved dates (as the control before),
  v_d      = cross-sectional median over items of |ln(p_d / p_{d-3})| using `current_price` on forecast dates (known at d),
  vbar_d   = mean of v over the previous 28 forecast dates.
Eval: forecast dates 2026-10-01 .. last resolved, h in {3,7}, warm-up from 09-15. Tiers T1..T4 as before.
Metrics: mean |tier coverage - 80| (primary), plus per-date-block bootstrap (block=7 dates, 2000 draws, seed 1) of
  paired difference gap(control) - gap(R).
PASS: R beats control AND served on mean|gap| at BOTH horizons, paired 90% interval excludes 0, median multiplier <= 1.5.
Else NOT PASS. Single run; no retuning. Declared: ~11 weeks, one regime, bootstrap overstates independence.
