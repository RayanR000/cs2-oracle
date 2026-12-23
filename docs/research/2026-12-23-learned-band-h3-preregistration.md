# Pre-registration: does a learned 3-day band beat the served band?

**Date:** 2026-12-23, written before any window date had a forecast outcome.
**Status:** PROPOSED; frozen when merged. Authorizes one read at h=3. No serving or model change.
**Instrument:** `backend/scripts/learned_band_h3_read.py` (+ `tests/test_learned_band_h3_read.py`).

## Why another width test

The quantile-width reads scored 0.767 (h=3) and 0.839 (h=7) against the served band and were KILLED,
because coverage (73.1% / 72.8%) was outside 80 ± 3pp. The served band covered 71.1% / 70.1% on the
same dates. **Those verdicts stand.** This is a different model (raw venue quotes, refit weekly,
calibrated online) on dates neither saw, judged against what is served today.

## What was seen first (disclosure)

All exploratory, 2026-12-23:

- **Scratch models, h = 3/7/14/30, dates 10-15..12-03.** Score vs served, live-venue prices, all
  inputs: 0.836 / 0.864 / 1.017 / 0.882. h=30 holds about one independent window. h=3 was chosen
  because of these results.
- **Dates 12-04..12-19 at h=3** were scored for three price-only variants. Best: 0.95 on live
  venues, 0.92 on the official price, both against the rescaled served band. The simplest (tier
  plus trailing volatility) was 0.99 on live venues. The market turned from falling to rising
  there, so the gain in the window may be much smaller than below.
- **This instrument, `--replay`, 10-15..12-03** (50 dates): vs served 0.866 [0.852, 0.878], vs
  rescaled served 0.877 [0.857, 0.893], live venues 0.827 [0.814, 0.834], coverage 78.7% vs 79.2%,
  won 50/50 dates, placebo 1.080. It has not been run on 12-04 or later.
- **One bar changed after that replay:** coverage was "at least the served band's". It failed by
  0.5pp only because served over-covers $20+ items (91-93%). It is now distance from 80%.

## Frozen procedure

- **Rows:** h=3, `base_price` ≥ $1, resolved, `excluded_forecast_date` applied.
- **Features:** the list in `build()`: trailing returns, volatility and range of the median of four
  live venues (buff163, csfloat, csmoney, skinport; at least 3 quoting), each venue's deviation from
  it, Buff bid, four supply venues' asks and listing counts, lis-skins depth, Skinport sales, price
  and tier. The served band is not an input.
- **Model:** LightGBM q10 and q90 of the 3-day live-venue log move, `LGB_PARAMS`, 250 trees.
- **Refit:** every 7 days counted from 2026-10-01, on forecast dates from 2026-08-13 whose labels
  clear `embargo_days(3)` = 16 days. This rule is frozen, not one set of weights, because the market
  turned in December.
- **Online scale:** per tier, the multiplier (0.41-2.46) that minimised the score over the trailing
  28 days of resolved dates. The rescaled-served baseline gets the same layer.
- **Window:** the first 20 scoreable forecast dates on or after **2026-12-24**. Read about
  **2027-01-16**. One run; later dates never enter; a refusal does not use up the read.

## Metric and bars

Interval (Winkler) score at 80%, per dollar of base price, on the official `actual_price`, as a
ratio of sums. 90% moving-block bootstrap over dates (block 7, 2,000 draws).

**PASS**, all of:

1. vs the served band ≤ 0.97, upper bound < 1;
2. vs the served band with the same online scale ≤ 0.98, upper bound < 1 (otherwise the gain is
   only recalibration);
3. vs the served band < 1 when both are scored on live-venue prices;
4. coverage no further from 80% than the served band's, within 1pp;
5. no tier 1-3 both under 70% and more than 3pp below the served band's.

**VOID** if swapping the learned bands between items of the same date and tier does not make the
score worse. Otherwise **FAIL**. A failed bar does not license a new bar, feature or refit on this
window.

Coverage against 80% is always reported beside the verdict. **A PASS does not mean the band is
calibrated**, and it must not be described that way.

## What a PASS authorizes

A reviewed PR that computes the learned h=3 band nightly behind a flag that is off. Turning it on is
a separate decision by the user. h=7 and h=14 are not covered.

## Known risks

- One regime: 20 dates hold about 6 independent 3-day windows.
- The training window includes months of frozen feeds. The label avoids them; `base_price` before
  2026-12-22 does not.
- The served band changed on 12-16 (#185) and 12-22 (#195), so the comparison is with today's band,
  not the one in the replay. If serving changes at h=3 during the window, report the date and the
  ratio on either side.
- The #163 gap reads (h=7/14, first 20 dates from 12-04) use some of the same supply inputs. This
  read is h=3 on later dates, so its number does not reveal theirs.

## Running it

Extract the archive from the data repo's `origin/main`, then, from `backend/`:

    venv/bin/python -m scripts.learned_band_h3_read --read --archive-dir DATA/price-archive
