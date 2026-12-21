# ACI per-tier replay on resolved forecasts — preregistration (written 2026-12-20, BEFORE computing)

Question: would an Adaptive-Conformal-Inference correction per (horizon, price tier), applied on top of the
served interval, bring tier coverage nearer 80% than the served 7-date-window factor?

Data: `forecast_outcomes` 2026-09..12 on origin/main (17a406d), `current_price >= 1`, `in_interval` resolved.
Tiers by `current_price`: T1 [1,5) T2 [5,20) T3 [20,100) T4 [100,inf).
Score: s = |actual - mid| / ((high - low)/2). Served covers iff s <= ~1 (use stored `in_interval` for served).
Replay, per (h, tier), over forecast dates d in the eval window, strictly causal (only outcomes with
target_date < d are known):
  - ACI: alpha_t starts 0.2, updated once per date from the latest resolved batch:
    alpha += gamma*(0.2 - err), gamma = 0.05, err = 1 - batch coverage of the ADJUSTED interval.
    Multiplier m_d = empirical (1-alpha_t) quantile of s over the last 7 resolved dates' scores (floored at 0.25).
    Adjusted covers iff s <= m_d. Interval half-width scales by m_d.
  - Control: same but alpha fixed at 0.2 (windowed conformal, no ACI).
Eval window: forecast dates 2026-11-20 .. last resolved; h in {3, 7}. Warm-up: dates before 11-20 from 09-15.
Metrics: per-tier coverage; mean |coverage - 80| across tiers (primary); median multiplier (width cost).
PASS (arm worth a forward prereg): ACI mean |gap| lower than served by >= 3pp AND lower than control,
AND median multiplier <= 1.5 in every tier. Otherwise NOT PASS. One run, no retuning (gamma, window fixed).
Caveats declared up front: dates are serially correlated, ~4 weeks, one regime; a PASS is not a ship decision.
