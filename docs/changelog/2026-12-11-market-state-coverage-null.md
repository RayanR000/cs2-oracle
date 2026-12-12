# Market-level state does not predict the served band's date-level coverage

**Date:** 2026-12-11
**Script:** `backend/scripts/archive/market_state_coverage.py` (read-only)
**Status:** exploratory, **not preregistered**, capped at an hour. Forecast dates **2026-08-20..2026-11-18
only**, before the 11-19 quantile-width window opens; no confirmatory outcome was read. No serving change.

## Question

Date-level coverage of the served band persists (lag-1 autocorrelation 0.62-0.81,
`plans/2026-12-09-quantile-width-handoff.md`), and the frozen width arms use only item-level inputs
(`h, logb, tier, hw, bm, wedge, t_az, t_miss`). Does a market-level state variable predict the date's
coverage miss, beyond an autoregressive baseline? The handoff already records 3- and 7-day market
realised volatility as an exploratory null; this tries the ones not listed there.

## Method

- **Target:** per forecast date and horizon, the share of >= $1 rows whose actual price is inside the
  published `[low, high]` (dollar basis). 74 / 76 / 77 dates at h = 3 / 7 / 14; mean coverage
  0.835 / 0.847 / 0.839 against the 0.80 target.
- **Covariates (all from information on or before the forecast date, so no lag is needed):** `breadth3`
  and `breadth7` (share of items with |return| beyond 5% / 10%), `disp7` (cross-sectional MAD of the
  7-observation return), `mkt7` / `absmkt7` (median return, signed and absolute), `supply_gap` (median
  |log(median 4-market ask / price)|). Daily price = median across the seven spot sources.
- **Scoring:** leave-block-out CV (blocks of 10 dates, an h-date embargo each side), SSE gain of
  baseline + one covariate over the baseline, with the baseline an OLS on mean coverage over the last
  five resolved dates (the AR baseline), then over a constant mean.

## Result

The AR baseline's block-CV R2 is **-0.32 / -1.00 / -6.82**, worse than a constant. SSE gain from adding
a covariate (negative = worse):

| covariate | h=3 vs AR / const | h=7 vs AR / const | h=14 vs AR / const |
|---|---|---|---|
| breadth3 | +2.8 / -0.5% | -12.5 / -16.3% | -6.5 / -19.6% |
| breadth7 | +7.8 / +3.5% | +50.3 / +29.0% | -23.1 / -170.9% |
| disp7 | -28.8 / -8.8% | -32.1 / -16.5% | -15.3 / -57.1% |
| absmkt7 | -0.3 / +1.4% | -3.6 / -0.6% | -31.8 / -0.2% |
| supply_gap | +10.7 / +9.6% | -52.3 / -80.0% | +81.6 / -81.2% |

(`mkt7` is identical to `absmkt7` in effect.)

## Verdict

`refuted`. No covariate beats the constant at all three horizons; each loses badly somewhere, and the
best cells (breadth7 at h=7, supply_gap at h=3) improve 4-5 of 7 blocks and flip sign at the next horizon.

**Disclosure:** the pre-run rule was "beat the AR baseline at two or more horizons", under which
breadth7 (h=3, h=7) and supply_gap (h=3, h=14) would technically qualify. The AR baseline then proved to
be worse than a constant, so gains over it mean nothing, and I judged against the constant instead. That
is a post-hoc change of yardstick. It is also 18 tests on 65-70 dates with only ~20-30 effectively
independent, so a couple of positive cells are expected by chance.

## Action

Log the null; no preregistration, no change to the width arms. Per-item inputs (the cross-market gap
centre) remain the only measured lead.
