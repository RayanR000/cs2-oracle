# Pre-registration: should served forecasts start from the newest price, not the 3-observation median?

**Date:** 2026-12-27, written before any window date had a forecast.
**Status:** PROPOSED; frozen when merged. Authorizes one read each at h=3, h=7 and h=14 (h=30 is reported
only). No serving, scoring or model change.
**Instrument:** `backend/scripts/newest_price_read.py` (+ `tests/test_newest_price_read.py`).

## What is already known

`predict` replaces every item's newest price with the median of its last 3 observations, so the served
quote trails. `SERVE_OUTLIER_GATED_ANCHOR=1` (built, off) serves the newest price unless it is more than
10% from that median. This is not a new idea:

- **2026-08-11** (`changelog/2026-08-11-serving-anchor-freshness-measured.md`): four replay anchors; dollar
  error improved in 14 of 16 cells. "A serving win, not a forecasting one."
- **2026-08-15 / 08-25:** not a coverage fix, and replay cannot measure it. It "needs the production
  pairing", which exists only by waiting. The nightly `ops/anchor_audit` files (from 2026-08-24) record both
  prices at serve time, so that pairing now exists and is what this read uses.
- **2026-12-07:** the lag-centre prereg tests a per-source version with fixed multipliers. It is separate and
  unchanged; its own void rule (source set changes in the window) may apply after #195.

## What was seen first (disclosure)

Exploratory, 2026-12-27, data commit fcd0f4c, forecast dates 10-01..12-03, rows ≥ $1. **This instrument,
`--replay`**, ratios vs served, on the centre served today at each horizon:

| | h=3 | h=7 | h=14 | h=30 |
|---|---|---|---|---|
| centre error | 0.932 [0.919, 0.944] | 0.953 [0.939, 0.965] | 0.971 [0.957, 0.982] | 0.992 [0.978, 1.000] |
| centre error, live-venue price | 0.943 [0.928, 0.959] | 0.949 [0.935, 0.962] | 0.966 [0.953, 0.977] | 0.990 [0.977, 0.997] |
| interval score | 0.969 [0.957, 0.979] | 0.957 [0.941, 0.969] | 0.974 [0.962, 0.985] | 1.005 [0.996, 1.011] |
| coverage, newest vs served | 82.3 vs 79.9% | 80.0 vs 78.7% | 79.1 vs 78.4% | 88.4 vs 88.7% |
| dates won | 62/64 | 59/64 | 52/64 | 37/57 |
| **live-venue move** | **1.144** | **1.058** | **1.029** | **1.013** |

- **It is not forecasting skill.** The last row scores the forecast's return against the live venues' return
  from the forecast day, and there the newest price is worse at every horizon. The gain is that the published
  price starts from a less stale number. It must never be described as predicting the market better.
- The replay rows used the pre-#195 price vote. A rebuild of the current vote, without the model, gave
  0.928 / 0.975 / 0.987 against the 3-observation median.
- Two other variants were tried: no 10% gate (better on centre error, but serves spikes) and 70% of the
  distance (same). The gated one is kept because it is the switch that already exists.
- No forecast date from 12-04 on was scored.

## Frozen procedure

- **Multiplier:** `newest / median` from that night's `anchor_audit` file (`price / _smoothed_price`), or 1 if
  they differ by more than `ANCHOR_OUTLIER_TOLERANCE` (10%) or no row was recorded. Nothing is fitted.
- **Arm:** served low, mid and high all times the multiplier. Baseline: the forecast as served.
- **Rows:** `base_price` ≥ $1, resolved, `excluded_forecast_date` applied.
- **Window:** the first 20 scoreable forecast dates on or after **2026-12-28**. Reads about **2027-01-19**
  (h=3), **01-23** (h=7), **01-30** (h=14), **02-15** (h=30). One run each; later dates never enter; a
  refusal does not use up a read.

## Metric and bars (h=3, 7 and 14, each on its own)

Losses are in **dollars over the base price**: the published numbers against the realised price. 90%
moving-block bootstrap over dates (block 7, 2,000 draws).

**PASS**, all of:

1. centre error ≤ 0.985, upper bound < 1;
2. dollar error < 1;
3. centre error against the live-venue price (median of buff163, csfloat, csmoney, skinport on the target
   date), upper bound < 1;
4. at least 13 of 20 dates won;
5. interval (Winkler, 80%) score ≤ 0.99, upper bound < 1;
6. coverage not more than 1pp below the served band's;
7. no tier 1-3 loses more than 3pp of coverage.

**VOID** if shuffling the multiplier between the day's items also lowers centre error, or if under 90% of
rows have a recorded serve-time price. Otherwise **FAIL**. A failed bar does not license a new bar, gate or
multiplier on this window. The live-venue move is always reported beside the verdict.

Bar 6 is one-sided: the arm does not change the band's relative width, so extra coverage is not bought with
width. It was chosen after seeing h=3 rise to 82.3%.

## What a PASS authorizes, and what blocks it

A reviewed PR, with these settled first:

- **The scorer.** `_derive_verdict` rebases the band by `base / quote` for `in_interval`, so with the switch
  on, published coverage would be graded as if the band still started from the median and would not show the
  gain. **Decided by the user on 2026-12-27, before any window date:** if the switch goes on, the public
  coverage number is graded in plain dollars (did the realised price land inside the published range). The
  calibrated figure stays reported beside it internally. The two are identical while the switch is off, so
  the scorer does not change until then.
- **All horizons at once.** The environment switch moves every horizon. It may be turned on only if h=3, h=7
  and h=14 all PASS and h=30 is not worse than 1.01 on centre error; otherwise it needs a per-horizon version.
- **Timing.** Not before the reads on the current served baseline are done (#163, #175, #206, #213), because it
  changes what they compare against. Turning it on is a separate decision by the user.

## Known risks

- One regime: 20 dates hold about 6 independent 3-day windows, 3 of 7 days and 1-2 of 14.
- The gain overlaps with the learned h=3 band (#206), which has the base-vs-live distance as a feature, and may
  overlap with the ask gap (#213). Gains must not be added together.

## Running it

    venv/bin/python -m scripts.newest_price_read --read --horizon 3 --archive-dir DATA/price-archive
