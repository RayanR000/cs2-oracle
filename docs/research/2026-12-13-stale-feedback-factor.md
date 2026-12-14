# Why the served h=3 band multiplier froze at 0.538 for ten weeks

**Date:** 2026-12-13
**Status:** exploratory diagnosis, **not preregistered**, h=3 only, descriptive. No serving change. Uses the
fresh sparse clone of `cs2-oracle-data` (ops partitions through 2026-12-10). Reads no h=7 outcome and none of
the 2026-12-14 window of `2026-12-13-tier-feedback-factor-preregistration.md`.
**Instrument:** `scripts.tier_feedback_replay.load_panel` (served rows >= $1, established items, base-band
scores `r * band_multiplier`), then ad hoc tables below. Not committed as a script.

## What was observed

The served `band_multiplier` at h=3 was **0.538 from 2026-09-22 to about 11-28**, then 0.540 / 0.556 / 0.565
(weeks of 11-23, 11-30, 12-07). At h=7 it sat near 0.58-0.63 from 09-29. Meanwhile served coverage fell:

| week of | dates | served multiplier | published coverage | factor the week's rows needed (q80 of base-band r) | tier 1 needed | tier 3 needed |
|---|---|---|---|---|---|---|
| 09-21 | 7 | 0.538 | 84.0% | 0.490 | 0.574 | 0.180 |
| 09-28 | 7 | 0.538 | 84.4% | 0.479 | 0.538 | 0.203 |
| 10-05 | 7 | 0.538 | 76.7% | 0.635 | 0.718 | 0.316 |
| 10-12 | 7 | 0.538 | 82.5% | 0.538 | 0.592 | 0.236 |
| 10-19 | 7 | 0.538 | 82.4% | 0.538 | 0.606 | 0.285 |
| 10-26 | 7 | 0.538 | 82.2% | 0.538 | 0.592 | 0.274 |
| 11-02 | 7 | 0.538 | 82.3% | 0.538 | 0.538 | 0.343 |
| 11-09 | 7 | 0.538 | 80.3% | 0.538 | 0.628 | 0.277 |
| 11-16 | 7 | 0.538 | **71.5%** | 0.718 | 0.808 | 0.419 |
| 11-23 | 7 | 0.540 | **69.2%** | 0.777 | 0.873 | 0.424 |
| 11-30 | 7 | 0.556 | 75.4% | 0.679 | 0.741 | 0.370 |
| 12-07 | 4 | 0.565 | 72.5% | 0.753 | 0.778 | 0.469 |

## Why it froze: two mechanisms

**1. Dilution by an equal-weight cumulative panel.** The factor is baked at Monday's full retrain from every
resolved served row since the 09-06 geometry floor (`served_recalibration.served_coverage_factors`; a baked
factor is never overridden, `2026-09-28-served-feedback-live-refresh-per-horizon.md`). Re-computing it as of
each Monday from rows with `resolved_at <=` that day reproduces the served values: cumulative q80 = 0.538 on
every Monday from 09-28 to 11-23, **0.556 on 11-30** and **0.568 on 12-07** (served 0.556 and ~0.565). Ten weeks
near 82% coverage outvote three weeks near 70%. The needed factor rose ~35-45% within two weeks (0.54 -> 0.72-0.78).
A rolling 30-date window would have read 0.628 on 11-30 and 0.646 on 12-07: closer, still lagging.

**2. A tie atom pins the quantile.** Bands and prices are quoted in cents, so for cheap items many outcomes land
exactly on a band edge. Over 10-12..11-09 (23,708 rows), **2.84% of rows have r = 1.0 exactly** (the published
80th percentile of r is exactly 1.0) and 6.6% have r = 0. The conformal quantile therefore falls on the atom
(r_base = 0.5385 = the served multiplier), and the factor cannot move until the cumulative mass below it drops
by roughly the atom's width (~3pp). It is a dead zone, not a bug, but it makes a stale factor stickier.

## What it says about the tier prereg

- The tier gradient is **persistent**, not a recent shift: tier 3 needed 0.18-0.47 against tier 1's 0.54-0.87
  in **every** week, a roughly 2-3x spread, even in the weeks (10-12..11-09) when the pooled factor was exactly
  right and coverage was 80-82%. A single scalar was always going to be wrong for most rows. This favours the
  tier dimension adding value beyond a fresh scalar factor.
- The **level** miss since 11-16 is separate and is the lag/dilution above. Both fixes are needed in principle;
  the preregistered replay separates them (bar 4 is tiered vs tierless; tierless vs served is reported).
- Caveats: in-sample weekly tables, not a test; h=3 only; the 11-16+ weeks overlap the dates the h=3 width and
  tier reads already used, so nothing here is new evidence for those verdicts.

## Candidate follow-ups (none started)

- A rolling-window scalar factor, shorter than 30 dates, in `served_recalibration.py` (own prereg; the replay's
  `FIT_DATES` is frozen at 30 and will not be tuned on this diagnosis).
- A weekday-agnostic refresh: the factor is only re-baked at Monday's retrain; the live per-horizon refresh
  skips any horizon already baked.
