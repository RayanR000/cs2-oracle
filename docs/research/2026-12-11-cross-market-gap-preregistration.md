# Pre-registration: does the cross-market ask gap improve the served centre at h=7 and h=14?

**Date:** 2026-12-11, written and committed **before the coefficient is frozen and before any confirmatory number is computed.**
**Status:** PROPOSED. Authorizes one frozen fit and one read per horizon (h=7, h=14) and nothing else. No serving, band or model change.
**Context:** point accuracy has been closed on the model side (shrinkage, ranking, TFT, Chronos, event features all refuted). This tests a *new input*: asks on markets that do not vote in the base price. Supply collectors have run nightly since 2026-08-07 (`supply-YYYY-MM.parquet`, ~116 days, four markets).

## What was seen before writing this (disclosure)

All exploratory, on served rows ≥ $1 joined to `supply-*` on `(item_slug, forecast_date)`, forecast dates 2026-08-07 .. ~12-03:

- **Feature:** `gap = log(median min_ask over markets / base_price)`, demeaned across the day's items (so it carries no market-wide factor).
- **Rank IC** (per-date Spearman with `log(actual/base)`, all four markets, median): +0.28 / +0.28 / +0.25 / +0.21 at h = 3 / 7 / 14 / 30. Skinport alone: +0.09 / +0.06 / +0.05 / +0.03. The 2026-12-10 note that the gap "made MAE worse" used Skinport alone on ~23 dates.
- **Walk-forward** (three cuts at 45/60/75% of dates, beta fit on dates ≤ cut − h by OLS of `log(actual/served mid)` on gap, scored after the cut): the centre `mid · exp(beta·gap)` beat the served mid by 2.5-4.4% MAE at h=7 (beta 0.14-0.26), 1.4-2.7% at h=14 (beta 0.18-0.29), about 0 at h=30, mixed at h=3, in dollars and in relative error.
- **Circularity check:** the base price votes among aggregator sources that include Skinport, so I dropped Skinport from the feature. The signal persisted (h=7 -2.1..-3.7%, h=14 -1.4..-2.4%). The three markets kept (market.csgo, waxpeer, lis-skins) are not voters.
- Not run: any score on forecast dates ≥ 2026-12-04.

**Caveats carried into the design:** one regime (Aug-Dec), ~100 correlated dates; the served mid is the GBM centre at h=7 and h=14 (it beats last price there by 1-9%); h=3 and h=30 are excluded because the exploration showed nothing usable.

## The one question

Out of sample, does shifting the served centre by a frozen multiple of the cross-market gap lower the absolute error, with a paired comparison against the unshifted served mid?

## Frozen before the first read

Fixed by the freeze commit, which adds `backend/scripts/cross_market_gap_read.py --freeze` output (`config.json`) under `docs/research/artifacts/cross-market-gap-2026-12-11/`. Its SHA256 and the coefficients are recorded in that commit. Nothing below changes after it.

- **Feature:** `gap = log(median(min_ask of market_csgo, waxpeer, lis_skins) / base_price)`, minus the mean of that quantity over the day's items at the horizon. An item with no quote from any of the three keeps gap 0 (centre unshifted).
- **Centre:** `served predicted_price_mid · exp(beta_h · gap)`. Band untouched; this scores the centre only.
- **Coefficient:** `beta_h` = OLS through the origin of `log(actual / served mid)` on gap, fit once per horizon on forecast dates 2026-08-07 .. 2026-11-26 with `resolved_at` ≤ 2026-12-11, rows with a quote only.
- **Cohort:** `base_price` ≥ $1, `actual_price` > 0.
- **Window:** the **first 20 scoreable forecast dates on or after 2026-12-04** (all unresolved at freeze; the newest h=7 outcome is for forecast date 12-03). Later dates never enter. Expected reads: h=7 about 2026-12-30, h=14 about 2027-01-06. The instrument refuses to run earlier and a refusal does not use up the read.
- **Not compared:** the served centre can change during the window only by a reviewed code change; none is planned for h=7 or h=14.

## Statistics

- **Primary metric:** relative absolute error `|actual − centre| / base_price`, summed over rows; the statistic is the ratio shifted / served.
- **Interval:** moving-block bootstrap over forecast dates, block = 7 dates, 2,000 resamples, 90% interval.
- **Reported:** the dollar-error ratio, the number of the 20 dates on which the shifted centre wins, and the share of rows with a quote.
- **Placebo:** shuffle the gap across items within each forecast date, 200 permutations. The shuffled ratio must be ≥ 1 or the run is **void.**

## Bars (per horizon, independently)

**PASS**, all of:
1. relative-error ratio ≤ 0.985, with the 90% upper bound < 1;
2. dollar-error ratio < 1;
3. the shifted centre wins on at least 13 of 20 dates;
4. placebo ratio ≥ 1.

Otherwise FAIL (or VOID). A failed bar does not license revising the bar, refitting or choosing a different feature on this window. h=7 and h=14 are decided separately.

## What a PASS authorizes

Only a second preregistration: an offline replay of the shift as the served centre on a fresh window, then a reviewed promotion PR. Nothing here touches serving. If both fail, the supply gap is recorded as refuted and not retried.

## Standing constraints

This is a range forecaster; the claim is about centre accuracy, not direction. The shift is a feature-conditioned recentring of the interval, not a directional call.

## Instrument

`backend/scripts/cross_market_gap_read.py` (+ `tests/test_cross_market_gap_read.py`: recovered slope, one-time freeze, no window rows in the fit, refusal on a short window, a real signal passes, no signal fails, every bar). `--read` loads only the frozen file and writes nothing.


## Amendment 2026-12-21 (disclosed): voting changed mid-window

The stale-source guard (`docs/changelog/2026-12-21-stale-source-guard.md`) changes the served mid and the scored actuals from its first nightly run after merge (the switch date). The gap feature itself comes from the supply files and is unchanged. The read proceeds as frozen, but it must report the switch date and give the ratio separately for window dates resolved before and after it. A PASS that holds only on one side is INCONCLUSIVE. Chosen by the user on 2026-12-21 over holding the guard until 01-16.
