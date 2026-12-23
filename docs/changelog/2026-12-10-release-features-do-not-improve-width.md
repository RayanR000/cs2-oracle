# Release-timing features do not improve a learned band width

**Date:** 2026-12-10
**Verdict:** refuted (events), measured (learned width vs per-tier multiplier). Exploratory, not preregistered. No serving, band or model change.
**Script:** `backend/scripts/archive/event_width_historical_ab.py`

## Why this was run

A model-free look at the 2016-2025 Steam archive showed market-wide forecast error 11-23% higher within 30 days of a case or collection release (90% intervals above zero at h=3/7/14, ~3,200 dates). A preregistration and instrument for a served-panel read were drafted, then dropped, for two reasons: `event-calendar.parquet` is a one-shot ingest (2026-08-06) whose last row is 2026-08-16 in both the local copy and the data repo, so no served-era date has event features; and the 2016-2025 history has enough release events to answer the question now.

## What ran

900 liquid (≥$1, 30-day mean volume ≥5) Steam items, one date in three, source `IS NULL`. Anchor = median of the last 3 observations (the scoring baseline's `SMOOTH_WINDOW`); target `z = log(P[t+h]/anchor) / hw`, `hw = 1.2816 * vol20 * sqrt(h)`. Three LightGBM q10/q90 arms (250 trees, 15 leaves): **C** base features (`logA`, price tier, `log hw`, vol20/vol60 ratio, 7-day move); **E** C plus capped days-since case, collection and capsule release; **P** E with the event vectors permuted across dates in fit and calibration. **M** is a per-tier multiplier. Fit ≤ 2022-12-31 (purged by h), calibration 2023-01..06 (per-horizon scale to 80%), test 2023-07-15..2025-12 (290 dates, ~185k rows per horizon; 26% of rows within 30 days of a release). Winkler interval score (α=0.2) on log return; block bootstrap over dates, 600 resamples.

## Result

| h | E / C | E / P | C / M | coverage C / E / P / M |
|---|---|---|---|---|
| 3 | 1.023 [1.011, 1.033] | 1.009 [0.993, 1.024] | 0.856 [0.833, 0.881] | 83.5 / 84.0 / 84.6 / 84.5 |
| 7 | 1.051 [1.030, 1.066] | 1.013 [0.993, 1.029] | 0.795 [0.776, 0.825] | 87.9 / 89.1 / 89.5 / 87.8 |
| 14 | 1.051 [1.032, 1.063] | 1.004 [0.980, 1.022] | 0.743 [0.729, 0.778] | 90.4 / 91.0 / 90.7 / 90.4 |

- **Events add nothing.** E is slightly worse than C at every horizon with the 90% interval above 1, and E is indistinguishable from the permuted placebo. The same sign holds in 2023, 2024 and 2025 separately. The raw lift after releases is absorbed by the trailing-volatility features already in C.
- **The learned width is the real gain.** C beats the per-tier multiplier by 14% / 21% / 26% at similar coverage.

## Limits

Older Steam-only era and my own volatility-scaled baseline, not the served band. Coverage runs above 80% (83-90%) because the 2023H1 calibration slice was calmer than the test. This is not a confirmatory read of the served model. It does not test whether events help the direction or centre (the centre has no skill beyond last price either way).

## Consequence

Do not propose event or release features for width. The width work stays with the frozen LightGBM and PyTorch arms (`2026-12-09-quantile-width-preregistration.md`), read ~12-11/12-15/12-22. Separately, `event-calendar.parquet` is stale since 2026-08-16 and nothing refreshes it; refresh it only if a future use needs it.

## Addendum: window-CNN width on live-era data (2026-12-10)

The 2016-2025 Steam result for a CNN over the raw 60-day price window (4-7% better than LightGBM width, 20-29% better than the multiplier) did not reproduce on the served voted composite: 1,422 items, 2026 only, break days excluded, fit ≤ 09-30, test forecast dates 10-15..11-18. CNN / LightGBM 1.000 / 1.008 / 1.008 at h=3/7/14 (90% intervals include 1), CNN / MLP 0.92-0.96, CNN / multiplier 0.89-0.92. About 17 test dates, so low power.

**Not pursued (2026-12-23).** A preregistered served-panel read of the CNN was drafted (#159) and closed before anything was frozen
or scored. It had no live-era edge over LightGBM; the frozen tabular arms it had to beat failed at h=3 and h=7 and lost at h=14; and the
per-tier factor (#185, served from 12-16) changed the served half-width it scales partway through its window. The preregistration and
instrument are on the branch `research/window-cnn-width-code` (`3fc3def`).
