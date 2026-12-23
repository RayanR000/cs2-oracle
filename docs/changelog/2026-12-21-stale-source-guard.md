# Frozen ask feeds stop voting in the price (stale-source guard)

2026-12-21. Spec: `docs/specs/2026-12-21-stale-source-guard-design.md`.
Replay: `docs/research/artifacts/stale-source-guard-v3-2026-12-22/` (config
frozen before the run in `e4a3c8c`). It supersedes `...-v2-2026-12-21/` (all-stale
item-days still voting) and `...-2026-12-21/` (the per-item rule before the
feed condition).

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

- A ballot is stale when both hold (`models/item_parser.py`:
  `stale_ballot_mask`, `drop_stale_ballots`):
  - **its run:** that source's quote for that item has been identical for
    `STALE_RUN_DAYS = 8` consecutive observations, none more than 7 days apart
    (a gap over `STALE_RUN_GAP_BREAK_DAYS = 7`, as in `models/staleness.py`,
    restarts the run);
  - **its feed:** at least `FEED_FROZEN_SHARE = 0.99` of that source's items
    (among those with a previous observation within 7 days) repeat their quote
    that day. Dead feeds measured exactly 100% unchanged in every week (youpin
    from 09-07, sync and steam_spot to 11-16); live feeds never above ~75% in a
    full week.
  - Stale ballots are dropped wherever the (item, date) keeps a live ballot.
  - The rule runs in both voting paths, held equal by `tests/test_sql_voting.py`.
  - `source IS NULL` is exempt.
- **Item-days priced only by dead feeds get no price.** Under the first,
  per-item rule that would have removed 5.9% of >=$1 item-days, so such groups
  kept voting for a while. Under the feed condition it is 0.48% (387 of 80,876
  item-days over 10-01..12-20, 22 items, all youpin and/or sync, 79 of them at
  >= $100), so they drop out: a frozen quote such as youpin's $14,883 for a
  $0.03 slab never prices an item. The scoring tests' archives (one flat
  source) now run with the guard off, since they look exactly like a dead feed.
- **Amended after the first replay (the feed condition):** the run alone was
  the first rule, and it was wrong for cheap items. A sticker honestly flat at
  $0.03 on five live venues lost all five ballots to it, and a lone wiggling
  outlier (Skinport $4.77) took the price. Voted prices over 2026-10-01..12-20
  (production SQL path, 480,508 item-days, 82,994 at >= $1), against no guard:

  | | run only (first rule) | run + feed (shipped) |
  |---|---|---|
  | >= $1 item-days moved > 1% | 53,370 | 50,943 |
  | moved > 3x | 1,070 | 163 |
  | moved > 10x | 890 | 22 |
  | items under $0.20 pushed to >= $1 | 821 item-days (66 items) | 0 |

  Of the 163 moves over 3x that remain, 125 lower a price (mostly frozen
  absurd quotes removed, e.g. `Sticker Slab | Sand Dune Baja Tour` $7,441 ->
  $0.03). The rest are thin sticker slabs where venues genuinely disagree.
- Readers widen their raw window by (8 - 1) x 7 = 49 days so the run is
  exact at the first voted date even for a feed with gaps: the training read
  and `load_voted_prices`, which the backtest and the paper trader use. On the
  real archive this gives 0 item-days that differ from a full-history vote.
- `STALE_RUN_DAYS=0` turns the guard off.
- `VOTED_CACHE_VERSION` is now 13 (14 if #194 merges first), and the guard's
  settings are in the cache key.

## Acceptance replay (run once per rule, preregistered bar)

Setup:

- Both arms were trained at `REPLAY_ANCHOR=2026-11-01` with production flags
  and identical cached hyperparameters.
- Both arms served 13 anchors, every 3rd day from 11-02 to 12-08.
- Both were scored against **guarded** outcomes, on items >= $1 served by both
  arms.
- The bar: interval-score ratio (guarded/control) <= 1.00 at both h=3 and h=7.

| h | n/arm | coverage control -> guarded | interval score ratio [95% block CI] |
|---|---|---|---|
| 3 | 12,635 | 70.7% -> **81.2%** | **0.643** [0.437, 0.845] |
| 7 | 10,199 | 83.5% -> 86.4% | **0.956** [0.921, 0.981] |

**Verdict: PASS at both horizons.**

**Read the h=3 point estimate with care.** One row dominates it: the control
arm's `Sticker Slab | Quality Control (Holo)` on 12-08 (quoted $31.64, resolved
$122.86) carries an interval score of 1,204, about a fifth of the control arm's
h=3 total. Without the 0.1% of rows with the largest arm difference the ratio
is **0.790**; the median row's ratio is **0.966**. h=7 is not affected. The
earlier rules' replays passed by similar margins (v2 0.775 / 0.956, first rule
0.757 / 0.947); they are kept in the superseded artifact directories.

### Secondary read: the old yardstick (declared before the run)

The bar scores both arms on guarded prices, which the control model never saw.
So both arms were also scored on **control-voted** outcomes
(`result_control_yardstick.json`):

| h | coverage control -> guarded | interval score ratio [95% block CI] |
|---|---|---|
| 3 | 81.9% -> 75.3% | 1.336 [1.050, 1.632] |
| 7 | 87.5% -> 86.5% | 1.028 [0.985, 1.054] |

The h=3 figure here is also inflated by sticker slabs, e.g. `Pungent Comms`
resolving at a $13.10 control-voted quote against a $1.24 guarded price; the
median row's ratio is 1.005.

Each model wins on the price basis it was trained on. Most of the bar's gain
is the yardstick changing, not better forecasting. **This is a data
correctness fix, not a skill gain.** The case for it is that a quote frozen
since 09-02 is not a market price. Served quotes, training and scoring should
all use real prices, and on real prices the retrained model meets the 80%
target while the current one sits near 70%. The site note frames it that way
and claims no accuracy gain.

**Verdict: ship, with a retrain at merge (below).**

- At h=3 coverage reaches 80-87% in every tier; interval-score ratio 0.81 /
  0.69 / 0.25 / 0.90 for T1-T4 (T3 is the one-row effect above).
- At h=7 the guarded band over-covers (86.3% against 80%). Recalibration
  after the live retrain should narrow it. That is a calibration level, not a
  reason to hold the fix.

**Disclosures:**

- Relative MAE is now interpretable: the $100+ rows that resolved to near-zero
  prices (T4 relative MAE about 1,027 under the earlier rules) are gone, T4 is
  0.272 -> 0.250 at h=3. It falls in every tier at both horizons (pooled h=3
  0.082 -> 0.065, h=7 0.060 -> 0.053).
- Newly listed sticker slabs dominate what remains of the tail at both
  yardsticks: thin items whose venues disagree by multiples.
- This is one training anchor and a 5-week test window. The live read is the
  site's coverage after the first full retrain.
- The rule was changed after its first replay, which is a forking path. The
  change was driven by a correctness defect found in the voted prices, not by
  the replay's scores (which passed under both rules), and the second replay
  ran on a config frozen before it.
- The yardstick moves at the switch. Outcomes stored before it keep their
  prices and are not rewritten.

## Merge step

Dispatch `price-forecast.yml` with `mode=full` immediately after merge.
Until then the served model was trained on the old prices and is scored on
the new ones, which is the 70% column above.

Before merge, a Model Diagnostics dispatch is worth running to check the
training read's memory on CI. Locally the production read measured 34 s
without the guard vs 35 s with it (max RSS 7.3 GB vs 6.5 GB).

## Consequences for open reads

- #188 market-vol widening: **void by design change.** See its amendment.
- #163/#165 cross-market gap: disclosed amendment naming the switch.
