"""Paper-trader account engine: fills, friction, cash conservation."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from backtest.friction import DEFAULT_VENUE, ROUND_TRIP_COST, SPREAD_BY_TIER, actionable_threshold
from backtest.scoring import price_tier
from papertrade.engine import Account, Order, buy_price, sell_proceeds

D0 = date(2026, 11, 1)


def day(n: int) -> date:
    return D0 + timedelta(days=n)


def test_round_trip_cost_matches_actionable_threshold():
    mid = 10.0
    loss = 1 - sell_proceeds(mid) / buy_price(mid)
    # the threshold adds the spread; crossing half on each side compounds it, so it sits just below
    assert loss == pytest.approx(actionable_threshold(price_tier(mid)), abs=0.02)
    assert loss < actionable_threshold(price_tier(mid))


def test_buy_and_sell_use_friction_constants():
    mid = 10.0
    s = SPREAD_BY_TIER[price_tier(mid)]
    assert buy_price(mid) == pytest.approx(mid * (1 + s / 2))
    assert sell_proceeds(mid) == pytest.approx(mid * (1 - s / 2) * (1 - ROUND_TRIP_COST[DEFAULT_VENUE]))


def test_buy_fills_next_day_and_cash_conserved():
    acct = Account("a", cash=1000.0, max_positions=10)
    acct.queue([Order("x", "buy")])
    acct.step(day(1), {"x": 10.0})
    assert "x" in acct.positions
    assert acct.cash == pytest.approx(1000.0 - buy_price(10.0))
    # marked at what a sale would net, not mid
    assert acct.equity() == pytest.approx(1000.0 - buy_price(10.0) + sell_proceeds(10.0))


def test_sell_closes_position_and_records_trade():
    acct = Account("a", cash=1000.0, max_positions=10)
    acct.queue([Order("x", "buy")])
    acct.step(day(1), {"x": 10.0})
    acct.queue([Order("x", "sell")])
    acct.step(day(3), {"x": 11.0})
    assert acct.positions == {}
    assert len(acct.trades) == 1
    t = acct.trades[0]
    assert (t.opened, t.closed, t.days) == (day(1), day(3), 2)
    assert acct.cash == pytest.approx(1000.0 - buy_price(10.0) + sell_proceeds(11.0))


def test_no_overdraft_when_price_above_slot_budget():
    acct = Account("a", cash=100.0, max_positions=20)  # slot budget 5.00
    acct.queue([Order("big", "buy")])
    acct.step(day(1), {"big": 50.0})
    assert acct.positions == {}
    assert acct.cash == 100.0


def test_one_position_per_item():
    acct = Account("a", cash=1000.0, max_positions=10)
    acct.queue([Order("x", "buy"), Order("x", "buy")])
    acct.step(day(1), {"x": 10.0})
    acct.queue([Order("x", "buy")])
    acct.step(day(2), {"x": 10.0})
    assert len(acct.positions) == 1
    assert acct.cash == pytest.approx(1000.0 - buy_price(10.0))


def test_max_positions_respected():
    acct = Account("a", cash=1000.0, max_positions=2)
    acct.queue([Order(k, "buy") for k in "abc"])
    acct.step(day(1), {"a": 10.0, "b": 10.0, "c": 10.0})
    assert len(acct.positions) == 2


def test_missing_price_marks_last_mid_and_does_not_sell():
    acct = Account("a", cash=1000.0, max_positions=10)
    acct.queue([Order("x", "buy")])
    acct.step(day(1), {"x": 10.0})
    acct.queue([Order("x", "sell")])
    acct.step(day(2), {})  # no price today
    assert "x" in acct.positions
    assert acct.equity() == pytest.approx(acct.cash + sell_proceeds(10.0))
    assert len(acct.pending) == 1  # sell stays queued until a price exists


def test_limit_buy_fills_at_limit_when_mid_below():
    acct = Account("a", cash=1000.0, max_positions=10)
    acct.queue([Order("x", "buy", limit=9.7, expires=day(3))])
    acct.step(day(1), {"x": 10.0})
    assert acct.positions == {}
    acct.step(day(2), {"x": 9.5})
    assert acct.positions["x"].cost == pytest.approx(9.7)
    assert acct.cash == pytest.approx(1000.0 - 9.7)


def test_limit_buy_expires():
    acct = Account("a", cash=1000.0, max_positions=10)
    acct.queue([Order("x", "buy", limit=9.0, expires=day(2))])
    acct.step(day(1), {"x": 10.0})
    acct.step(day(3), {"x": 8.0})  # past expiry: must not fill
    assert acct.positions == {}
    assert acct.pending == []
