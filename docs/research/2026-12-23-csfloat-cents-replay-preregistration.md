# Preregistration: CSFloat cents fix, two-arm replay (frozen 2026-12-23, before any run)

Config: `docs/research/artifacts/csfloat-cents-2026-12-23/config.json`. Audit that motivated it:
`docs/changelog/2026-12-23-training-data-audit.md` (#204).

## Change under test

`db/archive.py::prices_relation` divides `csmarketapi_csfloat` `mean_price` by 100 for
`day <= 2025-09-08`. `CSFLOAT_CENTS_FIX=0` disables it and exists for this control arm only.
`VOTED_CACHE_VERSION` 13 → 14, with the flag in the key.

## Design

The `scripts/stale_guard_replay.py` instrument (#195), pointed here with `REPLAY_CONFIG`:

- **Train.** Each arm trains once at `REPLAY_ANCHOR=2026-11-01`, all four horizons, with
  production's env and the stale guard on, from the same seed artifact (identical tuned params).
- **Serve.** Each arm serves 13 anchors, 11-02..12-08 every 3 days.
- **Score.** Both arms are scored against outcomes voted with the fix. Nov-Dec 2026 outcomes
  never touch a pre-2025-09-09 row, so the yardstick is the same either way.

Serving inputs at these anchors reach back about 365 days, so they also never read a cents row.
**The arms differ through training only**: the training prices, and with them which items the
corrupt-item filter drops. Each arm's training log reports its item count.

## Ship bar

Ship if the mean interval-score ratio, fixed over control (all tiers, ≥ $1, paired rows), is
**≤ 1.01 at each of h=3, 7, 14 and 30** (point estimate).

This is a non-inferiority bar. #195 used ≤ 1.00 at two horizons, and both are data-correctness
fixes. Here the control trains on prices known to be wrong by 100×, so the fix needs to show it
does no harm, not that it adds skill. Requiring ≤ 1.00 at four horizons would fail a neutral
change on noise most of the time.

Reported either way: the 95% moving-block CI, the rel-MAE ratio, coverage per arm, and per-tier
cells. The h=30 block covers all 7 scoreable anchors, so its CI is not informative.

If it fails, the fix does not ship as is. Either way the finding stands: the archive holds cents.
The next step would be a disclosed amendment, for example dropping the rows instead of
converting them. It would not be a rerun.

## Run discipline

Run once. Fixing a bug that crashes a leg before any number exists is allowed and disclosed.
Data: `cs2-oracle-data` origin/main `d82052f`, extracted into the replay worktree's
`price-archive/`.
