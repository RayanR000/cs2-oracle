# Pre-registration: does the newest price beat the 3-observation median as a centre?

**Date:** 2026-12-07, written and committed **before any confirmatory number is computed.**
**Status:** PROPOSED. Authorizes one read per primary horizon (below) and nothing else. No serving,
band or model change.
**Context:** the centre has no skill against last price (`2026-08-25-gbm-retirement-decision.md`;
zero-shot Chronos refuted, `changelog/2026-12-07-chronos-zeroshot-null.md`). This tests the one lead
that survived a cheap exploratory look: the scoring baseline is itself a lagging statistic.

## Why a lead exists

The baseline "last price" is `resolve_anchors`: the median of the last `SMOOTH_WINDOW = 3` voted
observations at or before the forecast date (`backtest/price_resolution.py`). It lags the newest
observation. If the newest observation sits away from that median, the baseline tends to move toward
it. This is a measurement-lag effect in the baseline, not a forecast of where the market goes.

## What was seen before writing this (disclosure)

On 2026-12-07 I ran two exploratory replays on the served cohort (≥$1, `forecast_outcomes`
partitions), forecast dates **2026-10-15..2026-12-04** (last 40 per horizon). Findings:

- Quote-vs-base wedge: **void**, `current_price == base_price` on every recent row. Not tested here.
- `aggregator_sync` alone is flat on 77-100% of item-days, so a single-source lag feature is mostly
  zero. A median across 8 spot sources (feature below) is nonzero on 22% / 17% / 8.5% / 5% of
  rows at h=3 / 7 / 14 / 30.
- Fit on the first 20 dates, scored on the last 20, whole panel: skill +0.032 [+0.015, +0.054] at
  h=7, +0.016 [+0.002, +0.037] at h=14, +0.0007 at h=30, **-0.22 [-0.73, +0.06] at h=3** (unstable).
- Full-window MAE-optimal shrink (grid 0..2): h=3 0.0, h=7 **1.175** (skill +0.020), h=14 **1.40**
  (+0.011), h=30 2.0 at the grid ceiling (+0.0023).

All of that is **exploratory and excluded from the confirmatory read.** The confirmatory data must be
new.

**Amendment, same day, before any confirmatory number:** I then applied the frozen lambdas to the
60 older forecast dates (**2026-07-17..2026-10-14**, never used to choose anything):
h=7 skill +0.0126, 90% block CI [+0.0059, +0.0164], halves +0.019 / +0.005; h=14 +0.0125
[+0.0035, +0.0160], halves +0.021 / +0.004. Within-date placebo: h=7 -0.0032 [-0.0041, -0.0023],
h=14 +0.0011 [+0.0005, +0.0018]. A descriptive sweep at h=3 / h=30 gave +0.039 at lambda=1.0 and
+0.011 at lambda=1.4 (lambda not frozen for those at the time). The effect fades in the later half of
each holdout, and h=3 collapsed in the 10-15..12-04 window. Those dates are disclosed history and
excluded from the read; they motivate adding h=3 and h=30 below.

## The one question

Does a centre of `lambda_h * f` beat the last-price centre (`0`) on relative absolute error, out of
sample, at h=7 and h=14?

## Instrument (fixed now)

- **Feature f** for item *i* on forecast date *d*: for each source *s* in
  `{csgotrader, buff163, steam_spot, csfloat, csmoney, youpin, skinport, sync}` (all prefixed
  `aggregator_`), `f_s = p_s(d) / median(last 3 observations of p_s at or before d) - 1` from the
  daily price archive (`mean_price`, one row per item-source-day). `f` = median of `f_s` across
  the sources that have one on *d* (or *d* - 1 day). Rows with no `f` are dropped for BOTH arms.
- **Centre:** `r_hat = lambda_h * f`, a return on the served base. **lambda_3 = 1.0,
  lambda_7 = 1.2, lambda_14 = 1.4, lambda_30 = 1.4**, rounded from the exploratory fits and **frozen**. No refit, ever.
- **Baseline:** centre 0 on the same base, same rows.
- **Error:** relative, `|r_actual - centre|` with `r_actual = actual_price / base_price - 1`
  (identical to `centre_vs_lastprice.py`). Skill = 1 - MAE_lag / MAE_lastprice, paired per row.

## Panel (fixed now)

- **Source:** `forecast_outcomes` partitions through `db/ops_store.py`, served cohort ≥$1,
  `excluded_forecast_date` applied.
- **Confirmatory window:** the **first 20 scoreable forecast dates on or after 2026-12-08**, per
  horizon. Later dates never enter, so a re-run returns the same answer.
- **Horizons:** h=7 and h=14 are primary. h=3 (lambda_3 = 1.0) and h=30 (lambda_30 = 1.4) are
  secondary: same bars, reported and logged, but the overall verdict rests on the primaries.
- **Read timing:** one read per horizon at 20 scoreable dates (forecast dates 2026-12-08..12-27 plus
  the horizon). Expected h=3 ~2026-12-31, h=7 ~2027-01-03, h=14 ~2027-01-10, h=30 ~2027-01-27.
  The instrument refuses to run early.

## Statistics

- **Interval:** moving-block bootstrap over forecast dates, block length = h dates, 2,000 resamples,
  90% interval on skill (`research/2026-10-09-date-overlap-sensitivity`: date series are strongly
  autocorrelated).
- **Halves:** skill on dates 1-10 and 11-20 separately.
- **Placebo:** permute `f` across items within each forecast date, 200 permutations. Shuffling a
  skewed feature adds noise to the centre, so the placebo is not expected to sit at zero (holdout:
  -0.003 and +0.001). The rule is therefore **relative**: the run is **void, not a result,** if the
  placebo mean exceeds **+0.005** (a shuffled feature scoring positive means leakage; a negative placebo
  is the expected noise cost and is not a fault). A PASS additionally requires real skill
  above the placebo's 95th percentile. A true null reads real ~ placebo and is therefore REFUTED,
  never voided.

## Bars

**PASS (per primary horizon):** skill ≥ **+0.005** (the exploratory effect is +0.011 to +0.020;
half of the smaller is the floor) **and** the interval's lower bound > 0 **and** skill > 0 in both
halves.

**Overall:**
- both primaries PASS → **the lag centre beats last price at h=7 and h=14.** Secondaries are
  reported beside it; "market-wide" is claimed only if h=3 and h=30 also PASS.
- one PASS → **partial**, reported per horizon.
- none → **refuted**, logged. No second window and no new lambda.

## Void conditions (no verdict, no re-run on a new window)

- Fewer than 20 scoreable window dates at a horizon (the instrument refuses).
- Feature nonzero share < 5% of window rows at that horizon (the sources went flat; untestable).
- Placebo mean above +0.005 (leakage).
- The aggregator's source set or `SMOOTH_WINDOW` changes inside the window.

## Report-only, no bar

Share of rows with nonzero `f`; mean absolute gain per nonzero row in return terms against the
5-11% marketplace round-trip spread (`backtest/friction.py`). A skill PASS does **not** claim a
tradable edge; it claims the baseline lags.

## Consequences

PASS: a follow-up note, not a serving change. The next question would be whether the effect survives
the spread, which needs its own preregistration. Refuted: experiment_log row, and "beat last price
market-wide" stays closed after two more centre tests (Chronos, lag).

## Open (builder's call, mine)

- Instrument script `backend/scripts/lag_centre_read.py`, same refuse-early guard and one-run
  protocol as `tier_coverage_read.py`. Not written; it comes after approval of this document.
- Data reads go through `db/archive.py::prices_relation` plus `archive_universe_sql_filter()` (the
  archive-reads and item-universe rules). The exploratory replays used an explicit source list on a
  raw glob; re-running the holdout through the filter reproduced them (h=7 +0.0126, h=14 +0.0125).
  Production voting excludes `steam_spot` (a second Steam ballot); the 8-source feature above keeps it
  because lambda was fitted with it. Without it the holdout is a little better (h=7 +0.0154,
  h=14 +0.0143), so the frozen choice is the conservative one.
- Date alignment tolerance of 1 day for `f` is my call; a feature older than that is dropped.
