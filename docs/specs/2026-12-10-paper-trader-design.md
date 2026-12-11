# Paper trader: design

Status: awaiting approval. Nothing is built.

## Intent

Rayan wants a simulated trader that trades every day, with several strategies, each running as
its own paper account. They want all three of: a live scoreboard of how strategies would have done,
a way to find a strategy that works, and a gate that something could eventually trade real money
after. These stack: the scoreboard needs the engine, discovery runs the same engine over history,
and the real-money gate is a rule applied to the scoreboard.

Why now: the forecaster's centre does not clear trading friction (the 2026-08-19 deep review found
net -23% to -26% long-only; a perfect oracle fails too). The 2026-08 paper-trade harness was
deleted in the 09-15 cleanup. The review left three open paths: do not cross the spread, longer
holds, and the band as a filter. A daily account engine is the cheapest way to test them.

## Goals

- One account engine, used in two modes: **replay** over 2026 voted prices (answers now) and
  **forward** nightly in CI (out-of-sample scoreboard, the only number that counts).
- N independent accounts (strategy + parameters + own cash, positions, trade log).
- Net P&L after the repo's own friction model, with gross shown beside it.
- Controls in every scoreboard: buy-and-hold, random.
- A written, preregistered real-money gate. Real trading itself is out of scope.

## Non-goals and anti-goals

- No real orders, no venue keys, no order-book or queue modelling, no shorting (CS2 items cannot
  be shorted).
- No change to the served model or its band. The trader reads served forecasts; it never feeds them.
- Failure even if it "works": a strategy that wins only through lookahead, mid-price fills, or being
  the best of many tried on the same dates. Replay results are exploratory; only forward trades
  after a strategy's freeze date count toward the gate.

## Approaches considered

- **A. Forward ledger only.** Simple, honest, but weeks before any information; no discovery.
- **B. One engine, replay + forward (chosen by Rayan).** Replay gives answers now, forward gives the
  clean scoreboard, same code path so replay results are comparable.
- **C. Standalone live service.** Own price polling, second source of truth; more infrastructure
  than the question needs.

## Design

**Execution model** (reuses `backtest/friction.py`, venue csfloat):
- Decide at close of day t using data up to t. Fill at day t+1's price. No same-day fills.
- Market buy fills at `mid * (1 + s/2)`; market sell at `mid * (1 - s/2) * (1 - 0.02)`, where `s` is
  `SPREAD_BY_TIER[price_tier]` and 0.02 is the csfloat seller commission. Round trip is about
  `0.02 + s`, matching `actionable_threshold`.
- Limit buy (patient strategy): posted at `mid_t * (1 - d)`; fills at the limit price on the first
  day within k days whose mid is at or below it; otherwise expires. This is an optimistic fill
  (daily composite, no intraday low, no queue), so limit-strategy results are labelled an upper
  bound, never a result.
- Mid is the voted composite price (`load_voted_prices`), the series the forecaster serves on.

**Account rules** (my calls; all parameters live in one frozen config per account):
- Start $10,000 cash; long-only; equal-weight positions; max 20 open, one per item; only items with
  mid >= $1 and 30-day coverage >= 60% (same liquidity filter as the width harnesses).
- Exit on a strategy rule or a max-hold of H days, whichever first. No leverage, no fractional
  items below the unit price; cash conserved to the cent.

**Strategies at launch** (all price/forecast-only; each is a function
`(signals_at_t, account) -> orders`):
1. `control_hold`: buy equal-weight top-liquidity items, hold. 2. `control_random`: random picks,
same holding rule, seeded. 3. `centre_long`: long the top-k served q50 centres that exceed zero.
4. `mean_reversion`: long the items with the lowest 3-day return (the signal the 2026-12-10
feature ablation found). 5. `band_edge`: enter only when the served band is tight and the price
sits at its lower edge. 6. `limit_patient`: mean-reversion picks entered by limit buy.
Replay of `centre_long` and `band_edge` is limited to dates that have stored served forecasts
(`forecast_outcomes` / `item_forecasts` partitions); the price-only strategies replay over all of 2026.

**State**: monthly Parquet partitions under `ops/paper_trading/` (accounts, orders, trades,
daily equity), read through `db/ops_store.py` conventions. CI is the only writer to the data repo;
replay and local runs write to a scratch directory passed with `--out-dir`.

**Nightly**: a step after the Forecast job in the existing workflow, `continue-on-error: true`,
failing loudly in its own summary line but never blocking the forecast. Idempotent per date.

**Scoreboard** (script prints a table; a markdown snapshot is committed with a changelog entry only
at read time): per account net and gross return, hit rate, turnover, max drawdown, and net minus
`control_hold`, with a date-block bootstrap interval. Gross and net always shown together.

**Freeze and gate** (preregistered before any forward read):
- A strategy is frozen by committing its config; only forward dates after that commit count.
- Candidate for real money only if, over at least 20 forward dates, net return is positive with the
  interval lower bound above 0, it beats both controls, and holds in each half of the window.
  The number of strategies tried is reported beside any pass, and added strategies get a start date
  so a late addition cannot borrow earlier dates.
- Passing the gate still does not build trading; it opens a separate design.

## Tests the builder must write

Cash and position conservation, fees and spread applied exactly once, no-lookahead (a signal built
from day t+1 prices must be unreachable), determinism (same inputs, same ledger), limit orders
expiring, idempotent rerun of a date, and a placebo check that `control_random` nets about minus the
friction on a synthetic flat market.

## Left to the builder

File layout (suggested `backend/papertrade/` with engine, strategies, replay, nightly, report),
exact tight-band threshold for `band_edge`, the random-strategy seed scheme, and the workflow step
wiring. Defaults above for capital and position counts are my calls, not Rayan's.
