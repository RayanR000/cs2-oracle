# Ranking head switched off (2026-12-13)

`RANKING_HEAD=1` is removed from `price-forecast.yml`. The LambdaRank sidecar (`rank_score`,
shadow candidates `lambdarank_v1`) loses to the served q50 centre at every horizon.

Served `rank_score` vs served q50, per-date Spearman IC against realised return (data commit 27f0cf3,
forecast dates 2026-09-20 onward, `ranking_transfer_report` per-date table):

| h | dates | IC rank | IC q50 | diff | rank better on |
|---|---|---|---|---|---|
| 3 | 82 | -0.171 | -0.114 | -0.057 | 34% |
| 7 | 78 | -0.029 | +0.011 | -0.040 | 36% |
| 14 | 71 | +0.020 | +0.069 | -0.049 | 44% |
| 30 | 55 | +0.099 | +0.119 | -0.019 | 47% |

Exploratory: dates are autocorrelated, so the naive t (-1.1 to -3.8) overstates. The direction is
the same at all four horizons. The report itself returns DATA_INTEGRITY_FAILURE ("82 distinct
config fingerprints", the same per-night fingerprint bug #157 fixed for the centre gate), so it
never produced a verdict; it is left as is, the step is `continue-on-error`.

## Effect
- The head cost 239 s of the 771 s weekly retrain (31%; `docs/research/2026-12-13-experiment-timings.md`).
- Never drove the band or the centre, so served intervals and centres are unchanged. `rank_score`
  becomes null and ranking shadow candidates stop being written (the transfer report goes
  INSUFFICIENT_EVIDENCE as old dates age out; it was already unable to pass).
- `save_models` now deletes `rank_{h}d.txt` for any horizon not trained that run, so the restored
  model cache cannot keep serving a stale head. Takes effect at the next full retrain (Monday).
- The `RANKING_HEAD` code path stays (flag unset = off); only the workflow setting is removed.
