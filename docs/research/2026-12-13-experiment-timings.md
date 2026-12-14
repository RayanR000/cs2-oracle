# Experiment and training timings (Phase 0 baseline, 2026-12-13)

Plan: `docs/plans/2026-12-13-faster-experiments.md`. Measured, nothing changed.

## Experiment read path (local M4 Air, fresh sparse clone, 380,385 outcome rows)
`quantile_width_read` stages, one process, OMP_NUM_THREADS=1:

| Stage | Seconds |
|---|---|
| DuckDB query | 0.35 |
| rows -> DataFrame | 0.35 |
| prepare() | 0.61 |
| freeze (LightGBM q10/q90 fits) | 2.64 |
| read_horizon h=3 | 0.55 |
| total wall | 7.0 |

The read scripts are NOT slow. Phase 1 suspects (load_frame, prepare) cost ~1 s. The real friction is the stale local clone / `OPS_DIR` patching (a fresh sparse clone took ~1 min) and the weeks-long outcome wait.

## Weekly full retrain (CI, run 47943263399, 2026-12-07, cached Optuna HP): TOTAL 770.7 s
| Component | Seconds | Share |
|---|---|---|
| conformal CV (8 folds) | 294 | 38% |
| ranking head | 239 | 31% |
| q50 ensemble | 109 | 14% |
| exceedance + anomaly classifiers | 42 | 5% |
| other (features, IO) | ~87 | 12% |

Per horizon: 7d is the heaviest (conformal CV 157 s, ranking head 87 s, q50 68 s); 30d ranking head 97 s.
Optuna was skipped (cached); a cold search (50 trials at 3d, 10-15 elsewhere) is not in this number.
Nightly predict-only is ~4 min.

## Ranking head check (2026-12-13, read-only, data commit 27f0cf3)
`scripts.ranking_transfer_report --horizon all` returns DATA_INTEGRITY_FAILURE at every horizon ("mixed config fingerprints: 82 distinct": the fingerprint hashes a per-night field, the same bug #157 fixed for the centre gate), so it can never reach a verdict. Its per-date numbers are usable. Served `rank_score` vs served q50, per-date Spearman IC against realised return:

| h | dates | IC rank | IC q50 | diff | rank better on |
|---|---|---|---|---|---|
| 3 | 82 | -0.171 | -0.114 | -0.057 | 34% |
| 7 | 78 | -0.029 | +0.011 | -0.040 | 36% |
| 14 | 71 | +0.020 | +0.069 | -0.049 | 44% |
| 30 | 55 | +0.099 | +0.119 | -0.019 | 47% |

The ranking head loses to the q50 centre at all four horizons (naive t -1.1 to -3.8; dates autocorrelated, so treat as exploratory). It is shadow-only (`rank_score` sidecar, never drives the band) and costs 239 s of the 771 s weekly retrain.
