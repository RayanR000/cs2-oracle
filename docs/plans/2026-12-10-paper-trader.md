# Paper trader Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A daily paper-trading engine with several independent strategy accounts, run as a replay over 2026 history and as a nightly forward step in CI, scored against controls net of friction.

**Architecture:** One pure account engine (`backend/papertrade/`) takes a day's prices and signals and returns fills; strategies are small functions over a signals frame; a runner drives the engine for replay (scratch dir) or forward (archive dir). State is monthly Parquet partitions under `ops/paper_trading/` (own writer, like `collectors/steam_listings.py`, not the Postgres-shaped `db/ops_partitions.SPECS`). The nightly step sits in `price-forecast.yml` before "Publish updated archive", so the existing force-push carries it.

**Tech Stack:** Python 3.13 (3.11 in CI), pandas, DuckDB (reads), pyarrow/zstd (writes), pytest. No new dependencies.

**Spec:** `docs/specs/2026-12-10-paper-trader-design.md`

## Global Constraints

- Run from `backend/` through `venv/bin/python`. No database; no `DATABASE_URL`.
- Friction comes only from `backtest/friction.py` (`ROUND_TRIP_COST["csfloat"] = 0.02`, `SPREAD_BY_TIER`, `DEFAULT_VENUE`); tier from `backtest.scoring.price_tier(price: float) -> int`. Do not copy the constants.
- Mid price is the voted composite from `backtest.price_resolution.load_voted_prices(archive_dir, slugs, min_date, max_date, max_span_days=...)`; item ids are slugs (strings).
- Decide with data up to day t; fill at day t+1's price. No same-day fills.
- Buy fills at `mid * (1 + s/2)`; sell proceeds `mid * (1 - s/2) * (1 - 0.02)`; `s = SPREAD_BY_TIER[price_tier(mid)]`.
- Account defaults: cash 10,000.00; long-only; max 20 open positions, one per item, equal weight; entry only for mid >= 1.00 and 30-day price coverage >= 0.6.
- Limit buy fills at the limit price on the first day within `k` days whose mid is <= the limit; labelled upper bound everywhere it is reported.
- CI is the only writer to the data repo. Replay/local runs write only to `--out-dir`.
- Nightly step is `continue-on-error: true` and must return row counts (`scripts/run_task.py` zero-row guard rule in `AGENTS.md`).
- Ledger tables: `accounts`, `orders`, `trades`, `equity`, each `ops/paper_trading/<table>-YYYY-MM.parquet`, zstd, dedup keys listed in Task 2.
- No Claude/Codex attribution in commits or PR text. One commit per task. Run tests as a separate step before each commit.

## Review Focus

- A day with no price for an open position (item delisted or gap): the position is marked at its last mid, is not sold at a fabricated price, and the account still reports equity.
- Cash cannot go negative: with 20 slots and a price above the per-slot budget, the order is skipped, not partially filled.
- Rerun of the same date writes the same ledger (no doubled trades, no doubled equity row).
- A strategy that returns the same item twice, or an item already held, opens one position at most.
- Replay start inside a break window or first day of data: no history for signals yields no orders, not an error.
- A frozen strategy config edited after its freeze date is detected by the report and excluded from the gate read.

---

### Task 1: Fill model and account engine

**Files:**
- Create: `backend/papertrade/__init__.py` (empty), `backend/papertrade/engine.py`
- Test: `backend/tests/test_papertrade_engine.py`

**Interfaces:**
- Produces:
  - `buy_price(mid: float) -> float`, `sell_proceeds(mid: float) -> float` (use `friction.SPREAD_BY_TIER[price_tier(mid)]` and `ROUND_TRIP_COST[DEFAULT_VENUE]`).
  - `@dataclass Order: item: str; side: Literal["buy","sell"]; limit: float | None = None; expires: date | None = None`
  - `@dataclass Position: item: str; qty: int; cost: float; opened: date` (qty always 1 at launch; kept for forward use)
  - `@dataclass Trade: item: str; opened: date; closed: date; cost: float; proceeds: float; days: int`
  - `class Account: __init__(self, name: str, cash: float = 10_000.0, max_positions: int = 20)`; attributes `cash`, `positions: dict[str, Position]`, `pending: list[Order]`, `trades: list[Trade]`, `last_mid: dict[str, float]`; methods `step(day: date, mids: dict[str, float]) -> None` (fills `pending` against `mids`, marks `last_mid`), `queue(orders: list[Order]) -> None`, `equity(mids: dict[str, float] | None = None) -> float` (cash plus positions marked at `last_mid`, at sell proceeds, not mid).

- [ ] **Step 1: Write failing tests** in `test_papertrade_engine.py`: `test_round_trip_cost_matches_actionable_threshold` (buy then sell at an unchanged $10 mid returns `1 - (RT + s)` within 1e-9 of `friction.actionable_threshold(price_tier(10.0))` ... assert cash lost fraction equals that threshold to 0.5%); `test_cash_conserved_after_trade` (cash plus mark equals starting cash minus spread/fee exactly); `test_no_overdraft` (price above per-slot budget skips the order, cash unchanged); `test_one_position_per_item` (two buys for one item open one position); `test_missing_price_marks_last_mid` (position with no mid today keeps `last_mid`, no sell); `test_limit_buy_fills_at_limit_when_mid_below` and `test_limit_buy_expires`.
- [ ] **Step 2: Run** `venv/bin/python -m pytest tests/test_papertrade_engine.py -q`; expected FAIL (module missing).
- [ ] **Step 3: Implement** `engine.py` per the interfaces above. Per-slot budget is `equity / max_positions` at the moment of the buy; fill a market buy at `buy_price(mid)` only if affordable for qty 1.
- [ ] **Step 4: Run** the same command; expected all PASS.
- [ ] **Step 5: Commit** `git add backend/papertrade backend/tests/test_papertrade_engine.py && git commit -m "feat(papertrade): fill model and account engine"`.

---

### Task 2: Ledger partitions

**Files:**
- Create: `backend/papertrade/ledger.py`
- Test: `backend/tests/test_papertrade_ledger.py`

**Interfaces:**
- Consumes: `Account`, `Trade`, `Order` from Task 1.
- Produces:
  - `write_day(out_dir: Path, day: date, accounts: dict[str, Account], frozen: dict[str, str]) -> dict[str, int]` returns row counts `{"paper_equity_rows": n, "paper_trade_rows": n, "paper_order_rows": n}`; `frozen` maps account name to its config hash.
  - `read_table(out_dir: Path, table: str) -> pd.DataFrame` (empty frame with the right columns when no files exist).
  - Tables and dedup keys: `equity(account, day)`: cash, positions_value, equity, n_positions, config_hash; `trades(account, item, opened, closed)`: cost, proceeds, days; `orders(account, day, item, side)`: limit, expires, filled (bool); `accounts(account)`: strategy, config_json, config_hash, first_day, frozen_on.
  - Files `<out_dir>/paper_trading/<table>-YYYY-MM.parquet`, zstd, merged by key (later write wins).

- [ ] **Step 1: Write failing tests**: `test_write_day_is_idempotent` (write twice, row counts equal, no duplicate keys); `test_months_split_across_files`; `test_read_missing_returns_empty_schema`; `test_returns_row_counts`.
- [ ] **Step 2: Run** `venv/bin/python -m pytest tests/test_papertrade_ledger.py -q`; expected FAIL.
- [ ] **Step 3: Implement** `ledger.py` mirroring `collectors/steam_listings.py::write_rows` (read existing month, concat, `drop_duplicates(keys, keep="last")`, write via pyarrow zstd, atomic temp-file rename).
- [ ] **Step 4: Run** the same command; expected PASS.
- [ ] **Step 5: Commit** `git commit -m "feat(papertrade): monthly parquet ledger"` after `git add` of the two files.

---

### Task 3: Signals and strategies

**Files:**
- Create: `backend/papertrade/signals.py`, `backend/papertrade/strategies.py`
- Test: `backend/tests/test_papertrade_strategies.py`

**Interfaces:**
- Consumes: `Order` (Task 1).
- Produces:
  - `build_signals(prices: pd.DataFrame, day: date, forecasts: pd.DataFrame | None) -> pd.DataFrame` — index `item`; columns `mid`, `ret3` (3-day return), `cov30` (30-day coverage), `eligible` (bool: `mid >= 1.0 and cov30 >= 0.6`), and when `forecasts` is given `q50_ret = price_mid/current_price - 1`, `band_rel = (price_high - price_low)/price_mid`, `band_pos = (current_price - price_low)/(price_high - price_low)`. Reads only rows with date <= `day` (assert in code).
  - `@dataclass(frozen=True) StrategyConfig: name: str; params: dict; max_hold: int` with `.hash() -> str` (sha256 of sorted JSON, first 12 chars).
  - `STRATEGIES: dict[str, Strategy]` where `Strategy` has `config: StrategyConfig`, `needs_forecasts: bool`, `decide(signals: pd.DataFrame, held: set[str], free_slots: int, rng: np.random.Generator) -> list[Order]`.
  - Launch set and rules: `control_hold` (buy the `free_slots` most-covered eligible items, never sell before `max_hold=30`), `control_random` (random eligible items, `rng` seeded from `(day, name)`), `centre_long` (top `free_slots` by `q50_ret` with `q50_ret > 0`; `max_hold=7`), `mean_reversion` (lowest `ret3`, `ret3 < 0`; `max_hold=7`), `band_edge` (`band_rel <=` the 25th percentile of the day and `band_pos <= 0.2`; `max_hold=7`), `limit_patient` (mean-reversion picks as limit buys at `mid * 0.97`, `expires = day + 3 days`; `max_hold=7`).

- [ ] **Step 1: Write failing tests**: `test_signals_never_read_future_rows` (add a row dated day+1 with an extreme price; signals unchanged); `test_eligibility_floor` ($0.99 item and 0.5-coverage item excluded); `test_control_random_seeded` (same day and name give the same picks, different day differs); `test_mean_reversion_picks_lowest_ret3`; `test_config_hash_stable_and_changes_with_params`; `test_strategies_need_forecasts_flag` (`centre_long` and `band_edge` true, others false).
- [ ] **Step 2: Run** `venv/bin/python -m pytest tests/test_papertrade_strategies.py -q`; expected FAIL.
- [ ] **Step 3: Implement** both files; exit rules (max-hold and sell-orders) live in the runner (Task 4), strategies only choose entries.
- [ ] **Step 4: Run** the same command; expected PASS.
- [ ] **Step 5: Commit** `git commit -m "feat(papertrade): signals and launch strategies"` after `git add`.

---

### Task 4: Runner, replay and nightly entry points

**Files:**
- Create: `backend/papertrade/runner.py`, `backend/scripts/papertrade_replay.py`, `backend/scripts/run_papertrade.py`
- Test: `backend/tests/test_papertrade_runner.py`

**Interfaces:**
- Consumes: Tasks 1–3.
- Produces:
  - `run_day(day: date, accounts: dict[str, Account], strategies: dict[str, Strategy], prices: pd.DataFrame, forecasts: pd.DataFrame | None, held_since: dict[str, dict[str, date]]) -> None`: for each account, (1) `account.step(day, mids)` fills pending; (2) queue sells for positions held >= `max_hold`; (3) `build_signals` and `strategy.decide`; (4) queue the entries for tomorrow. Strategies with `needs_forecasts` and `forecasts is None` place no orders.
  - `restore(out_dir: Path, names: list[str]) -> dict[str, Account]` rebuilds accounts from the ledger (last `equity` row, open positions from `orders`/`trades`); `collect(archive_dir: Path, day: date | None = None) -> dict[str, int]` (nightly: loads prices through `load_voted_prices`, served forecasts through `db.ops_store.reader(("item_forecasts",))`, runs one day, writes via Task 2, returns counts); `replay(archive_dir: Path, out_dir: Path, start: date, end: date) -> dict[str, int]`.
  - CLI `python scripts/papertrade_replay.py --archive-dir DIR --out-dir DIR --start 2026-03-02 --end 2026-12-08`; CLI `python scripts/run_papertrade.py --archive-dir DIR [--date YYYY-MM-DD]`, exit 1 on failure, prints the count dict like `scripts/run_steam_listings.py`.
  - The accounts' first-day and `frozen_on` are written once, at first run; `frozen_on` is the day a config hash first appears.

- [ ] **Step 1: Write failing tests** on a synthetic price frame: `test_no_lookahead_in_run_day` (order placed on day t fills at t+1 mid, never t); `test_rerun_same_day_idempotent` (run a month, run the last day again, ledger equal); `test_control_hold_flat_market_loses_friction_only` (flat prices: equity falls by about one round trip on the traded fraction); `test_control_random_flat_market_nets_minus_friction` (placebo, seeded); `test_missing_forecasts_no_orders_for_forecast_strategies`; `test_restore_matches_continuous_run` (split a run at the midpoint, restore, finish; equals the unbroken run); `test_collect_returns_nonzero_counts_on_normal_day`.
- [ ] **Step 2: Run** `venv/bin/python -m pytest tests/test_papertrade_runner.py -q`; expected FAIL.
- [ ] **Step 3: Implement** the runner and both CLIs. Price source and liquidity universe: the served items (`forecast_outcomes` with `base_price >= 1`, as in the width harnesses) capped to the 1,500 most-covered slugs; document that cap in the module docstring.
- [ ] **Step 4: Run** the same command; expected PASS.
- [ ] **Step 5: Smoke** `venv/bin/python scripts/papertrade_replay.py --archive-dir <data-ops2 price-archive> --out-dir <scratch> --start 2026-10-01 --end 2026-10-20`; expected: counts printed, six accounts, no exception.
- [ ] **Step 6: Commit** `git commit -m "feat(papertrade): runner, replay and nightly entry points"` after `git add`.

---

### Task 5: Scoreboard and gate report

**Files:**
- Create: `backend/papertrade/report.py`, `backend/scripts/papertrade_report.py`
- Test: `backend/tests/test_papertrade_report.py`

**Interfaces:**
- Consumes: `read_table` (Task 2).
- Produces:
  - `scoreboard(out_dir: Path, since: dict[str, date] | None = None) -> pd.DataFrame` — one row per account: `net_return`, `gross_return` (equity with friction added back from the trades table), `n_trades`, `hit_rate`, `turnover`, `max_drawdown`, `vs_hold` (net minus `control_hold` over the same dates), `ci_lo`, `ci_hi` (seeded block bootstrap over dates, block length 7, 2,000 draws on daily equity deltas minus `control_hold`'s), `n_dates`.
  - `gate(frame: pd.DataFrame) -> pd.DataFrame` — per non-control account: `PASS`/`NO` with reasons; PASS needs `n_dates >= 20`, `ci_lo > 0` on net return, `vs_hold > 0` and beats `control_random`, and positive net in both halves of the window; rows from `limit_patient` always carry `upper_bound=True`; any account whose stored `config_hash` differs from the current one is `VOID_CONFIG_CHANGED`.
  - CLI `python scripts/papertrade_report.py --out-dir DIR [--forward-only]` prints the table with the count of strategies tried; `--forward-only` filters to dates after each account's `frozen_on`.

- [ ] **Step 1: Write failing tests**: `test_gate_needs_20_dates`; `test_gate_void_on_config_change`; `test_gate_requires_ci_lower_bound_positive`; `test_gross_exceeds_net_by_friction`; `test_limit_patient_flagged_upper_bound`; `test_report_reproducible` (same seed, same interval).
- [ ] **Step 2: Run** `venv/bin/python -m pytest tests/test_papertrade_report.py -q`; expected FAIL.
- [ ] **Step 3: Implement** both files.
- [ ] **Step 4: Run** the same command; expected PASS.
- [ ] **Step 5: Commit** `git commit -m "feat(papertrade): scoreboard and real-money gate report"` after `git add`.

---

### Task 6: CI step, docs and experiment log

**Files:**
- Modify: `.github/workflows/price-forecast.yml` (new step immediately before "Publish updated archive (flat history)")
- Create: `docs/changelog/2026-12-11-paper-trader.md`
- Modify: `docs/references/data-inventory.md` (one line), `docs/experiment_log.csv` (one row, verdict `inconclusive`, link to the spec), `docs/README.md` index if it lists specs and plans
- Test: `backend/tests/test_papertrade_workflow.py`

**Interfaces:**
- Consumes: `scripts/run_papertrade.py` (Task 4).
- The step, named "Paper trading (daily accounts)": `if: steps.mode.outputs.mode != 'train-only'`, `continue-on-error: true`, `timeout-minutes: 10`, runs `python scripts/run_papertrade.py --archive-dir ../archive/price-archive` from `backend`, same working directory and venv conventions as neighbouring steps.

- [ ] **Step 1: Write failing test** `test_papertrade_step_precedes_publish_and_never_blocks` (parse the YAML with `yaml.safe_load`, assert the step exists, has `continue-on-error: true`, and sits before "Publish updated archive (flat history)").
- [ ] **Step 2: Run** `venv/bin/python -m pytest tests/test_papertrade_workflow.py -q`; expected FAIL.
- [ ] **Step 3: Edit** the workflow, add the changelog note (what it is, the gate copied verbatim from the spec, that replay results are exploratory and only forward dates after a freeze count), the data-inventory line and the experiment-log row.
- [ ] **Step 4: Run** the new test plus `tests/test_experiment_log.py`; expected PASS. Then `ruff check backend` and `ruff format --check backend --exclude backend/migrations`; expected clean. Validate the workflow YAML parses.
- [ ] **Step 5: Commit** `git commit -m "feat(papertrade): nightly step, docs and experiment-log row"` after `git add`.

---

## Self-review

- **Spec coverage:** engine, friction, fills (Task 1); ledger (2); six strategies and the forecast-only replay limitation (3, 4); replay and forward modes (4); scoreboard, controls, gross vs net, bootstrap (5); gate and freeze rule (5, 6); CI placement and non-blocking (6); tests the spec lists (cash conservation, fees once, lookahead, determinism, limit expiry, idempotent rerun, placebo) sit in Tasks 1 and 4.
- **Not in the plan on purpose:** real orders, order-book models, shorting, anything touching the served model.
- **Execution order matters:** Task 4's smoke step needs the stale `data-ops2` sparse clone at `/private/tmp/claude-501/s/959473494655/scratchpad/data-ops2/price-archive` (or a fresh clone) for replay.
