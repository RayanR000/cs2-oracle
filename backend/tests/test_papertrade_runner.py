"""Paper-trader runner: no lookahead, idempotent days, resumable ledger."""

from __future__ import annotations

from datetime import date, timedelta

import pandas as pd
import pytest
from papertrade import runner
from papertrade.engine import buy_price, sell_proceeds
from papertrade.ledger import read_table

START = date(2026, 10, 1)


def _flat_prices(n_items: int = 25, days: int = 80, price: float = 10.0) -> pd.DataFrame:
    rows = [(f"i{k:02d}", START + timedelta(days=d), price) for k in range(n_items) for d in range(days)]
    return pd.DataFrame(rows, columns=["item_id", "date", "price"])


def _days(a: int, b: int) -> list[date]:
    return [START + timedelta(days=d) for d in range(a, b + 1)]


def test_no_lookahead_buy_fills_next_day_price(tmp_path):
    p = _flat_prices(days=60)
    spike = START + timedelta(days=39)
    p.loc[p["date"] == spike, "price"] = 20.0  # every item prices at 20 on day 39 only
    runner.advance(tmp_path, _days(38, 41), p, None)
    pos = read_table(tmp_path, "positions")
    opened = pos[pos["opened"] == spike].drop_duplicates(["account", "item"])
    # entries decided on day 38 (mid 10) fill at day 39's mid (20), never at day 38's
    assert len(opened) > 0
    assert opened["cost"].round(6).eq(round(buy_price(20.0), 6)).all()


def test_rerun_same_days_leaves_ledger_unchanged(tmp_path):
    p = _flat_prices()
    runner.advance(tmp_path, _days(35, 50), p, None)
    before = {t: read_table(tmp_path, t) for t in ("equity", "trades", "orders", "positions")}
    runner.advance(tmp_path, _days(35, 50), p, None)
    for t, frame in before.items():
        pd.testing.assert_frame_equal(frame, read_table(tmp_path, t))


def test_control_hold_flat_market_loses_friction_only(tmp_path):
    runner.advance(tmp_path, _days(35, 60), _flat_prices(), None)
    eq = read_table(tmp_path, "equity")
    last = eq[(eq["account"] == "control_hold") & (eq["day"] == START + timedelta(days=60))].iloc[0]
    assert last["n_positions"] == 20
    assert last["equity"] == pytest.approx(10_000.0 - 20 * (buy_price(10.0) - sell_proceeds(10.0)))


def test_control_random_flat_market_nets_minus_friction(tmp_path):
    runner.advance(tmp_path, _days(35, 70), _flat_prices(days=90), None)
    tr = read_table(tmp_path, "trades")
    tr = tr[tr["account"] == "control_random"]
    assert len(tr) > 0
    loss = (tr["proceeds"] - tr["cost"]).round(9).unique()
    assert len(loss) == 1
    assert loss[0] == pytest.approx(sell_proceeds(10.0) - buy_price(10.0))


def test_forecast_strategies_idle_without_forecasts(tmp_path):
    runner.advance(tmp_path, _days(35, 45), _flat_prices(), None)
    pos = read_table(tmp_path, "positions")
    for name in ("centre_long", "band_edge"):
        assert pos[pos["account"] == name].empty


def test_resume_matches_continuous_run(tmp_path):
    p = _flat_prices()
    p.loc[(p["item_id"] == "i03") & (p["date"] > START + timedelta(days=44)), "price"] = 7.0
    a, b = tmp_path / "a", tmp_path / "b"
    runner.advance(a, _days(35, 60), p, None)
    runner.advance(b, _days(35, 47), p, None)
    runner.advance(b, _days(35, 60), p, None)  # restore, skip done days, finish
    for t in ("equity", "trades", "positions"):
        pd.testing.assert_frame_equal(
            read_table(a, t).sort_values(list(read_table(a, t).columns[:3])).reset_index(drop=True),
            read_table(b, t).sort_values(list(read_table(b, t).columns[:3])).reset_index(drop=True),
        )


def test_missing_price_day_still_writes_equity(tmp_path):
    p = _flat_prices(days=70)
    p = p[~((p["item_id"] == "i00") & (p["date"] == START + timedelta(days=50)))]
    runner.advance(tmp_path, _days(45, 55), p, None)
    eq = read_table(tmp_path, "equity")
    assert (eq["day"] == START + timedelta(days=50)).sum() == 6


def test_collect_returns_nonzero_counts_on_normal_day(tmp_path, monkeypatch):
    p = _flat_prices(days=70)
    monkeypatch.setattr(runner, "load_inputs", lambda archive_dir, day, first=None: (p, None))
    counts = runner.collect(tmp_path, START + timedelta(days=45))
    assert counts["paper_equity_rows"] == 6
    again = runner.collect(tmp_path, START + timedelta(days=45))
    assert again["paper_equity_rows"] == 6  # a rerun reports the stored day, not zero


def test_collect_defaults_to_latest_price_date_not_today(tmp_path, monkeypatch):
    p = _flat_prices(days=70)  # last price: START + 69 days, far from any "today"
    monkeypatch.setattr(runner, "load_inputs", lambda archive_dir, day, first=None: (p, None))
    runner.collect(tmp_path)
    eq = read_table(tmp_path / "ops", "equity")
    assert pd.to_datetime(eq["day"]).max().date() == START + timedelta(days=69)
