# Weekly retrain skipped when Monday's run started late

`price-forecast.yml` chose `mode=full` with `date +%u = 1`, read when the job ran. On
2026-12-21 and 2026-12-28 Monday evening's chain started on Tuesday (UTC), so both runs were
predict-only and nothing else retrains in that mode.

Scheduled runs now ask `scripts/forecast_run_mode.py`, after the model cache is restored:
`full` if there are no boosters or `trained_at` is before this Monday 00:00 UTC, else
`predict-only`. Dispatched runs keep their chosen mode.

Behaviour changes:

- An empty or evicted model cache now retrains instead of failing `Verify models are present`.
- A retrain that fails before writing `meta.json` is retried on every later run that week,
  and those runs serve no forecasts until it succeeds.
