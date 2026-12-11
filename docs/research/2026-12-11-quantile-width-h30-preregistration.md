# Pre-registration: does a learned band width beat the served band at h=30?

**Date:** 2026-12-11, written and committed **before the model is frozen and before any confirmatory number is computed.**
**Status:** PROPOSED. Authorizes one frozen fit and one read at h=30 and nothing else. No serving, band or model change.
**Context:** `2026-12-09-quantile-width-preregistration.md` covers h=3/7/14 only; h=30 had no matured calibration rows then. h=30 is the horizon with the worst calibration: served coverage 94-97% every week since September against an 80% target.

## What was seen before writing this (disclosure)

All of it exploratory, none of it confirmatory, all on forecast dates ≤ 2026-11-10 (the newest h=30 forecasts with a resolved outcome; 11-11 onward is unseen):

- **The pooled served-coverage factor lags a regime shift.** Forecasts dated 09-06..10-01 need a half-width scale of about 0.80 for 80% coverage; forecasts from 10-01 on need about 0.55. The factor served at h=30 is 0.64-0.77 and is fit on matured rows, so it lags by ~31 days. A replay of the live estimator (pooled, last-21-day and last-10-day windows) on forecast dates 10-15..11-10 gives interval score 3.71 / 3.72 / 3.72 and coverage 91%: windowing the labels does not help. A hindsight constant of 0.5 scores 3.16 (-15%) but is fit on the answer.
- **The centre flips sign by regime** (the model beats last price on September forecasts, last price beats it on all 41 dates since 10-01), so this read is about width only. The centre is last price.
- **Learned width at h=30, same harness as h=3/7/14** (walk-forward on the 2016-2025 Steam archive, fit ≤2022, calibrate 2023H1, test 2023-08..2025-12): LightGBM / per-tier multiplier interval score 0.692 [0.660, 0.720], CNN / multiplier 0.658; coverage 89-92% for every arm. On the live era (fit to early September, calibrate 10-01..10-14, test 10-15..~11-08, 12k rows): LightGBM/multiplier 0.933, CNN 0.957, an MLP was worse than LightGBM (1.09). So the gain on the live band is probably single digits, not 30%.
- Not run: any h=30 window metric, any score on forecast dates ≥ 2026-11-11.

## The one question

Out of sample, does a frozen quantile-GBM width correction (centre = last price) deliver ~80% coverage at a lower interval score than **both** (a) the served band and (b) a per-tier multiplier fit on the same pre-window rows?

(b) is the honest simple baseline: it makes the same level correction the model's scale `k` makes.

## Frozen before the read

Fixed by the freeze commit, which adds `backend/scripts/quantile_width_h30.py --freeze` output (`q10.txt`, `q90.txt`, `config.json`) under `docs/research/artifacts/quantile-width-h30-2026-12-11/`. The hash is recorded in that commit. Nothing below changes after it.

- **Cohort and basis:** served rows ≥ $1, `excluded_forecast_date` applied. Every band is scored in dollars against `actual_price`; the served comparator is the published band (`predicted_price_low/high`). Same panel, target, features, model, hyperparameters and seed as the h=3/7/14 LightGBM arm (`quantile_width_read.py`, unchanged).
- **Fit rows:** forecast dates 2026-08-20 (climatology band era) .. 2026-10-10, `resolved_at` ≤ 2026-11-11. About 33k rows. A single-horizon model: the `h` feature is constant.
- **Calibration rows:** forecast dates 2026-10-11 .. 2026-11-10, `resolved_at` ≤ 2026-12-11. About 25k rows. The scale `k` is the 0.80 quantile of `|z − mid| / half` on them. The per-tier multiplier (tiers 1-3) is the 0.80 quantile of `|z|` per tier on the same rows; tiers 4-5 use the pooled value.
- **Regime exposure, stated up front:** the fit rows are mostly the high-volatility regime, the calibration rows mostly the calmer one. `k` and the multiplier are therefore level-calibrated to the calmer regime. If the window returns to the higher regime, both under-cover and the coverage bar can fail. That is a real property of an ex-ante band at a 30-day horizon, not something to patch after the read.
- **Window:** the **first 20 scoreable forecast dates on or after 2026-11-11**. Later dates never enter, so a re-run returns the same answer. Expected read about 2026-12-31 (the 20th date's label resolves 30 days after 11-30). The instrument refuses to run earlier and a refusal does not use up the read.

## Statistics

- **Interval score:** Winkler α=0.2, divided by base price, mean over rows (as in the parent prereg).
- **Intervals:** moving-block bootstrap over forecast dates, **block = 7 dates** (not h=30, which would leave one block and a zero-width interval), 2,000 resamples, 90% interval. 20 dates with 30-day labels overlap about 4x, so there are roughly one or two independent windows; the intervals are crude and the bars below demand more than a point win for that reason.
- **Reported:** marginal coverage for model, served and multiplier; per-tier model coverage (tiers 1-3); gap G = cov(tier 3) − cov(tier 1); interval-score ratios model/served and model/multiplier; mean relative width; the number of the 20 dates on which the model's score beats the served band's.
- **Placebo:** shuffle the model's per-row z-offsets within forecast date, 200 permutations. The shuffled band must lose to the multiplier or the run is **void**.

## Bars

**PASS**, all of:
1. marginal model coverage within **±5pp** of 0.80 (wider than the ±3pp used at h ≤ 14 because the effective sample is about one 30-day window);
2. interval-score ratio vs served ≤ 0.95 with the 90% upper bound < 1;
3. interval-score ratio vs the multiplier ≤ 0.98 with the 90% upper bound < 1;
4. |G| ≤ 5pp;
5. the model beats the served band on at least 15 of the 20 dates.

**KILL (either):** coverage outside ±5pp, or the ratio vs the multiplier has its 90% interval spanning 1.

Otherwise UNDERPOWERED, reported, not promoted. A failed bar does not license revising the bar, refitting, retuning or a second arm on this window. No PyTorch arm: on the live-era exploratory split the MLP lost to LightGBM at h=30, and one arm keeps the read clean.

## What a PASS authorizes

Only a second preregistration for an offline replay of the frozen model as the served h=30 width on a fresh window. Nothing here touches serving. If the read fails, the served-coverage factor and the unresolved h=30 centre stay as they are.

## Standing constraints

A range forecaster: no directional claim, no centre model. `AGENTS.md` retires sigma-shaped width scales; this model multiplies the already-served climatology half-width and does not define one.

## Instrument

`backend/scripts/quantile_width_h30.py` (+ `tests/test_quantile_width_h30.py`, synthetic panels: hidden tilt, calibrated null, refusal, verdict logic) reuses `quantile_width_read.py` without modifying it, so the pending h=3/7/14 reads are untouched. `--read` loads only the frozen artifact and writes nothing.
