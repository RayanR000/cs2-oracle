# Handoff 2026-12-23 (late): CSFloat cents fix, replay FAILED

**Outcome:** scored once, **FAIL** (h=3 1.006 PASS, h=7 1.018 FAIL, h=14 1.023 FAIL, h=30
0.996 PASS). Recorded in `docs/changelog/2026-12-23-csfloat-cents-replay-fail.md` and
`experiment_log.csv`. `CSFLOAT_CENTS_FIX` is now opt-in (off by default), so merging changes
nothing in production and needs no retrain. Any amendment is a new preregistration.

Adds to `docs/HANDOFF_2026-12-23.md` (#203), which is still the main handoff. This covers only
the training-data audit and the fix that came out of it.

## What happened

1. **Audit, #204 (open, docs plus a read-only script).** Preregistered, verdict **material**: flip-flop
   prices touch 1.07% (h=14) and 1.81% (h=30) of training target windows. Root cause:
   `csmarketapi_csfloat` is quoted in **cents through 2025-09-08** (91× the backfill series,
   about 516k rows on 930 items). Through `_flag_corrupt_items` it pushed **750 of 1,443** items
   above $1 out of training. Every model since the 2026-09-20 import trained on about 700 items.
2. **Fix, branch `fix/csfloat-cents` (pushed, no PR yet).**
   - `ffde5e2`: `db/archive.py::prices_relation` divides CSFloat `mean_price` by 100 for
     `day <= 2025-09-08`. `CSFLOAT_CENTS_FIX=0` is for the replay control only. Voted cache v14,
     with the flag in the key. Tests: `tests/test_csfloat_cents.py`, plus 422 passing across 26
     related files. The full suite was not run (it trains models).
   - `d04c8ee`: the replay instrument reads its ship bar from the config (`ship_ratio_max`).
   - `ef65013`: preregistration, frozen before the run:
     `docs/research/2026-12-23-csfloat-cents-replay-preregistration.md` and
     `docs/research/artifacts/csfloat-cents-2026-12-23/config.json`. The bar is a fixed/control
     interval-score ratio **≤ 1.01 at each of h=3/7/14/30** (non-inferiority).

## Replay state (one run; do not restart a finished leg)

Worktree `../wt-csfloat-cents`. Data is `cs2-oracle-data@d82052f`, extracted into its
`price-archive/`. Run artifacts are in `replay-run/` (untracked).

| leg | state |
|---|---|
| train control | **done**. Corrupt filter flagged 753 items, feature matrix 664,568 rows |
| train fixed (`guarded`) | **done**. Corrupt filter flagged **100** items, feature matrix 1,210,329 rows |
| serve control | **done**, 13/13 anchors, `replay-run/served/served_control.parquet` |
| serve fixed | **done**, 13/13 anchors, `replay-run/served/served_guarded.parquet` |
| score | **done, FAIL**: `result.json` next to the config. Do not rerun |

All legs are done. **Don't rerun any of them.** The commands are kept for the record. From `wt-csfloat-cents/backend`:

```
W=$(cd .. && pwd); export REPLAY_CONFIG=$W/docs/research/artifacts/csfloat-cents-2026-12-23/config.json
PY=$W/../cs2-oracle/backend/venv/bin/python
$PY -m scripts.stale_guard_replay serve control $W/replay-run/model_control $W/replay-run/served
$PY -m scripts.stale_guard_replay serve guarded $W/replay-run/model_guarded $W/replay-run/served
$PY -m scripts.stale_guard_replay score $W/replay-run/served          # writes result.json next to the config
```

Each anchor takes about 1.5 minutes, so about 20 minutes per arm.

## Disclose with the result

- **The 1.2M training budget now binds in the fixed arm.** About 1.42M rows pass the filters, the
  matrix is 1.21M, so `_stratified_item_subsample` runs (seed variance, sd 1.5-3.1pp on
  classifier accuracy per the `training-budget` rule). The preregistration did not foresee this.
  Report it, and treat raising `TRAIN_FEATURE_ROWS` as a separate, later decision. Do not change
  it inside this replay.
- 100 items are still flagged corrupt after the fix. That is unexplained and worth one look later.
- The catalyst instrument's ±7 jumps (#202) are probably mostly this bug, but ×100 is ±4.6 in
  log terms, so that is not confirmed.

## After the score

- **PASS:** write `docs/changelog/2026-12-23-csfloat-cents-fix.md`, add a row to
  `experiment_log.csv`, open the PR, and the user merges. The fix only reaches production with a
  `mode=full` retrain: dispatch `price-forecast.yml` with `mode=full` after the merge (it needs
  `FORCE_RETRAIN=1`, which `full` sets).
- **FAIL:** record it. The cents finding stands either way. The next step is a disclosed
  amendment (for example, drop the rows instead of converting them), not a rerun.

Cleanup when done: `git worktree remove ../wt-csfloat-cents` (delete it by name only).
