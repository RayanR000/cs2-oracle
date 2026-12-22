# Stale-source guard in price voting — design

2026-12-21. Status: approved by the user 2026-12-21 (approach A, ship on a passing replay).

## Why

Frozen ask feeds vote in the median that is both the served price and the
scoring yardstick (`ItemForecaster._multi_source_voting_sql`, used by
training, prediction and `backtest/price_resolution.py::load_voted_prices`).

Measured 2026-12-21 on `cs2-oracle-data` origin/main, using the production
voting SQL (scratch script `prod_vote_check.py`, items >= $1, since 2026-10-01):

- `aggregator_youpin` upstream (`prices.csgotrader.app/latest/youpin.json`)
  was last modified 2026-09-02. Every item has repeated its price every day
  since then, and it still votes in 69% of item-days. Removing it moves the
  voted price by more than 1% on 51% of item-days and by more than 3% on 34%.
  The $1,041.67 Souvenir AUTOEXEC value behind #194 is this frozen quote.
- `aggregator_sync` was unchanged from about 07-20 to 11-16, and
  `aggregator_steam_spot` from about 08-17 to 11-16. `aggregator_csgotrader`
  was about 69% unchanged per day until mid-November, then about 18%.
- Share of item-days whose quote has been identical for 8 or more days
  (since 10-01): youpin 100%, sync 64%, csgotrader 37%, csfloat 25%,
  buff163 2.1%, csmoney 2.1%, skinport 1.4%.
- Weekly p75 of the daily absolute voted return:
  - Production: about 0.95% from September to mid-November, then 1.6-2.0%.
  - Without youpin, sync and csgotrader: 1.4-1.75% throughout.
  - So most of the "market-wide volatility regime from 11-22" (prereg
    #188, PR #190) is feeds coming back to life. The bands were trained
    and calibrated on damped prices.

**Goal:** the served price and the yardstick reflect live quotes only, so
coverage is calibrated against real moves.

**Non-goals:**
- New features.
- Event handling: the 12-17 collection-wide doubling was real, on every
  venue, and is out of scope.
- Changing #194's two-source guard.

**Anti-goals:**
- Rewriting already-scored outcomes.
- Choosing the threshold after seeing coverage.
- Hiding a coverage dip on the public site.

## Approaches considered

- **A. Per-(source, item) staleness guard in voting, then retrain (chosen
  2026-12-21).** It catches any feed that freezes, now or later, and needs
  no hard-coded list.
- B. Ship vol-widening (#190). This treats the symptom and leaves
  contaminated prices in training and scoring.
- C. Widen after collection-wide jumps. The events are real but rare.
  Revisit after A.

A hard-coded `youpin` exclusion was rejected as the main fix because sync,
csgotrader and csfloat freeze partially. It remains the fallback if the run
rule proves too costly.

## Design

1. **Rule.** Drop an ask ballot `(source, item, date)` when that source's
   price for that item has been identical for at least `STALE_RUN_DAYS`
   consecutive archive days, including `date`.
   - `STALE_RUN_DAYS = 8` is fixed before any coverage is computed. It is
     a week plus a day, where live venues sit at about 2%.
   - Applies before the sync stand-down and the >=3-source outlier mask,
     so a stale ballot never counts toward either.
   - Exempt `source IS NULL`, the pre-2026 single series, which already has
     frozen-run label voiding.
   - ~~If every ballot in a group is stale, the group drops out.~~
     **Amended 2026-12-21 during implementation:** a stale ballot is dropped
     only where its (item, date) keeps a live ballot. Dropping all-stale groups
     removed 5.9% of >=$1 item-days on the 2026-10..12 archive (items quoted
     only by csfloat, sync or youpin), which would have shrunk the served
     universe and made their forecasts unresolvable against the backtest's
     10% resolution gate. Those item-days vote exactly as before.
   - **Amended 2026-12-21 after the first replay (feed condition):** a run
     alone does not make a ballot stale. Its source must also be a dead feed
     that day: at least `FEED_FROZEN_SHARE = 0.99` of the source's items
     (among those with a previous observation within 7 days) repeat their
     quote. Dead feeds measured exactly 100% unchanged (youpin from 09-07,
     sync and steam_spot to 11-16); live feeds never above ~75% in a full
     week. Without it, a cheap item honestly flat at $0.03 on five live
     venues lost all five ballots to the run rule, and a lone wiggling
     outlier (Skinport $4.77) took the price. The replay is re-run on a new
     frozen config (`stale-source-guard-v2-2026-12-21`).
   - **Amended 2026-12-22 (all-stale groups drop out again):** under the feed
     condition, item-days priced only by dead feeds are 0.48% of >=$1
     item-days (22 items, all youpin/sync), not 5.9%. They now get no price,
     as the original design said, so a frozen quote such as youpin's $14,883
     for a $0.03 slab never prices an item. Re-run on
     `stale-source-guard-v3-2026-12-22`.
2. **Both voting paths.** Implement in the pandas reference
   (`_apply_multi_source_voting`) and in the SQL path
   (`_multi_source_voting_sql`), with parity and boundary tests in
   `tests/test_sql_voting.py`.
3. **Lookback.** The run needs `STALE_RUN_DAYS - 1` days before the first
   voted date. Every `load_voted_prices` caller and the training read must
   widen its raw read by that much and trim afterwards (training chunks by
   item over all dates, so it already has the history). Test the window
   edge.
4. **Cache.** Bump `VOTED_CACHE_VERSION`.
5. **Acceptance replay** (scripted, run once, both arms scored against
   guarded-voting actuals, because the clean price is the truth):
   - Walk-forward with `evaluate_forecaster` on the current voting versus
     guarded voting.
   - Report per (horizon, tier) coverage, interval score and MAE, with a
     date-block bootstrap.
   - Ship if the guarded arm's interval score is no worse at h=3 and h=7.
   - Report the coverage gap to 80% either way.
6. **Retrain.** Use the Monday full retrain, or dispatch `mode=full`, so the
   models and conformal calibration see de-frozen history.
7. **Record:**
   - `docs/changelog/2026-12-2x-stale-source-guard.md`.
   - An `experiment_log.csv` row.
   - A dated methodology note on the site's accuracy page. Outcomes scored
     before the switch keep their stored prices and are labelled as the old
     method. Do not rewrite them.

## Open: preregistered reads in flight

Changing voting changes the inputs of two reads whose windows are open:

- **#188 market-vol widening** (window from 12-18, reads about 01-12 and
  01-16). Its premise is mostly the artifact.
- **#163/#165 cross-market gap** (reads about 12-30 and 01-06). Its feature
  comes from supply files, but the served mid and the scored actuals would
  change mid-window.

**Decided 2026-12-21 (user):** go live as soon as the acceptance replay
passes; do not wait for 01-16.

- #188 gets a disclosed amendment marking it void by design change.
- #163/#165 get a disclosed amendment naming the switch date. Window dates
  resolved after the switch are scored on guarded voting.

## Left to the builder

- SQL shape for the run length (window over `lag` and a group counter).
- Where the lookback widening lives.
- Test fixtures.
