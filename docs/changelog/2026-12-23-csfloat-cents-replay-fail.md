# CSFloat cents fix: the preregistered replay failed (not shipped)

2026-12-23. The preregistration was frozen before the run in `ef65013`:
`docs/research/2026-12-23-csfloat-cents-replay-preregistration.md`.
Config and result: `docs/research/artifacts/csfloat-cents-2026-12-23/`
(`config.json`, `result.json`). Audit that found the bug: #204,
`docs/changelog/2026-12-23-training-data-audit.md`.

## The finding stands

`csmarketapi_csfloat` is quoted in cents for every day through 2025-09-08. Through
`_flag_corrupt_items`, those rows pushed 753 of the 1,453 items ≥ $1 out of training
in this replay's control arm. This replay does not change that finding.

## What was tested

Prices were converted on read in `db/archive.py::prices_relation`. Each arm was trained
once at anchor 2026-11-01, then served at 13 anchors (11-02..12-08, every 3 days), with
data `cs2-oracle-data@d82052f`. The two arms differ only in training: the serving inputs
at these anchors never read a cents row.

| | control (raw) | fixed (converted) |
|---|---|---|
| items flagged corrupt | 753 | 100 |
| items trained on | 700 | 1,121 (of 1,328: the 1.2M row budget subsampled) |
| feature rows | 664,568 | 1,210,329 |
| h=3 climatology scale, median | 9.15 | 13.51 |

## Result

The bar was a fixed/control interval-score ratio ≤ 1.01 at each horizon (point
estimate, all tiers, ≥ $1, paired rows). A 95% moving-block CI was reported but was not
part of the bar.

| h | IS ratio | 95% CI | verdict | coverage control → fixed | rel-MAE ratio |
|---|---|---|---|---|---|
| 3 | 1.006 | [1.001, 1.012] | PASS | 82.9% → 82.1% | 1.000 |
| 7 | 1.018 | [0.999, 1.040] | **FAIL** | 86.1% → 83.5% | 1.022 |
| 14 | 1.023 | [1.006, 1.064] | **FAIL** | 80.3% → 77.3% | 1.016 |
| 30 | 0.996 | [0.994, 1.000] | PASS | 87.9% → 85.6% | 1.000 |

**Verdict: FAIL, not shipped.** n = 12,716 paired rows at h=3, 10,222 at h=7 and h=14,
and 6,422 at h=30 (8 anchors).

- Coverage fell 1-3pp at every horizon, including the two that passed. Rel MAE is the
  same at h=3 and h=30, where the served centre does not depend on this model's GBM
  (h=30 is last price since #200). At h=7 and h=14 the GBM centre is 1.6-2.2% worse.
- Per tier, h=7 T2 (1.062) and h=14 T2 (1.047) are the worst cells. T4 improves, but
  it has only 26 rows at h=7 and h=14.
- Not foreseen by the preregistration: in the fixed arm the 1.2M training budget
  binds, and `_stratified_item_subsample` dropped 207 of 1,328 items. Per the
  `training-budget` rule, that subsample adds seed variance. The arms therefore differ
  in item count and in the sampling draw.

## Reading (post hoc, not tested)

The ~420 items the fix restores have wider climatology scales (median 9.1 → 13.5 at
h=3), so they are noisier than the items the control kept. Training and calibrating
on them makes the model worse on the items it is scored on. This replay cannot tell
that apart from the subsample.

## Where the code is

Nothing was merged to the live price reader. The conversion, the `CSFLOAT_CENTS_FIX` flag, the voted-cache
v14 key, the config-driven ship bar and their tests are on the branch `research/csfloat-cents-code`
(`3179a4f`), so an amendment can reuse them. Production reads the raw rows, as before.
A flag for a failed fix was left out of `main` on purpose: env flags cannot be removed without a retrain.
To reproduce the replay, use that branch; `main` has neither the flag nor `ship_ratio_max`.

## Next (each needs its own decision)

- A disclosed amendment, for example dropping the pre-2025-09-09 CSFloat rows instead
  of converting them, or the fix with a separate decision on `TRAIN_FEATURE_ROWS`. Each
  would need a new preregistration and a new replay, not a rerun of this one.
- 100 items are still flagged corrupt after the fix, for reasons not yet known.
