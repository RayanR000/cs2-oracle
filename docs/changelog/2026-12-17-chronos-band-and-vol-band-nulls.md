# Zero-shot Chronos bands and an EWMA volatility band do not beat the served band

**Date:** 2026-12-17
**Scripts:** `backend/scripts/archive/chronos_band_vs_naive.py`, `chronos_band_vs_served.py`, `vol_scaled_band_vs_served.py` (read-only; each runs in under 6 min on an M4; they read scratch paths that must be re-pointed to re-run)
**Status:** exploratory and **not preregistered**; capped at about 2 rounds. No serving change.

## Question

The zero-shot Chronos centre was a random walk (`2026-12-07-chronos-zeroshot-null.md`), but those
reads only scored the centre. Does Chronos-Bolt-small's own q10/q90 make a usable 80% band? And does
a fast-adapting EWMA volatility band beat the served band after the 12-06 shift?

## Method

- **Series:** daily median across the non-`aggregator_sync` sources (that source is flat 87% of days),
  forward-filled at most 3 days. Items at or above $1.
- **Chronos band:** `amazon/chronos-bolt-small`, context 256 days, q10 and q90 at the horizon.
- **Naive band (first test only):** the item's own trailing h-day return quantiles, last 180 days.
- **Served comparison:** `ops/forecast_outcomes` (2026-08..12, `lgbm-v3`), same rows, scored on
  `actual_price`. Chronos band rescaled to the served `base_price`.
- **Vol band:** centre = base price; width = sqrt(EWMA vol 0.94 x EWMA vol 0.985) x sqrt(h); multiplier
  from the 10th/90th percentile of standardized residuals over the trailing 28 days, **resolved rows
  only** (`target_date <= forecast_date`), pooled per horizon.
- **Score:** interval score (alpha 0.2) per dollar of base price, per-date means, 90% date-bootstrap CI.

## Results

**Chronos vs a naive band** (about 50 weekly origins, up to 400 items each, 2025-09 to 2026-09):

| h | Interval score ratio (Chronos / naive) | 90% CI |
|---|---|---|
| 3 | 1.20 | [1.01, 1.40] |
| 7 | 1.26 | [1.05, 1.48] |
| 14 | 1.43 | [1.17, 1.73] |
| 30 | 1.71 | [1.37, 2.08] |

A 15-date, 300-item first pass showed Chronos 0.94x at h=7 (11/15 dates); it did not survive the larger
sample. Before 2026-03 Chronos is about even at h=7/14 (0.91, 0.96); after it is 1.56 and 1.83.

**Chronos vs the served band** (13-16 weekly forecast dates per horizon from 08-03, about 4,000 rows each):

| h | Coverage (served / Chronos) | Ratio (Chronos / served) | 90% CI |
|---|---|---|---|
| 3 | 81.5 / 75.3 | 1.03 | [0.97, 1.09] |
| 7 | 82.8 / 72.9 | 1.07 | [0.96, 1.17] |
| 14 | 83.9 / 71.1 | 1.15 | [1.02, 1.27] |
| 30 | 91.0 / 60.5 | 1.25 | [1.07, 1.42] |

**EWMA volatility band vs served** (74,382 rows, forecast dates 09-07 to 12-13):

| h | Coverage (served / vol) | Ratio (vol / served) | 90% CI |
|---|---|---|---|
| 3 | 79.0 / 76.6 | 1.03 | [1.00, 1.07] |
| 7 | 79.9 / 73.2 | 1.06 | [1.02, 1.11] |
| 14 | 79.6 / 67.7 | 1.13 | [1.07, 1.19] |

After 12-06 at h=3 the vol band held tiers 1/2/4 at 83/78/84% coverage (served 73/71/70) but scored 1.06x.
At h=7 it fell to 61/55/50% in tiers 2-4 (served 69/74/75), ratio 1.38x.

## Caveats

- The served-vs-Chronos and vol-band panels are samples of the served rows; post-12-06 cells are partial
  (only resolved outcomes) and tier 5 cells are thin.
- Not preregistered; neither test is a verdict on a preregistered claim.
- Served coverage before the #185 factor (target 80%): h=7 after 12-06 was 67/65/71/63% in tiers 1-4.
  This is the baseline for the post-deploy check; first scoreable h=3 post-deploy forecasts resolve ~12-19/20.

## Action

Both arms `refuted`. A band calibrated on resolved outcomes lags a regime shift by about the horizon,
which Chronos, the PID test (void) and this vol band all hit. The remaining idea, if #185 misses its
target, is the served band widened on a realized-volatility jump relative to its own baseline.
