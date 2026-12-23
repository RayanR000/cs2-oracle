# Accuracy ceiling check and a screen of the unused data (nulls)

**Date:** 2026-12-22
**Status:** exploratory, not preregistered. No serving, band or model change. Scripts lived in
the session scratchpad and are not committed.
**Data:** served rows ≥ $1 in the `forecast_outcomes` partitions, resolved through 2026-12-21
(data commit 590a8e1). Most scored rows predate #185 and #195.

The question: is the product at its accuracy limit, and if not, what moves it?

## 1. Range width is near its ceiling

Rescaling the served 80% band with hindsight bounds what any recalibration can achieve. Forecast
dates from 2026-11-19, interval score (α = 0.2) ratio vs served:

| h | walk-forward per-tier rescale | hindsight scale per tier | hindsight scale per (date, tier) |
|---|---|---|---|
| 3 | 0.996 | 0.986 | 0.954 |
| 7 | 0.994 | 0.971 | 0.956 |
| 14 | 1.017 | 0.985 | 0.969 |

Even a per-date oracle scale gains 3-5%. Calibration and scale tuning cannot do more than that.

## 2. The centre from price history is at its ceiling

Past returns rank future returns: 7- and 14-day reversal has per-date rank IC −0.10 to −0.15
(t ≈ −4) at h = 3..14. But the MAE-optimal coefficient on a last-price centre, fit walk-forward,
is 0 at every horizon. The signal sits in the tails and does not move the median outcome.

## 3. The GBM centre loses at h=30 (shipped)

The centre gate gives PASS at h=30 once its width check is paired; promoted in #200. h=14 keeps
the GBM (it wins significantly); h=7 is unresolved.

## 4. Unused data: no gain beyond the cross-market ask gap

The supply and Skinport sales snapshots are collected in the same nightly run as the forecast
(collected_at − day: 23-28 h for both), so a same-day join is not a leak.

**Centre.** Candidates, each scored as an addition to `last price · exp(β · gap)` with both
coefficients refit walk-forward (MAE-optimal grid, dates from 2026-10-15):

| feature | rank IC beyond the gap (h=3 / 7 / 14) | error ratio vs last+gap (h=7 / 14 / 30) |
|---|---|---|
| Skinport 30-day sale median vs price (`sale_gap`) | +0.10 / +0.14 / +0.14 (t 5.8 / 4.9 / 3.0) | 0.997 / 0.999 / 1.000 |
| 7-day listing-count growth, 4 venues | −0.07 / −0.06 / −0.06 (t −5.1 / −2.4 / −1.8) | 0.998 / 0.999 / 1.000 |

Both rank items but leave the error within 0.3%, the same pattern as reversal. Not pursued.

For reference, the gap itself on a last-price centre, walk-forward: 0.977 / 0.984 / 0.994 at
h = 7 / 14 / 30 (wins 94-98% of dates at h=7/14). Its preregistered reads (#163) are still due.

**Width.** Turnover, depth, inflow, book thinness and listing age do predict how far the band
misses (rank IC up to ±0.11, t up to 5). A walk-forward band scaled by
`exp(tier + Σ cᵢ · zᵢ)` (refit weekly on the trailing 28 resolved dates) against a tier-only
scale, both on the served band:

| h | interval-score ratio | 90% CI | coverage |
|---|---|---|---|
| 3 | 0.994 | 0.993-0.998 | 75.6 → 75.2% |
| 7 | 0.996 | 0.993-1.002 | 75.2 → 74.8% |
| 14 | 1.001 | 0.997-1.007 | 72.9 → 72.9% |

Under 1%. This agrees with the 2026-12-16 refusal of liquidity cells. Not pursued.

**Buff bids (`aggregator_buff163_buy`).** `bid-panel.parquet` ends 2026-08-08 only because
`scripts/archive/build_bid_panel.py` was a one-off export. The source itself has been in the
price archive every day since 2026-07-11, about 30k items a day through 2026-12-21. It is live,
not frozen: 42-49% of item-days are unchanged from the previous observation in every month (the
dead youpin feed was 100%). It is excluded from price voting, and no feature reads it.

| feature | rank IC beyond the gap (h=3 / 7 / 14 / 30) |
|---|---|
| `bid_gap` = log(bid / price) | +0.10 / +0.08 / +0.06 / +0.04 (t 7.5 / 3.4 / 1.5 / 0.8) |
| `bid_chg3` = 3-day log change of the bid | +0.13 / +0.08 / +0.06 / +0.06 (t 11.0 / 3.5 / 1.8 / 1.1) |
| `spread` = log(Buff ask / bid), vs miss size | IC_miss +0.07 / +0.10 / +0.09 / +0.07 (t 5.9 / 5.4 / 3.5 / 1.6) |

Centre, both bid terms added to last price + gap, all coefficients walk-forward:

| h | error ratio vs last+gap | 90% CI | dates won | vs last price |
|---|---|---|---|---|
| 3 | 0.999 | 0.999-1.000 | 34% | 0.999 |
| 7 | 0.993 | 0.992-0.995 | 92% | 0.969 |
| 14 | 0.994 | 0.990-0.996 | 87% | 0.978 |
| 30 | 0.995 | 0.994-0.997 | 79% | 0.991 |

This is the only unused source with a centre gain whose CI excludes zero, but it is small
(0.5-0.7%). Width, spread and bid gap added to a per-tier scale: 0.997 / 0.997 / 0.997 at
h = 3 / 7 / 14 (CIs reach 1 at h=7/14). Null.

**Not screenable:** `steam-listings` has 12 dates (from 2026-12-10), enough for nothing beyond a
weak h=3 IC (steam gap IC +0.04, t 0.8). Re-screen once about 60 dates exist.

## Conclusion

Under the data collected today, the product is close to its accuracy limit: the band scale is
capped near 5% and every centre input except the cross-market gap and the Buff bids adds under 0.3%. What remains:
the gap reads (#163), bids as a small addition to the gap (0.5-0.7%, to be carried into the
gap's follow-up replay prereg if #163 passes, not tested alone), and new sources that carry
information not already in the price, the asks and the bids.
