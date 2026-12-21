# Served coverage context on item_forecasts (2026-12-20)

Spec `docs/specs/2026-12-20-served-coverage-honesty-design.md`, plan `docs/plans/2026-12-20-served-coverage-honesty.md`.

## What changed
Each daily `item_forecasts` row now carries five nullable columns, filled by `backend/forecast_context.py`
from resolved `forecast_outcomes` (target_date < forecast_date, price >= $1):

| column | meaning |
|---|---|
| `tier` | T1 [1,5) / T2 [5,20) / T3 [20,100) / T4 [100,inf) by `current_price` |
| `measured_coverage_14d` | % of this (horizon, tier)'s recent served ranges that held, last 14 resolved dates; NULL under 7 dates or 200 rows |
| `coverage_n` | rows behind that number |
| `vol_ratio` | median abs log move, last 14 resolved dates / the 56 before |
| `vol_flag` | `vol_ratio >= 1.5` |

Wiring: `_write_forecasts` annotates rows before writing. Any failure logs a warning and leaves the columns NULL; the
forecast run is never failed by this. The predict path does not read the columns (pinned by a test).

## What did NOT change
Bands, centres, conformal factors, training, flags. This is disclosure, not an accuracy gain. Constants (14/56 dates,
1.5, 7 dates / 200 rows) were fixed in the spec before any scoring.

## Why
Measured h=3 coverage against the 80% target fell Sep->Dec in every tier while realised moves rose 1.4-4.5x and
band half-widths stayed flat (see `docs/research/2026-12-20-*-preregistration.md`). The ACI-per-tier and regime-scaled
replays did not pass their preregistered bars, so the honest fix is to show the measured number beside the claim.

## Real-data dry run (forecast_date 2026-12-18, outcomes Sep-Dec, 314,379 rows, 0.5s load)
h=3: T1 72.9% (n 8,932, ratio 1.07), T2 74.9% (2,859, 1.28), T3 87.3% (1,159, 1.36), T4 77.0% (483, **1.81, flagged**).
h=7: T1 70.9%, T2 71.9%, T3 81.7%, T4 coverage NULL (<200 rows) with ratio 1.22. Sub-$1 rows: all NULL.
These use only outcomes resolved before 12-18, so they do not yet include the two weakest post-#185 days.

## Known limits
Measured coverage lags by the horizon (outcomes resolve h days later). The flag says volatility rose, not that a
particular band is wrong. Not a substitute for the forward test due ~2027-01-09
(`docs/research/2026-12-20-tier-windowed-conformal-h3-forward-preregistration.md`).

## Review fixes (independent review, same day)
- Outcomes now drop the dates `backtest/scoring.py::EXCLUDED_FORECAST_DATES` excludes, so the disclosed coverage is on the
  scored cohort.
- A failed outcome load now skips annotation (rows are written without the five keys) instead of writing NULLs. A same-day
  redispatch therefore keeps the context its first run stored. Tests: `test_load_outcomes_drops_excluded_forecast_dates`,
  `test_load_outcomes_failure_returns_none`, `test_failed_load_on_redispatch_keeps_earlier_context` (all RED before the fix).

## Deferred minors
- The 120-day lookback is anchored on the table's latest forecast date, not the row's, so a `FORECAST_DATE_OVERRIDE` far in the past gets short/NULL context.
- The single-file mirror (`db/parquet.py`) may infer `coverage_n` as DOUBLE and `vol_flag` as INTEGER when early batches are all NULL. No error, no
  row loss; the partitions cast to the SPECS types and nothing reads those mirror columns.
- `vol_ratio` is on the served quote (`current_price`), not the resolver's `base_price`; consistent internally, not the scoring basis.
