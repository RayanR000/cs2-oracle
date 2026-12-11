# Pre-registration: does the served GBM centre beat last price at h=14, on unseen dates?

**Date:** 2026-12-09, written and committed **before any confirmatory number is computed.**
**Status:** PROPOSED. Authorizes one read and nothing else. No serving, band or model change.
**Instrument:** `backend/scripts/gbm_centre_h14_read.py` (8 synthetic tests; refuses on 2026-12-09
with 0 window dates).

## Why this question

The GBM centre lost to a random walk at every horizon in August
(`2026-08-25-gbm-retirement-decision.md`; optimal shrinkage 0, CI reaching 0.10 at h=14). The
maturity gate re-read on the full partition panel (98 forecast dates to 2026-11-18,
`changelog/2026-11-22-parity-and-sync-deleted.md`) moved one horizon:

| h | skill | 90% CI (iid date bootstrap) |
|---|---|---|
| 3 | −0.064 | [−0.073, −0.056] |
| 7 | −0.010 | [−0.026, +0.005] |
| **14** | **+0.016** | **[−0.002, +0.032]** |
| 30 | −0.031 | [−0.068, 0.000] |

h=14 is the only horizon where the trained model's centre points positive. That panel chose the
question, so it cannot answer it, and its interval is an iid date bootstrap on overlapping 14-day
outcomes, which is too narrow. This read asks the question once on dates nobody has looked at.

## What was seen before writing this (disclosure)

- The table above, and everything in the August memo. Both are excluded from the read.
- On 2026-12-09 I counted the h=14 rows from 2026-10-15 to confirm the centre is still served
  and tilted. No outcome or error was computed. h=14 outcomes exist through forecast date
  2026-11-25. Rows from 11-19 to 11-25 are 5,657, one `model_version`, centre nonzero on 92.5%,
  median |r_hat| 0.011.
- The lag-centre exploratory replay (`2026-12-07-lag-centre-preregistration.md`) read realised
  returns on forecast dates through 2026-12-04, but never the GBM centre's error. The window below
  starts on 11-26, so h=14 outcomes for it did not exist when that replay ran.
- The h=14 ranking test (`changelog/2026-09-28-archive-basis-centre-rank-h14-kill.md`) was
  KILLED. That was about ordering items, not about error level. This question is new.

## The one question

Does the served centre (`r_hat = predicted_price_mid / current_price − 1`, the model's return on
its own quote, unshrunk) beat the last-price centre (`0`) on relative absolute error at h=14?

## Instrument (fixed now)

- **Panel:** `forecast_outcomes` partitions through `db/ops_store.py`, `horizon_days = 14`,
  served cohort `base_price ≥ $1`, `excluded_forecast_date` applied.
- **Error:** `r = actual_price / base_price − 1`. Skill = 1 − mean|r − r_hat| / mean|r|, paired
  per row. The rebase is the one `centre_vs_lastprice.py` uses. Reading r_hat off `base_price`
  would charge the model for the quote wedge.
- **Window:** the **first 20 scoreable h=14 forecast dates on or after 2026-11-26**. Later dates
  never enter, so a re-run returns the same answer. If there are no gaps, that is forecast dates
  11-26 to 12-15, and the read is possible on **about 2026-12-30**. The instrument refuses to run
  early.
- **No fitted parameter.** The centre is what production served, at lambda 1.

## Statistics

The lag-centre read's code, imported, not copied:

- moving-block bootstrap over forecast dates, block 14, 2,000 resamples, 90% interval;
- halves: dates 1–10 and 11–20;
- placebo: r_hat permuted across items within each date, 200 permutations.

## Bars

**PASS:** skill ≥ **+0.005**, the interval's lower bound > 0, skill > 0 in both halves, and skill
above the placebo's 95th percentile.

Anything else that is not VOID is **REFUTED**. There is no second window and no shrinkage refit.

## Void conditions (no verdict, no re-run on a new window)

- Fewer than 20 scoreable window dates (the instrument refuses).
- More than one `model_version` in the window (a retrain moved the arm mid-read).
- The centre is nonzero on fewer than 5% of window rows (it was switched off).
- Placebo mean above +0.005 (leakage).

## Consequences

- **PASS:** the GBM centre has skill at h=14 on unseen data. That is a written claim, not a serving
  change. Any change to which centre serves at which horizon goes through `CENTRE_CHAMPIONS` in its
  own reviewed PR (invariant 5). The clear next candidate is h=3, where the centre loses with a CI
  clear of zero.
- **REFUTED:** experiment_log row. The trained centre has no skill at any horizon, and the project's
  ML claim rests on the band (quantile-width read, `2026-12-09-quantile-width-preregistration.md`).

## Reproduce

```
cd backend
venv/bin/python -m scripts.gbm_centre_h14_read --archive-dir <fresh price-archive with ops/>
```

The local `price-archive/ops` is stale. Use a sparse clone of `cs2-oracle-data`
(`price-archive/ops/forecast_outcomes`).
