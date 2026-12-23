# Served Coverage Honesty Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every daily `item_forecasts` row carries the measured trailing coverage and a volatility flag for its (horizon, tier), so the stated 80% is never shown without the measured number beside it.

**Architecture:** A pure, read-only module `backend/forecast_context.py` computes per (horizon, tier) context from resolved `forecast_outcomes`; `scripts/forecast_prices.py` annotates the built rows with it before writing. Five additive nullable columns. Failure of the annotation never fails the forecast run, and the predict path never reads the columns.

**Tech Stack:** Python 3.13, pandas, DuckDB via `db/ops_store.py`, pytest.

**Spec:** `docs/specs/2026-12-20-served-coverage-honesty-design.md` (approved 2026-12-20).

## Global Constraints

- Tiers by `current_price`: T1 [1,5), T2 [5,20), T3 [20,100), T4 [100,inf). Price < $1 -> no tier, all context fields null.
- Trailing coverage: pooled over the last 14 RESOLVED forecast dates of that (horizon, tier); null if < 7 dates or < 200 rows.
- Volatility ratio: median |ln(actual/current)| over the last 14 resolved dates / median over the 56 resolved dates before them; `vol_flag` true iff ratio >= 1.5. Constants fixed, never tuned.
- No lookahead: only outcomes with `target_date < forecast_date`.
- No change to bands, centre, conformal factors, training, or `CENTRE_CHAMPIONS`. The predict path must not read the new columns.
- New columns: `tier` VARCHAR, `measured_coverage_14d` DOUBLE (percent, 0-100), `coverage_n` BIGINT, `vol_ratio` DOUBLE, `vol_flag` BOOLEAN.
- Read outcomes through `db/ops_store.py`, never a raw glob. Run tests from `backend/` with `venv/bin/python -m pytest tests/<file> -q` (targeted only).
- No Claude attribution in commits.

## Review Focus

- First-ever date / empty outcomes store: all context null, run succeeds.
- Row with `current_price` < $1 or NaN: tier null, context null, not an error.
- Outcomes with null `in_interval` or non-positive `actual_price`/`current_price`: ignored, never crash `ln`.
- Zero or null baseline median in the vol ratio: ratio null, flag null (not true).
- Outcomes store unreadable (missing table, DuckDB error): warning logged, forecasts still written with null context.

---

### Task 1: Pure context functions

**Files:**
- Create: `backend/forecast_context.py`
- Test: `backend/tests/test_forecast_context.py`

**Interfaces:**
- Produces:
  - `TIER_EDGES = (1.0, 5.0, 20.0, 100.0)`; `def tier_of(price: float | None) -> str | None` (returns "T1".."T4"; None if price is None, NaN, or < 1).
  - `COVERAGE_WINDOW_DATES = 14`, `COVERAGE_MIN_DATES = 7`, `COVERAGE_MIN_ROWS = 200`, `VOL_BASE_DATES = 56`, `VOL_FLAG_RATIO = 1.5`.
  - `@dataclass(frozen=True) class Context: tier: str; measured_coverage_14d: float | None; coverage_n: int | None; vol_ratio: float | None; vol_flag: bool | None`
  - `def compute_context(outcomes: pd.DataFrame, forecast_date: date, horizon: int, tier: str) -> Context` where `outcomes` has columns `forecast_date, target_date, horizon_days, current_price, actual_price, in_interval`.

- [ ] **Step 1: Write failing tests** in `tests/test_forecast_context.py`: `test_tier_edges` (0.99->None, 1.0->T1, 4.99->T1, 5.0->T2, 20->T3, 100->T4, nan->None); `test_coverage_pooled_last_14_dates` (synthetic 20 resolved dates, 300+ rows, known hit rate -> `measured_coverage_14d == pytest.approx(expected)` and `coverage_n` equals rows in the last 14 dates); `test_no_lookahead` (an outcome with `target_date == forecast_date` is excluded: coverage unchanged when added); `test_refuses_under_7_dates_or_200_rows` (fields None, `tier` still set); `test_vol_ratio_and_flag` (last-14 moves 2x the prior 56 -> ratio ~2.0, flag True; equal moves -> ratio ~1.0, flag False); `test_zero_baseline_gives_null_flag`; `test_bad_rows_ignored` (null in_interval, actual_price <= 0, current_price <= 0 do not raise and do not count).
- [ ] **Step 2: Run** `venv/bin/python -m pytest tests/test_forecast_context.py -q`. Expected: FAIL (module missing).
- [ ] **Step 3: Implement** `forecast_context.py`. Filter outcomes to `horizon_days == horizon`, tier of `current_price` == tier, `target_date < forecast_date`; "resolved dates" = distinct `forecast_date` values of the filtered rows, sorted; coverage = `in_interval.mean()*100` over rows in the last 14 dates; vol uses the last 14 dates vs the 56 before them, median of `abs(log(actual/current))` over valid rows.
- [ ] **Step 4: Run** the same command. Expected: PASS.
- [ ] **Step 5: Commit** `git add backend/forecast_context.py backend/tests/test_forecast_context.py && git commit -m "Add forecast_context: tier, trailing coverage, volatility flag"`.

### Task 2: Load resolved outcomes and annotate rows

**Files:**
- Modify: `backend/forecast_context.py`
- Test: `backend/tests/test_forecast_context.py`

**Interfaces:**
- Consumes: Task 1 `compute_context`, `tier_of`.
- Produces:
  - `def load_outcomes(read=None) -> pd.DataFrame` (reads `forecast_outcomes` via `ops_store.reader(("forecast_outcomes",))`; columns as in Task 1; `pg_deleted` rows excluded; on any exception returns an empty frame with those columns and logs a warning).
  - `def annotate_rows(rows: list[dict], outcomes: pd.DataFrame) -> list[dict]` (returns the same dicts with the five new keys set; caches `compute_context` per (forecast_date, horizon, tier); never raises).

- [ ] **Step 1: Write failing tests:** `test_annotate_sets_all_five_keys`; `test_annotate_sub_dollar_row_is_all_null`; `test_annotate_empty_outcomes_all_null` (keys present, values None); `test_load_outcomes_failure_returns_empty` (pass a `read` that raises -> empty frame, no exception); `test_annotate_never_raises_on_bad_row` (row missing `current_price` key).
- [ ] **Step 2: Run** the file. Expected: FAIL.
- [ ] **Step 3: Implement** both functions; `annotate_rows` wraps per-row work in try/except, logging once per run.
- [ ] **Step 4: Run** the file. Expected: PASS.
- [ ] **Step 5: Commit** `git commit -am "forecast_context: load outcomes and annotate forecast rows"`.

### Task 3: Schema and wiring

**Files:**
- Modify: `backend/db/ops_partitions.py` (the `item_forecasts` Spec columns, after `band_multiplier`), `backend/scripts/forecast_prices.py` (`_write_forecasts`, right after `_build_forecast_rows` returns)
- Test: `backend/tests/test_forecast_context_wiring.py`

**Interfaces:**
- Consumes: Task 2 `load_outcomes`, `annotate_rows`.
- Produces: `item_forecasts` partitions with `tier, measured_coverage_14d, coverage_n, vol_ratio, vol_flag`; older partition files read back with NULL in those columns (the existing `_merge` already NULL-fills columns absent from a file).

- [ ] **Step 1: Write failing tests** (use the temp `OPS_DIR` from conftest and `tests/_rows.py`): `test_write_forecasts_stores_context_columns` (seed resolved outcomes >= 7 dates / 200 rows for one tier, call `_write_forecasts`, read `item_forecasts` back, assert the five columns hold the expected values); `test_old_partition_gains_null_columns` (seed a partition without the columns, upsert a new row, existing rows read back NULL); `test_annotation_failure_does_not_fail_run` (monkeypatch `forecast_context.load_outcomes` to raise, assert `_write_forecasts` still returns the row count and context columns are NULL); `test_predict_path_does_not_read_context_columns` (grep-style: `models/forecaster.py` source contains none of the five names).
- [ ] **Step 2: Run** `venv/bin/python -m pytest tests/test_forecast_context_wiring.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement:** add the five columns to the Spec dict with the types in Global Constraints; in `_write_forecasts`, after `forecast_rows = _build_forecast_rows(...)`, call `forecast_context.annotate_rows(forecast_rows, forecast_context.load_outcomes())` inside a try/except that logs a warning and leaves the rows unannotated. Check `db/parquet.py::append_table` accepts the extra keys for the single-file mirror; if it has its own schema, extend it the same way (test: mirror write succeeds).
- [ ] **Step 4: Run** the wiring test plus `tests/test_ops_partitions.py tests/test_forecast_context.py -q`. Expected: PASS.
- [ ] **Step 5: Commit** `git commit -am "Write served-coverage context columns on item_forecasts"`.

### Task 4: Record and verify on real data

**Files:**
- Create: `docs/changelog/2026-12-20-served-coverage-context.md`
- Modify: `docs/README.md` (index line only if the changelog is indexed there)

- [ ] **Step 1: Dry-run on real outcomes:** with the Dec-17 `forecast_outcomes` partitions in a temp `OPS_DIR`, run `annotate_rows` on a synthetic row per tier for forecast_date 2026-12-18, h=3. Expected: T3/T4 `vol_ratio` > 1 (realised moves rose Sep->Dec), `measured_coverage_14d` near 60-80, no exception. Record the printed numbers in the changelog.
- [ ] **Step 2: Write the changelog** (what, why, the numbers from Step 1, that nothing about bands changed, the five columns, the constants).
- [ ] **Step 3: Run** `venv/bin/python -m pytest tests/test_forecast_context.py tests/test_forecast_context_wiring.py tests/test_ops_partitions.py tests/test_experiment_log.py -q`. Expected: all pass.
- [ ] **Step 4: Commit** `git add docs/changelog/2026-12-20-served-coverage-context.md && git commit -m "Record served-coverage context change"`.
