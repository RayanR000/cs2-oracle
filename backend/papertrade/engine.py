"""Paper-trading account engine: a fill model and a cash-and-positions ledger.

Decide at the close of day t, fill at day t+1's price: orders queued with `queue` are only
touched by the next `step`. Buys cross half the tier spread; sells cross half the spread and pay
the seller commission, so a round trip costs about `ROUND_TRIP_COST + SPREAD_BY_TIER[tier]`
(`backtest.friction.actionable_threshold`). Constants are read from `backtest.friction`, never
copied. Docs: docs/specs/2026-12-10-paper-trader-design.md.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Literal

from backtest.friction import DEFAULT_VENUE, ROUND_TRIP_COST, SPREAD_BY_TIER
from backtest.scoring import price_tier


def _spread(mid: float) -> float:
    return SPREAD_BY_TIER[price_tier(mid)]


def buy_price(mid: float) -> float:
    """What a market buy costs: the ask, half the tier spread above mid."""
    return mid * (1 + _spread(mid) / 2)


def sell_proceeds(mid: float) -> float:
    """What a market sell nets: the bid, half the spread below mid, less the seller commission."""
    return mid * (1 - _spread(mid) / 2) * (1 - ROUND_TRIP_COST[DEFAULT_VENUE])


@dataclass
class Order:
    item: str
    side: Literal["buy", "sell"]
    limit: float | None = None
    expires: date | None = None


@dataclass
class Position:
    item: str
    qty: int
    cost: float
    opened: date


@dataclass
class Trade:
    item: str
    opened: date
    closed: date
    cost: float
    proceeds: float
    days: int


@dataclass
class Account:
    name: str
    cash: float = 10_000.0
    max_positions: int = 20
    positions: dict[str, Position] = field(default_factory=dict)
    pending: list[Order] = field(default_factory=list)
    trades: list[Trade] = field(default_factory=list)
    last_mid: dict[str, float] = field(default_factory=dict)

    def queue(self, orders: list[Order]) -> None:
        self.pending.extend(orders)

    def equity(self) -> float:
        """Cash plus open positions marked at what a sale would net, not at mid."""
        total = self.cash
        for item, pos in self.positions.items():
            mid = self.last_mid.get(item)
            total += sell_proceeds(mid) if mid is not None else pos.cost
        return total

    def step(self, day: date, mids: dict[str, float]) -> None:
        """Fill pending orders against `day`'s mids (sells first), then mark the book."""
        self.last_mid.update(mids)
        keep: list[Order] = []
        for order in (o for o in self.pending if o.side == "sell"):
            mid = mids.get(order.item)
            if order.item not in self.positions:
                continue
            if mid is None:
                keep.append(order)  # no price today: stay queued, never sell at a made-up price
                continue
            self._sell(order.item, day, mid)
        budget = self.equity() / self.max_positions
        for order in (o for o in self.pending if o.side == "buy"):
            if order.expires is not None and day > order.expires:
                continue
            mid = mids.get(order.item)
            if order.item in self.positions or len(self.positions) >= self.max_positions:
                continue
            if mid is None:
                if order.limit is not None:
                    keep.append(order)
                continue
            if order.limit is None:
                price = buy_price(mid)
            elif mid <= order.limit:
                price = order.limit
            else:
                keep.append(order)
                continue
            if price > budget or price > self.cash:
                continue
            self.cash -= price
            self.positions[order.item] = Position(order.item, 1, price, day)
        self.pending = keep

    def _sell(self, item: str, day: date, mid: float) -> None:
        pos = self.positions.pop(item)
        proceeds = sell_proceeds(mid)
        self.cash += proceeds
        self.trades.append(Trade(item, pos.opened, day, pos.cost, proceeds, (day - pos.opened).days))
