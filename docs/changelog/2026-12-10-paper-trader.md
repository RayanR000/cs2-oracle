# A daily paper trader with six strategy accounts

**Decision:** build one account engine (`backend/papertrade/`) and run it two ways: a replay over
2026 history into a scratch directory (`scripts/papertrade_replay.py`, exploratory), and a nightly
forward step in the Price Forecast workflow (`scripts/run_papertrade.py`, the only number that
counts). Design: `docs/specs/2026-12-10-paper-trader-design.md`; plan:
`docs/plans/2026-12-10-paper-trader.md`.

**Why:** the 2026-08-19 deep review found no paper-trading edge for market buys (net -23% to -26%
long-only), and the harness it audited was deleted in the 09-15 cleanup. The open paths were
not crossing the spread, longer holds, and the band as a filter. A daily engine tests them with a
forward record instead of a one-off backtest.

**What runs.** Six accounts, $10,000 each, long-only, at most 20 equal-weight positions:
`control_hold`, `control_random` (controls), `centre_long`, `mean_reversion`, `band_edge`,
`limit_patient`. Decide at the close of day t, fill at day t+1: a market buy pays half the tier
spread above mid, a sell gives up half the spread and the 2% csfloat commission
(`backtest/friction.py`). Limit buys fill at the limit price once the daily mid reaches it, which
is optimistic, so `limit_patient` is reported as an upper bound. Items with a one-day move above
50% in the last five days are skipped: the first replay showed the mean-reversion arm trading
composite-price glitches (+703% and -89% in a day) that nobody could fill.

**State.** `ops/paper_trading/{equity,trades,orders,positions}-YYYY-MM.parquet` and
`accounts.parquet`, written by CI only, under the same orphan-commit push as the forecasts. A
stored day is skipped on rerun. The step is `continue-on-error` and cannot block the forecast.

**The real-money gate (preregistered here, before any forward read).** A strategy is frozen by
its config hash; only forward dates after its first stored day count
(`scripts/papertrade_report.py --forward-only`). A strategy passes only with at least 20 forward
dates, a net-return interval whose lower bound is above zero (block bootstrap, block 7), net
return above both controls, and a positive net return in each half of the window. The number of
strategies tried is printed beside every verdict, a strategy added later gets its own start date,
and an edited config reads as `VOID_CONFIG_CHANGED`. Passing the gate opens a separate design for
real trading; none is built.

**Replay is exploratory.** Strategies were chosen after seeing this history, and the two
forecast-based arms only trade on dates with stored forecasts.
