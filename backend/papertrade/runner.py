"""Drive the paper-trading accounts one day at a time: replay over history or nightly in CI.

`advance` is the pure core: given price and forecast frames it restores the ledger, runs every
day after the last stored one, and writes each day. `collect` (nightly) and `replay` only load
inputs and call it. A day already in the ledger is skipped, so a rerun changes nothing.

Universe: items with a served outcome at base price >= $1 (`forecast_outcomes`), capped to the
UNIVERSE_CAP most-covered slugs so a night stays cheap. Docs: docs/specs/2026-12-10-paper-trader-design.md.
"""

from __future__ import annotations

import logging
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from papertrade.engine import Account, Order
from papertrade.ledger import read_table, write_day
from papertrade.signals import build_signals
from papertrade.strategies import STRATEGIES, Strategy

logger = logging.getLogger(__name__)

UNIVERSE_CAP = 1500
HISTORY_DAYS = 40  # signals need 30 days of coverage and a 3-day return
COUNT_KEYS = ("paper_equity_rows", "paper_trade_rows", "paper_order_rows", "paper_position_rows")


def last_day(out_dir: Path) -> date | None:
    eq = read_table(out_dir, "equity")
    return None if eq.empty else max(pd.to_datetime(eq["day"])).date()


def restore(out_dir: Path, names: list[str]) -> dict[str, Account]:
    """Rebuild each account from the ledger's last day (cash, open book, queued orders)."""
    eq, pos, od = (read_table(out_dir, t) for t in ("equity", "positions", "orders"))
    accounts: dict[str, Account] = {}
    for name in names:
        acct = Account(name)
        mine = eq[eq["account"] == name]
        if not mine.empty:
            row = mine.sort_values("day").iloc[-1]
            acct.cash = float(row["cash"])
            d = row["day"]
            for r in pos[(pos["account"] == name) & (pos["day"] == d)].itertuples():
                from papertrade.engine import Position

                acct.positions[r.item] = Position(r.item, int(r.qty), float(r.cost), r.opened)
                if r.last_mid is not None and not pd.isna(r.last_mid):
                    acct.last_mid[r.item] = float(r.last_mid)
            for r in od[(od["account"] == name) & (od["day"] == d)].itertuples():
                lim = None if r.limit is None or pd.isna(r.limit) else float(r.limit)
                exp = None if r.expires is None or pd.isna(r.expires) else r.expires
                acct.pending.append(Order(r.item, r.side, lim, exp))
        accounts[name] = acct
    return accounts


def run_day(
    day: date,
    accounts: dict[str, Account],
    strategies: dict[str, Strategy],
    prices: pd.DataFrame,
    forecasts: pd.DataFrame | None,
) -> None:
    """Fill yesterday's orders at today's mids, queue due exits, then queue tomorrow's entries."""
    today = prices[pd.to_datetime(prices["date"]) == pd.Timestamp(day)]
    mids = dict(zip(today["item_id"], today["price"], strict=True))
    sig_plain = build_signals(prices, day, None)
    sig_fc = build_signals(prices, day, forecasts) if forecasts is not None else None
    from papertrade.strategies import make_rng

    for name, acct in accounts.items():
        strat = strategies[name]
        acct.step(day, mids)
        queued_sells = {o.item for o in acct.pending if o.side == "sell"}
        due = [
            Order(i, "sell")
            for i, p in acct.positions.items()
            if (day - p.opened).days >= strat.config.max_hold and i not in queued_sells
        ]
        acct.queue(due)
        sig = sig_fc if strat.needs_forecasts else sig_plain
        if sig is None:
            continue
        taken = set(acct.positions) | {o.item for o in acct.pending if o.side == "buy"}
        free = acct.max_positions - len(taken)
        if free > 0:
            acct.queue(strat.decide(sig, taken, free, make_rng(day, name), day))


def advance(
    out_dir: Path,
    days: list[date],
    prices: pd.DataFrame,
    forecasts: pd.DataFrame | None,
    strategies: dict[str, Strategy] | None = None,
) -> dict[str, int]:
    """Run every day in `days` that the ledger has not seen; returns summed row counts."""
    strategies = strategies or STRATEGIES
    frozen = {n: s.config.hash() for n, s in strategies.items()}
    accounts = restore(out_dir, list(strategies))
    done = last_day(out_dir)
    total = dict.fromkeys(COUNT_KEYS, 0)
    for d in sorted(days):
        if done is not None and d <= done:
            continue
        run_day(d, accounts, strategies, prices, forecasts)
        for k, v in write_day(out_dir, d, accounts, frozen).items():
            total[k] += v
    if not any(total.values()) and days:
        d = max(days)
        eq = read_table(out_dir, "equity")
        total["paper_equity_rows"] = int((pd.to_datetime(eq["day"]) == pd.Timestamp(d)).sum())
    return total


def _served_slugs(archive_dir: Path) -> list[str]:
    from db import ops_store

    read = ops_store.reader(("forecast_outcomes",), root=archive_dir / "ops")
    return sorted({r.item_slug for r in read("SELECT DISTINCT item_slug FROM forecast_outcomes WHERE base_price >= 1")})


def load_inputs(archive_dir: Path, day: date, first: date | None = None) -> tuple[pd.DataFrame, pd.DataFrame | None]:
    """Voted prices for the capped served universe up to `day`, and the item_forecasts at h=7."""
    from backtest.price_resolution import load_voted_prices
    from db import ops_store

    lo = (first or day) - timedelta(days=HISTORY_DAYS)
    prices = load_voted_prices(archive_dir, _served_slugs(archive_dir), lo, day, max_span_days=10)
    prices = prices.drop_duplicates(["item_id", "date"])
    cov = prices.groupby("item_id")["date"].nunique().sort_values(ascending=False)
    prices = prices[prices["item_id"].isin(set(cov.index[:UNIVERSE_CAP]))]
    try:
        read = ops_store.reader(("item_forecasts",), root=archive_dir / "ops")
        rows = read(
            "SELECT item_slug, forecast_date, horizon_days, price_low, price_mid, price_high, current_price "
            f"FROM item_forecasts WHERE horizon_days = 7 AND forecast_date >= DATE '{lo.isoformat()}' "
            f"AND forecast_date <= DATE '{day.isoformat()}'"
        )
        forecasts = (
            pd.DataFrame(
                rows,
                columns=[
                    "item_slug",
                    "forecast_date",
                    "horizon_days",
                    "price_low",
                    "price_mid",
                    "price_high",
                    "current_price",
                ],
            )
            if rows
            else None
        )
    except ops_store.MissingTable:
        forecasts = None
    return prices, forecasts


def collect(archive_dir: Path, day: date | None = None) -> dict[str, int]:
    """Nightly entry: advance every account through `day` and write the ledger.

    Without `day`, the target is the newest price date the archive holds (capped at today), not
    today's date: a run that crosses midnight UTC would otherwise trade a day with no prices.
    Days between the last stored day and the target are caught up in order.
    """
    out_dir = archive_dir / "ops"
    start = last_day(out_dir)
    probe = day or date.today()
    prices, forecasts = load_inputs(archive_dir, probe, first=start or probe)
    if day is None:
        day = min(pd.to_datetime(prices["date"]).max().date(), probe)
    days = [day] if start is None else [start + timedelta(days=i) for i in range(1, (day - start).days + 1)]
    counts = advance(out_dir, days or [day], prices, forecasts)
    logger.info("paper trading through %s: %s", day, counts)
    return counts


def replay(archive_dir: Path, out_dir: Path, start: date, end: date) -> dict[str, int]:
    """Run every account over [start, end] from history, writing to `out_dir` (never the data repo)."""
    prices, forecasts = load_inputs(archive_dir, end, first=start)
    days = [start + timedelta(days=i) for i in range((end - start).days + 1)]
    return advance(out_dir, days, prices, forecasts)
