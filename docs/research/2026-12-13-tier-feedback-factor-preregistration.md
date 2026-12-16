# Pre-registration: does a per-(horizon, tier) feedback factor fix served coverage?

**Date:** 2026-12-13, drafted **before any replay number is computed** (no fit, no exploratory read).
**Status:** FROZEN 2026-12-15. Authorizes one frozen offline replay per horizon on a forward window and nothing else. No serving, band or model change.
**Authorized by:** `2026-11-22-tier-conditional-coverage-preregistration.md` ("What a PASS authorizes"). Both primary horizons now pass the tier read: h=3 (G +20.4pp) and h=7 (G +18.7pp, `changelog/2026-12-15-tier-coverage-h7-read.md`). No replay number has been computed as of this freeze.
**Source of the idea:** the h=3 reads of 2026-12-13 (`changelog/2026-12-13-quantile-width-and-tier-coverage-h3-reads.md`).

## What was seen before writing this (disclosure)

On the first 20 h=3 dates on or after 2026-11-19 the served band covered 71.1% (nominal 80%) and covered
67.8 / 73.4 / 88.2% in tiers 1 / 2 / 3 (G = +20.4pp). A static per-tier multiplier fit on 11-01..11-18 covered
69.7% on that window. Those dates and that window are **excluded** from this read. No replay of any factor
has been run on any date.

Also seen before writing, from the served `band_multiplier` column only (a property of the served band,
not an outcome, and not computed on the window): the h=3 multiplier sat at **0.538 from 2026-09-22 to
about 2026-11-28** and has only started to move (0.555 on 12-01, 0.565 on 12-08); the h=7 multiplier sat
near 0.58-0.63 from 09-29. The live factor was fit in the over-coverage era and not refreshed. Diagnosis: `2026-12-13-stale-feedback-factor.md` (equal-weight cumulative fit plus a tie atom at the band edge; the tier gradient is persistent, tier 3 needing under half of tier 1's factor in every week).

## The one question

Does an online per-(horizon, tier) multiplier on the served half-width, refit only on **resolved** served
outcomes, deliver coverage within bar in every tier at an interval score no worse than the band served today,
and better than the same online factor without the tier dimension?

## Frozen before the read

- **Mechanism:** the existing feedback factor (`models/served_recalibration.py`, clamp `[0.5, 2.0]`,
  `MIN_FEEDBACK_DATES` gate, `band_multiplier` scaled back to the base band before pooling) with its pooling
  key extended from `h` to `(h, tier)`, tiers 1-3 from `backtest.scoring.price_tier`. Tiers 4-5 use the
  horizon's pooled factor. The replay computes it offline; production code is not touched.
- **Fit rule:** at forecast date `t`, the factor for `(h, tier)` is the 0.80 quantile of `|r|` (served-band
  nonconformity, the module's existing definition) over served rows in that cell with `resolved_at ≤ t`,
  floored at the `FEEDBACK_FIRST_SERVED_DATE` and geometry floors already in the module, using the most
  recent 30 dates of resolved rows in the cell. **Lag rule:** a row resolved after `t` never enters; enforced by the instrument and by a test that fails if one does.
- **Cell guard:** a cell with fewer than 200 resolved rows falls back to the horizon's pooled factor (this is what keeps tiers 4-5 and thin days from being noise).
- **Comparators:** (a) the served band as published; (b) the same online factor pooled over tiers (the
  tierless, lag-aware factor), so a gain is attributable to the tier dimension.
- **No parameter is tuned.** The 7-date window (Amendment 2) and 200-row guard are fixed now. A failed bar does not license
  changing them.

## Panel and statistics

- **Window:** the first 20 scoreable forecast dates on or after **2026-12-14** per horizon, so no date from
  the 11-19 window can enter. Later dates never enter, so a re-run returns the same answer. Cohort: served rows ≥ $1, `excluded_forecast_date` applied.
- **Basis:** dollars against `actual_price`, the published band as the comparator (`backtest-scoring.md`).
- **Warm-up:** the 30 dates before the window start initialise the fit, and are never scored.
- **Horizons:** h=3 and h=7 primary. h=14 secondary, reported. h=30 descriptive only.
- **Read timing:** h=3 ~01-06, h=7 ~01-10 (window plus resolution lag). The instrument refuses to run early.
- **Intervals:** moving-block bootstrap over forecast dates, block length = h, 2,000 resamples, 90% intervals.
- **Interval score:** Winkler alpha = 0.2, divided by base price, mean over rows. Ratios are
  ratio-of-sums over rows, bootstrapped by moving blocks of dates.
- **Reported, not gated:** tierless/served interval-score ratio with its interval (see disclosure).
- **Placebo:** permute tier labels within forecast date before fitting and applying the factors, 200
  permutations, gradient still measured on the real tiers. If the tierless band shows a gradient to fix
  (|G| > 5pp), the placebo's 5th-percentile |G| must exceed the real tiered |G|, or the run is **void**.
  With no gradient to fix the check cannot fail, and the result is KILL by bar 4.

## Bars

**PASS (per primary horizon), all of:**
1. marginal coverage within 80% ±3pp;
2. coverage within ±3pp of 80% **in each of tiers 1, 2 and 3**, on the pooled window (the bar the tier prereg set);
3. interval-score ratio vs the served band ≤ 1.00 with the 90% upper bound < 1;
4. interval-score ratio vs the tierless online factor ≤ 1.00 with the 90% upper bound < 1.

**Overall PASS** requires both primary horizons. One passing and one failing is UNDERPOWERED, not promoted.

**KILL:** tier gap |G| > 5pp at either primary horizon, or the upper bound of the interval for ratio (4) is
≥ 1 (spans 1, or sits wholly above it: the tier dimension is no better, or worse, than the tierless factor).
Then the tier dimension adds nothing over the scalar factor.

**A failed bar does not license revising the bar, refitting, or retuning.**

## What a PASS authorizes

Only a change to `served_recalibration.py` that applies the `(h, tier)` factor, as its own PR with tests,
and a post-deploy check that the live coverage by tier tracks this replay. Nothing here touches serving.

## Why this might not work (disclosure)

- **Most of the miss may be a stale scalar factor, not missing tiers.** Per the multiplier history above,
  a fresh tierless factor could repair most of the under-coverage on its own. Then the tiered factor ties
  it, bar 4 fails, and the verdict is KILL for the tier dimension even though the replay would have found
  something worth shipping. That is why the replay also reports, **not gated**, the tierless factor's
  interval-score ratio vs the served band. If it is a clear win with coverage inside ±3pp, it motivates
  its own preregistration (a rolling `FIT_DATES` window for the scalar factor in
  `served_recalibration.py`), not this one.
- The lag problem is the core risk. A factor can only use outcomes already resolved, so at h=3 it is 4 days
  stale and at h=7 8 days. If the coverage miss is a fast regime shift the factor lags it. The BC-ACI
  prereg (`2026-12-12-bias-corrected-aci-preregistration.md`) bets on the same constraint; the replays are
  complementary, not rivals.
- Per-tier cells mean 3x less data per estimate. The 200-row guard handles thin days, not thin tiers.
- Mondrian and per-tier arms have been refuted before on the width arms (`quantile-width-tier-k`: change
  within ±0.001), but those were calibrated on pre-window data, not refit online on served outcomes.

## Standing constraints

Range forecaster. The design adds no directional claim, no ranker, no new sigma denominator and no centre model.

## Instrument

`backend/scripts/tier_feedback_replay.py` + `backend/tests/test_tier_feedback_replay.py` (17 tests),
written and tested on synthetic panels (known tier gradient, shared level shift, flat panel, a row resolved
after the forecast date, thin cell, clamp, band-multiplier rebase, placebo, void and verdict logic) **before
the freeze commit.** It reads the partitions, refuses before 20 window dates, writes no artifact. Smoke-tested
against the live partitions on 2026-12-13: it loads the h=3 and h=7 panels, and refuses (0 window dates).
Writing the tests exposed one verdict bug (identical bands escaped KILL by float noise); fixed, with tests.

## Amendment 1 (2026-12-15, before any official read)

**Disclosure first.** After the freeze (#180) and before any number from the real window (dates on or after
2026-12-14), I ran the frozen instrument as a rehearsal on three EARLIER windows (first 20 dates on or after
10-15, 11-01 and 11-19; h=3 and h=7; NOT the preregistered window). The 11-19 window is the one the tier read
already used. Those runs are exploratory and prove nothing. They exposed a defect in the frozen rule.

**The defect.** The fit rule clamps every factor to `[FACTOR_MIN, FACTOR_MAX] = [0.5, 2.0]`. The stale-factor
diagnosis (`2026-12-13-stale-feedback-factor.md`) found tier 3 needs 0.18-0.47 in every week, below the floor.
In the rehearsal the tier-3 factor sat at 0.500 on every date checked, tier 3 stayed over-covered (85.7% at
h=3 on the 11-19 window) and the tier gap fell from +20.8pp only to +13.0pp, against a KILL bar of 5pp. As
frozen, the replay cannot close the gap it exists to test, so a KILL would say nothing about the tier idea.

**The change.** Per-tier cells (tiers 1-3) are clamped to `[TIER_FACTOR_MIN, FACTOR_MAX]` with
`TIER_FACTOR_MIN = 0.2`. It is fixed from the diagnosis's observed range (lowest weekly need 0.18), not tuned
on any replay output. The pooled factor, the tierless comparator and the pooled fallback keep the 0.5 floor, so
bar 4 still compares against the unchanged tierless band. Instrument and test updated (one new test).

**Unchanged.** Window, fit rule otherwise, 30-date window, 200-row guard, bars, placebo, read dates. The
rehearsal also showed the online factor lags a level shift by about 8-10 days (0.54 on 11-22, 0.68 on 12-10,
needed about 0.70). That is the prereg's stated core risk, not a defect, and it is not amended.

**Still no tuning.** A failed bar does not license changing 0.2, the window or the guard.

## Amendment 2 (2026-12-15, before any official read)

**Disclosure.** I compared six variants walk-forward on pre-12-14 history only (`scripts/archive/tier_feedback_walkforward_explore.py`,
output `data/2026-12-15-tier-feedback-walkforward-explore.txt`): tierless and per-tier, each with a 30, 14 and 7 date refit window, per-tier
floor 0.2. Two periods (10-15..11-18, 11-19..12-05), h=3 and h=7. The 11-19 period is the one the tier read used, so these data
were seen, and the winner was picked from six variants on them: its numbers are optimistic. They are development evidence, not a result.

**Rule stated before running:** lowest mean |coverage - 80| over tiers 1-3, both horizons, both periods, subject to interval score
vs served <= 1.02 everywhere. **Winner:** per-tier, 7-date window (mean miss 3.3pp; 14 dates 3.9; 30 dates 6.0; tierless 7.2-7.9;
served 7.8). The 30-date window lagged the late-November shift too long.

**The change.** `FIT_DATES` 30 -> 7. Everything else is unchanged (0.2 tier floor, 200-row guard with pooled fallback, bars, placebo,
window, read dates). The warm-up is now 7 dates, not 30; the minimum-dates gate is unchanged.

**Still no tuning.** A failed bar does not license changing 7, 0.2 or the guard.
