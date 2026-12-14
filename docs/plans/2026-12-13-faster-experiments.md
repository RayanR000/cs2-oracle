# Faster training and experiments (2026-12-13)

Status: done as far as it can go for free. Measured numbers: `docs/research/2026-12-13-experiment-timings.md`.

## Goal
Shorten training and experiment turnaround without changing any served output or frozen prereg instrument.

## What the measurements showed (my first guesses were wrong)
- Experiment reads (`quantile_width_read`, 380k rows) take ~7 s end to end. `load_frame` + `prepare` cost ~1 s, so a cached-panel harness and `prepare()` vectorisation are not worth building. The real friction was a stale local data clone: now `backend/scripts/fetch_ops.sh`.
- The weekly retrain was 771 s (CI, cached HPs): conformal CV 294 s, ranking head 239 s, q50 ensemble 109 s, classifiers 42 s.

## Done
1. Ranking head switched off (PR #176): it lost to q50 at all four horizons and never drove the band. Saves ~239 s (31%) of the retrain, ~530 s expected.
2. `fetch_ops.sh`: one-command fresh sparse clone of the ops partitions.

## Evaluated and not done
- Parallel CV folds: each fold's LightGBM fit already uses `n_jobs=-1` on a 4-core runner, so process-level parallelism adds little. Folds are end-anchored (`_compute_cv_splits`), so they move every run and cannot be cached across weeks.
- `CV_STEP_DAYS` 150 -> 200, lower `CV_MAX_TRAIN_ROWS` or fewer boost rounds: change `q_hat` and the band; need a coverage-vs-main gate; ~70 s/week. Skipped.
- Larger CI runner: would help (LightGBM scales with cores) but costs money. Skipped, must be free.
- 4060 GPU: Windows box, not reachable from here; ~100k-row folds gain little from CUDA. Build only if a model (e.g. a bigger NN) needs it.

## Open levers if the goal returns
Cold Optuna search time (50 trials at 3d) was not measured; the ranking-head-free retrain should be re-timed on Monday's run to confirm ~530 s.
