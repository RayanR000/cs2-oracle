# Pre-registration: do new releases need their own h=3 width factor?

**Date:** 2026-12-30, written before any window date had a forecast.
**Status:** PROPOSED; frozen when merged. Authorizes one read. No serving or model change.
**Instrument:** `backend/scripts/new_release_width_read.py` (+ `tests/test_new_release_width_read.py`).

## Why

New releases (not `is_backfilled`, served at h=3 only) covered 50.2% on forecast dates 12-22..12-26, against 71.9%
for established items (`changelog/2026-12-30-gbm-centre-h14-refuted-and-h3-coverage-recheck.md`). They take a width
factor fitted on established items only.

**An earlier decision said no to this.** `changelog/2026-09-30-serve-new-releases-at-h3.md` ruled out a per-cohort
width as a Mondrian cut, after volatility-binned Mondrian failed its confirm on 2026-09-13. Two things changed: #185
now serves a per-tier factor read from live outcomes, which is this same rule on another cut, and there are now 80+
dates of live new-release outcomes where there were none.

## What was seen first (disclosure)

Exploratory, 2026-12-30, data 906fd10. **This instrument, `--replay`**, interval score as a ratio
(`data/2026-12-30-new-release-width-replay.txt`):

| forecast dates | vs served | vs served x1.5 | coverage, own vs served | median width, own vs served |
|---|---|---|---|---|
| all, 10-11..12-26 | 0.969 [0.946, 1.003] | 0.977 | 76.4 vs 73.6% | 13.4 vs 13.0% |
| 10-15..11-18 (calm) | 0.997 [0.993, 1.000] | 0.963 | 80.4 vs 83.1% | 10.9 vs 12.4% |
| 11-19..12-14 | **1.015** [1.003, 1.016] | 1.018 | 75.4 vs 73.6% | 14.0 vs 12.4% |
| 12-15..12-26 | 0.904 [0.823, 0.948] | 0.953 | 67.2 vs 48.6% | **39.2 vs 14.9%** |

- **The whole gain is from 12-15 on.** Before that the arm is level or slightly worse. Over all dates it would fail
  bar 1 below, because the interval crosses 1.
- **The gain costs a lot of width.** In the last window the median range is 2.6 times as wide.
- Caps of 3 and 4 were also tried: more coverage in the last week, worse score overall (0.968 and 0.973, against
  0.964 at 2.0 on a near-identical first script). 2.0 is kept because it is also the existing `FACTOR_MAX`.
- Taking the larger of the own and served factors was tried: 0.968. Not kept.

## Frozen procedure

- **Rows:** h=3, new releases, `current_price` ≥ $1, resolved, `excluded_forecast_date` applied.
- **Factor:** the split-conformal 80% quantile of the base-band score (served multiplier divided out) over the last 7
  forecast dates whose outcomes resolved on an earlier day than the forecast. All tiers pooled, clamped to [0.4, 2.0].
  Refit every date. Fewer than 7 such dates: the served band.
- **Arm:** the served band scaled about its centre from the recorded `band_multiplier` to that factor. The centre does
  not move.
- **Baselines:** the band as served, and the served band always 1.5 times as wide.
- **Window:** the first 20 scoreable forecast dates on or after **2026-12-31**. Read about **2027-01-23**. One run;
  later dates never enter; a refusal does not use up the read.

## Metric and bars

Interval (Winkler) score at 80%, in returns (the basis of `in_interval`), ratio of sums. 90% moving-block bootstrap
over dates (block 7, 2,000 draws).

**PASS**, all of:

1. vs the served band ≤ 0.97, upper bound < 1;
2. vs the served band x1.5 < 1 (otherwise the gain is only "wider", not the factor following the market);
3. coverage closer to 80% than the served band's;
4. no tier 1-3 loses more than 3pp of coverage.

**VOID** under 100 rows per date, or if over 5% of rows have no known factor. Otherwise **FAIL**. A failed bar does not
license a new cap, window length or cut on this window.

Coverage and median width are always reported beside the verdict. A PASS does not mean the range is calibrated.

## What each outcome leads to

- **PASS:** a reviewed PR that serves the factor for new releases, behind a flag that is off. Turning it on is a
  separate decision by the user, and not before the h=3 reads on the current band are done (#175, #188, #206, #214 and
  the tier-windowed conformal read), because new releases are in the rows some of them compare against.
- **FAIL:** the width stays. The remaining option is to stop serving new releases while their range does not hold,
  which is also the user's decision.

## Known risks

- **The market may calm down before the window ends.** The replay says the arm then gains nothing, so a FAIL is a
  likely result and would mean "not needed in calm markets", not "wrong in a rising one".
- 20 dates hold about 6 independent 3-day windows, and most rows are one release (July 2026).
- The factor lags a jump by about a week, like the tier factor: the first days after one stay under-covered.

## Running it

    venv/bin/python -m scripts.new_release_width_read --read --archive-dir DATA/price-archive
