"""Paper-trader ledger: monthly parquet partitions, idempotent per day."""

from __future__ import annotations

from datetime import date

from papertrade.engine import Account, Order
from papertrade.ledger import COLUMNS, read_table, write_day


def _acct(name: str = "a") -> Account:
    a = Account(name, cash=1000.0, max_positions=10)
    a.queue([Order("x", "buy")])
    a.step(date(2026, 11, 2), {"x": 10.0})
    a.queue([Order("y", "buy", limit=5.0, expires=date(2026, 11, 5))])
    return a


def test_write_day_is_idempotent(tmp_path):
    accts = {"a": _acct()}
    first = write_day(tmp_path, date(2026, 11, 2), accts, {"a": "h1"})
    second = write_day(tmp_path, date(2026, 11, 2), accts, {"a": "h1"})
    assert first == second
    eq = read_table(tmp_path, "equity")
    assert len(eq) == 1
    assert not eq.duplicated(["account", "day"]).any()


def test_returns_row_counts(tmp_path):
    counts = write_day(tmp_path, date(2026, 11, 2), {"a": _acct()}, {"a": "h1"})
    assert counts["paper_equity_rows"] == 1
    assert counts["paper_order_rows"] == 1
    assert counts["paper_position_rows"] == 1
    assert counts["paper_trade_rows"] == 0


def test_months_split_across_files(tmp_path):
    a = _acct()
    write_day(tmp_path, date(2026, 11, 30), {"a": a}, {"a": "h1"})
    write_day(tmp_path, date(2026, 12, 1), {"a": a}, {"a": "h1"})
    names = sorted(p.name for p in (tmp_path / "paper_trading").glob("equity-*.parquet"))
    assert names == ["equity-2026-11.parquet", "equity-2026-12.parquet"]
    assert len(read_table(tmp_path, "equity")) == 2


def test_read_missing_returns_empty_schema(tmp_path):
    for table, cols in COLUMNS.items():
        frame = read_table(tmp_path, table)
        assert frame.empty
        assert list(frame.columns) == cols


def test_accounts_keep_first_day_and_original_hash(tmp_path):
    a = _acct()
    write_day(tmp_path, date(2026, 11, 2), {"a": a}, {"a": "h1"})
    write_day(tmp_path, date(2026, 11, 3), {"a": a}, {"a": "h2"})  # config edited later
    acc = read_table(tmp_path, "accounts")
    assert len(acc) == 1
    row = acc.iloc[0]
    assert row.config_hash == "h1"
    assert row.first_day == date(2026, 11, 2)
    assert row.frozen_on == date(2026, 11, 2)
    eq = read_table(tmp_path, "equity").sort_values("day")
    assert list(eq.config_hash) == ["h1", "h2"]


def test_trades_written_and_deduped(tmp_path):
    a = _acct()
    a.queue([Order("x", "sell")])
    a.step(date(2026, 11, 4), {"x": 11.0})
    write_day(tmp_path, date(2026, 11, 4), {"a": a}, {"a": "h1"})
    write_day(tmp_path, date(2026, 11, 4), {"a": a}, {"a": "h1"})
    tr = read_table(tmp_path, "trades")
    assert len(tr) == 1
    assert tr.iloc[0]["item"] == "x"
