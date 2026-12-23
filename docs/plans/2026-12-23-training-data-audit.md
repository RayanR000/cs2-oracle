# Training-data audit: flip-flop prices in the training frame (frozen before computing)

Written 2026-12-23, before any number below was computed. Read-only. No model or serving change.

## Why

The catalyst validation (#202) found ±7 log "jumps" that reverse within days, concentrated in
2022-24 and in thin old collections. That read used the raw median of `mean_price` across
sources, with no universe filter. The model trains on a different frame: the voted price
(`fetch_price_history(days_back=1460, backfilled_only=True, universe="train")`), then the $1
median floor (`_filter_by_median_price`). The question is whether the breaks survive into that
frame, and if they do, whether they cost served accuracy.

## Frame

The training frame as `train()` builds it, before feature engineering, on the archive at
`cs2-oracle-data` origin/main `d82052f` (fetched 2026-12-23).

## Definitions

- One-day log return `r_t = ln(p_t / p_prev)`, `p_prev` the item's previous priced day (gaps of
  at most 3 days; larger gaps do not count as a step).
- **Flip day**: `|r_t| >= ln 2` (a ≥2× move) and within the next 3 priced days the price comes
  back at least half the move in log terms (`|ln(p_{t+k}/p_prev)| <= |r_t|/2` for some
  `k <= 3`). Reported also at `>= ln 3` and `>= 5` (the catalyst scale).
- **Contaminated row (target)**: a training row (item, date t, horizon h) whose window
  `(t, t+h]` contains a flip day, or whose date t is itself a flip day. Horizons 3, 7, 14, 30.
- **Contaminated row (features)**: the 60-day lookback `[t-60, t]` contains a flip day.

## Reads

1. Flip-day count and share of item-days, by year and by collection.
2. Share of contaminated rows per horizon (target and features).
3. Served effect: items with ≥1 flip day in the window vs items with none, within price tier
   (the served tiers), on resolved served outcomes from 2026-12-01 on: coverage (`in_interval`)
   and median `pct_error`. Descriptive only, because flip-prone items differ in other ways too.

## Decision rule

- **Material** if the share of target-contaminated rows is **≥ 1%** at any horizon. Then the next
  step is a guard design plus a replay preregistration, like #195. A spike guard on *serving*
  already failed (`fix/spike-guard`, 12-21), so this guard would act on *training rows* only.
- **Not material** if it is under 1% at every horizon. Record the null in `docs/experiment_log.csv` and
  stop.
- Read 3 does not change the decision. It is reported for context.

One run. Fixing a bug in the script is fine. Changing a definition after seeing a number is a
disclosed amendment.
