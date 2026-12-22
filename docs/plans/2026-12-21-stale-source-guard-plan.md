# Stale-Source Guard Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Stop frozen ask feeds from voting in the price median, prove the
change with a replay, and ship it with disclosed amendments.

**Architecture:** A per-(source, item) run-length rule drops a ballot once its
price has been identical for `STALE_RUN_DAYS` consecutive observations. It
lives in both voting paths (pandas reference and DuckDB SQL), which every
reader already shares: training, prediction, outcome resolution and the paper
trader. Readers widen their raw window so the run is computable at the first
voted date.

**Tech Stack:** Python 3.13 locally (3.11 in CI), pandas, DuckDB, LightGBM,
pytest. Run everything from `backend/` with `venv/bin/python`.

**Spec:** `docs/specs/2026-12-21-stale-source-guard-design.md`

## Global Constraints

- `STALE_RUN_DAYS = 8`, fixed before any coverage is computed. The env
  override `STALE_RUN_DAYS` exists for the replay control arm only;
  `0` disables the guard.
- The guard runs before the sync stand-down, the >=3-source outlier mask and
  #194's two-source guard. A stale ballot never counts toward any of them.
- `source IS NULL` rows are exempt.
- Never rewrite stored `forecast_outcomes` rows.
- Bump `VOTED_CACHE_VERSION`. Main has 12; if #194 has merged, it has 13, so
  rebase and use 14. The guard's value goes into the voted cache key.
- No env feature flag is removed.
- Commit in groups, one commit per task. No Claude attribution.
- Run tests as their own step before each commit.

## Review Focus

1. **Duplicate same-source rows on one day.** A day counts toward a run only
   when the source has exactly one distinct price that day and it equals the
   previous observed day's single price. Two differing prices on one day
   reset the run.
2. **Gaps.** A source missing for some days does not reset the run, because
   the run counts that source's consecutive observations, not calendar days.
   A quote that reappears unchanged after a gap keeps counting.
3. **Window edge.** A reader whose window starts mid-run must vote the same
   as a reader that saw the whole history. This is why the readers widen
   their raw window.
4. **Every ballot in a group is stale.** The group drops out and produces no
   row, matching the all-excluded case.
5. **A frozen quote unfreezes.** Once the price changes, the run resets and
   the ballot votes again from that day.

---

### Task 1: Run-length guard in the pandas reference

**Files:**
- Modify: `backend/models/item_parser.py`: add the constant next to
  `MIN_ASKS_TO_DROP_SYNC` (line 122).
- Modify: `backend/models/forecaster.py`: in `_apply_multi_source_voting`,
  after the excluded-source drop (around line 2128) and before the
  conditional sync stand-down.
- Test: `backend/tests/test_stale_source_guard.py` (new).

**Interfaces:**
- Produces:
  - `STALE_RUN_DAYS: int = 8` in `models/item_parser.py`.
  - `stale_run_days_setting() -> int` in `models/item_parser.py`, which
    returns `int(os.environ.get("STALE_RUN_DAYS", STALE_RUN_DAYS))`.
  - `drop_stale_ballots(df: pd.DataFrame, run_days: int) -> pd.DataFrame` in
    `models/item_parser.py`. The input has the columns `item_id, date,
    price, volume, source`. It returns the rows whose ballot is not stale.
    `run_days <= 0` returns `df` unchanged.

- [ ] **Step 1: Write the failing tests** in
  `tests/test_stale_source_guard.py`. Each builds a small frame:
  - `test_identical_for_run_days_is_dropped_from_that_day`: one source, the
    same price on days 1-10, `run_days=8`. Days 1-7 are kept; days 8-10 are
    dropped.
  - `test_changed_price_resets_run`: the price changes on day 5. No row is
    dropped through day 12. Day 12 is the 8th identical observation since
    day 5, so it is dropped.
  - `test_gap_does_not_reset_run`: observations on days 1, 2, 3, 10, 11, 12,
    13, 14, all at the same price. The 8th observation (day 14) is dropped.
  - `test_two_prices_same_day_resets_run`: two rows from the same source on
    day 4 with different prices. The run restarts on day 5.
  - `test_null_source_exempt`: a `None`-source series identical for 30 days
    is fully kept.
  - `test_run_days_zero_disables`: `run_days=0` returns the input unchanged.
  - `test_vote_ignores_frozen_source`: `ItemForecaster._apply_multi_source_voting`
    on 10 days where `aggregator_youpin` stays at 100.0 and buff163, csfloat
    and skinport move around 50. From day 8 the voted price equals the
    median of the three live asks, and `n_ask_sources == 3`.

- [ ] **Step 2: Run them and confirm they fail.**
  Run `venv/bin/python -m pytest tests/test_stale_source_guard.py -q`.
  Expect an ImportError or assertion failures.

- [ ] **Step 3: Implement.**
  - `drop_stale_ballots` collapses to the distinct prices per
    (item, source, date). It marks a day "unchanged" when the day has one
    distinct price equal to the previous observed day's single price, and
    counts the run as the number of consecutive unchanged observations + 1.
    It drops every row on days where the run is at least `run_days`.
  - Call it from `_apply_multi_source_voting` with `stale_run_days_setting()`.

- [ ] **Step 4: Run the new tests and the existing voting tests.**
  Run `venv/bin/python -m pytest tests/test_stale_source_guard.py tests/test_bid_source_voting.py tests/test_conditional_sync_voting.py tests/test_steam_spot_source.py tests/test_trailing_window_sources.py tests/test_n_ask_sources.py -q`.
  Expect all to pass. The existing tests use fewer than 8 identical days per
  source; if one fails on a long constant series, set
  `monkeypatch.setenv("STALE_RUN_DAYS", "0")` in that test and note why.

- [ ] **Step 5: Commit** "Drop ballots frozen for 8+ observations from price voting (pandas reference)".

### Task 2: The same guard in the SQL voting path

**Files:**
- Modify: `backend/models/forecaster.py`: `_multi_source_voting_sql`
  (line 2257 onward). Add a `stale` CTE before `src`.
- Test: `backend/tests/test_sql_voting.py`.

**Interfaces:**
- Consumes: `stale_run_days_setting()` and `drop_stale_ballots` semantics
  from Task 1.
- Produces: `_multi_source_voting_sql(rows_sql: str) -> str`, with an
  unchanged signature. Its output equals the pandas reference with the
  guard applied.

- [ ] **Step 1: Write the failing tests** in `tests/test_sql_voting.py`:
  - Extend `_random_rows` with an optional `frozen: bool`. When it is set,
    one ask source per item repeats a constant price on every day of a
    40-day span.
  - `test_sql_vote_matches_pandas_with_frozen_sources[seed]` for seeds 0-4
    asserts that `_canon(sql) == _canon(pandas)`.
  - `test_sql_stale_guard_boundary` builds the frames from Task 1's
    reset, gap and duplicate cases and asserts SQL equals pandas.

- [ ] **Step 2: Run them and confirm they fail.**
  Run `venv/bin/python -m pytest tests/test_sql_voting.py -q`.

- [ ] **Step 3: Implement in SQL.**
  - Per (item_id, source, date), take `min(price)`, `max(price)` and
    `count(distinct price)`.
  - `unchanged = n_distinct = 1 AND min = lag(max) over (item, source, date)`,
    where the lag's day was itself single-valued.
  - Group counter: `sum(NOT unchanged) over (... order by date)`.
  - Run: `row_number() over (partition by item, source, grp order by date)`.
  - Rows are `stale` when `source IS NOT NULL AND run >= {run_days}`. Filter
    them out of `src`. When `run_days <= 0`, skip the CTE.

- [ ] **Step 4: Run the voting suite.**
  Run `venv/bin/python -m pytest tests/test_sql_voting.py tests/test_stale_source_guard.py -q`.
  Expect all to pass.

- [ ] **Step 5: Commit** "SQL voting: same stale-ballot guard, held equal to the pandas reference".

### Task 3: Reader lookback, cache key and version

**Files:**
- Modify: `backend/models/forecaster.py`:
  - In the archive read (around lines 2030-2075), widen `day >= ?` to
    `cutoff - (run_days - 1)` and filter the voted frame to
    `date >= cutoff`.
  - At line 866, set `VOTED_CACHE_VERSION` to 13, or 14 after #194.
  - At line 4896, add `stale={stale_run_days_setting()}` to the cache key.
- Modify: `backend/backtest/price_resolution.py::load_voted_prices`: set
  `lookback_start` back an extra `run_days - 1` days. Votes before the
  original lookback start are trimmed.
- Test: `backend/tests/test_stale_source_guard.py`.

**Interfaces:**
- Consumes: `stale_run_days_setting()`.
- Produces: no new names. `load_voted_prices` keeps its signature and
  `papertrade/runner.py` inherits the widening.

- [ ] **Step 1: Write the failing test**
  `test_load_voted_prices_window_edge_matches_full_history(tmp_path)`.
  - Write a monthly prices parquet where youpin is frozen from 2026-09-02
    and three live sources move.
  - Call `load_voted_prices(..., min_date=2026-10-05, max_date=2026-10-20, max_span_days=0)`.
  - Compare against the same dates from a call with
    `min_date=2026-09-01`. The two must be equal, and youpin must be absent
    from both.

- [ ] **Step 2: Run it and confirm it fails.**

- [ ] **Step 3: Implement the widening, the cache version and the key.**

- [ ] **Step 4: Run the tests.**
  Run `venv/bin/python -m pytest tests/test_stale_source_guard.py tests/test_backtest_resolution.py tests/test_sql_voting.py -q`.
  Then run the full suite once: `venv/bin/python -m pytest tests/ -q`.
  Expect a pass, or only failures present on `origin/main` as well, which
  you check with `git worktree`, never `git stash`.

- [ ] **Step 5: Commit** "Widen voted reads by the stale-run lookback; bump the voted cache".

### Task 4: Acceptance replay (run once)

**Files:**
- Create: `backend/scripts/stale_guard_replay.py`.
- Create: `docs/research/artifacts/stale-source-guard-2026-12-21/` for the
  config and the result JSON.

**Interfaces:**
- Consumes: `REPLAY_ANCHOR` and `scripts/replay_serving.py`'s serving path;
  `load_voted_prices` with the guard on as the yardstick.
- Produces: `result.json` with per-(horizon, tier, arm) coverage, interval
  score and relative MAE, the guarded/control ratios and block-bootstrap
  95% CIs (block = h dates).

The protocol is fixed in `config.json` before running:

- **Data:** a fresh `git archive` of `cs2-oracle-data` origin/main into
  scratch.
- **Arms:** control (`STALE_RUN_DAYS=0`) and guarded (`8`). Each arm runs
  one full retrain with `REPLAY_ANCHOR=2026-11-01` into its own model dir.
- **Test anchors:** every 3rd day from 2026-11-02 to 2026-12-10, serving
  with that arm's model.
- **Scoring:** h=3 and h=7 only, items >= $1, both arms scored against
  guarded-voting actuals.
- **Ship bar:** guarded/control interval-score ratio <= 1.00 at both h=3
  and h=7, point estimates. Also report the CI and the gap to 80% coverage
  per tier.

- [ ] **Step 1: Write `config.json` and commit it before any run**
  ("Freeze the stale-guard replay protocol").
- [ ] **Step 2: Write the script, plus a smoke test on the synthetic fixture
  in `tests/test_stale_guard_replay.py`** that asserts the result JSON keys
  and that both arms score identical rows.
- [ ] **Step 3: Run the tests.**
- [ ] **Step 4: Run both retrains and the replay once, in the background**,
  on the M4 only. Set `OMP_NUM_THREADS=1` if torch is imported. Log to
  scratch.
- [ ] **Step 5: Commit the result JSON.** Report the verdict to the user as
  measured, including a FAIL.

### Task 5: Record and ship (only on PASS)

**Files:**
- Create: `docs/changelog/2026-12-2x-stale-source-guard.md`, with the
  findings from the spec plus the replay result.
- Modify: `docs/experiment_log.csv`: one row, verdict `shipped` (or
  `refuted` on FAIL, and stop here).
- Modify: `docs/research/2026-12-17-market-vol-widening-preregistration.md`:
  add a disclosed amendment, "void by design change", with the date.
- Modify: `docs/research/2026-12-11-cross-market-gap-preregistration.md`:
  add a disclosed amendment naming the switch date.
- Modify: the accuracy page's context note, wherever #189 put it (`site/`
  and/or `scripts/export_site.py`). Add a dated methodology line saying
  that outcomes before the switch were scored with the old voting. Change
  no number.

- [ ] **Step 1: Write the docs above.**
- [ ] **Step 2: Run** `venv/bin/python -m pytest tests/test_experiment_log.py -q`
  and the site export test, if there is one.
- [ ] **Step 3: Commit** "Record the stale-source guard; amend #188 and #163".
- [ ] **Step 4: Push the branch and open the PR.** Report and stop (do not
  wait on CI). Tell the user that after merge the Monday full retrain picks
  it up, or that they can dispatch `price-forecast.yml` with `mode=full`.
