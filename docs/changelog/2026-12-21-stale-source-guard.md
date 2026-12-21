# Frozen ask feeds stop voting in the price (stale-source guard)

2026-12-21. Spec: `docs/specs/2026-12-21-stale-source-guard-design.md`.
Replay: `docs/research/artifacts/stale-source-guard-2026-12-21/` (config frozen
before the run in `be9e0fa`; result `result.json`).

## What was wrong

The voted price is the served quote, the training series and the scoring
yardstick. Frozen feeds had been voting in it for months:

- `aggregator_youpin`'s upstream file (`prices.csgotrader.app/latest/youpin.json`)
  was last modified **2026-09-02**. Since then it has repeated every item's
  price every day, and it still voted in about 69% of item-days.
  - Removing it moves the production-voted price by more than 1% on 51% of
    >=$1 item-days since 10-01, and by more than 3% on 34%.
  - #194's $1,041.67 Souvenir AUTOEXEC quote is this frozen value.
- `aggregator_sync` was unchanged from about 07-20 to 11-16, and
  `aggregator_steam_spot` from its start to 11-16. `aggregator_csgotrader` was
  about 69% unchanged per day until mid-November.
- Weekly p75 daily |return| of the production vote was about 0.95%
  (Sept to mid-Nov), then 1.6-2.0%. Without youpin, sync and csgotrader it is
  1.4-1.75% throughout. So most of the "market-wide volatility regime from
  11-22" (#188, #190) was these feeds unfreezing, not the market.

## The change

- A ballot is stale once that source's quote for that item has been identical
  for `STALE_RUN_DAYS = 8` consecutive observations (`models/item_parser.py`:
  `stale_ballot_mask`, `drop_stale_ballots`).
  - Stale ballots are dropped wherever the (item, date) keeps a live ballot.
  - The rule runs in both voting paths, held equal by `tests/test_sql_voting.py`.
  - `source IS NULL` is exempt.
- **Amended during implementation:** a group whose ballots are all stale keeps
  voting as before. Dropping it removed 5.9% of >=$1 item-days (items quoted
  only by csfloat, sync or youpin), which would have shrunk the served
  universe and pushed their forecasts past the backtest's 10% resolution gate.
  Those item-days still carry a flat or frozen price, as they did before.
- Readers widen their raw window by 7 days so the run is computed at the first
  voted date: the training read and `load_voted_prices`, which the backtest
  and the paper trader use.
- `VOTED_CACHE_VERSION` is now 13 (14 if #194 merges first), and the guard's
  value is in the cache key.

## Acceptance replay (run once, preregistered bar)

Setup:

- Both arms were trained at `REPLAY_ANCHOR=2026-11-01` with production flags
  and identical cached hyperparameters.
- Both arms served 13 anchors, every 3rd day from 11-02 to 12-08.
- Both were scored against **guarded** outcomes, on items >= $1 served by both
  arms.
- The bar: interval-score ratio (guarded/control) <= 1.00 at both h=3 and h=7.

| h | n/arm | coverage control -> guarded | interval score ratio [95% block CI] |
|---|---|---|---|
| 3 | 12,697 | 69.9% -> **80.8%** | **0.757** [0.700, 0.840] |
| 7 | 10,187 | 83.5% -> 86.8% | **0.947** [0.899, 0.982] |

**Verdict: PASS at both horizons. Ship.**

- At h=3 every tier improves: interval-score ratio 0.74 / 0.72 / 0.88 / 0.89
  for T1-T4, with coverage 80-86%.
- At h=7 the guarded band over-covers (86.8% against 80%). Recalibration
  after the live retrain should narrow it. That is a calibration level, not a
  reason to hold the fix.

**Disclosures:**

- The pooled relative MAE is not interpretable. A few $100+ rows resolve to
  near-zero prices in both arms (T4 relative MAE about 1,060 in both), which
  dominates the mean. By tier, relative MAE falls at h=3 (T1 0.737,
  T2 0.926, T3 0.799) and at h=7 (0.86-0.89). The bar uses interval score
  over the served quote, which those rows do not dominate.
- This is one training anchor and a 5-week test window. The live read is the
  site's coverage after the first full retrain.
- The yardstick moves at the switch. Outcomes stored before it keep their
  prices and are not rewritten.

## Consequences for open reads

- #188 market-vol widening: **void by design change.** See its amendment.
- #163/#165 cross-market gap: disclosed amendment naming the switch.
