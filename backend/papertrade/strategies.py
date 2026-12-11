"""Launch strategies for the paper trader. Each chooses entries only; exits live in the runner.

A strategy is `decide(signals, held, free_slots, rng, day) -> list[Order]` plus a frozen config
whose hash is stored with the account: editing parameters later changes the hash, which the gate
report reads as VOID_CONFIG_CHANGED. Docs: docs/specs/2026-12-10-paper-trader-design.md.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta

import numpy as np
import pandas as pd

from papertrade.engine import Order
from papertrade.signals import build_signals  # noqa: F401  (re-exported)

LIMIT_DISCOUNT = 0.03
LIMIT_DAYS = 3
TIGHT_BAND_QUANTILE = 0.25
LOW_EDGE = 0.2


@dataclass(frozen=True)
class StrategyConfig:
    name: str
    params: dict
    max_hold: int

    def hash(self) -> str:
        blob = json.dumps({"name": self.name, "params": self.params, "max_hold": self.max_hold}, sort_keys=True)
        return hashlib.sha256(blob.encode()).hexdigest()[:12]


@dataclass(frozen=True)
class Strategy:
    config: StrategyConfig
    needs_forecasts: bool
    decide: Callable[[pd.DataFrame, set[str], int, np.random.Generator, date], list[Order]]


def make_rng(day: date, name: str) -> np.random.Generator:
    seed = int(hashlib.sha256(f"{day.isoformat()}|{name}".encode()).hexdigest()[:16], 16)
    return np.random.default_rng(seed)


def _buys(items: list[str]) -> list[Order]:
    return [Order(i, "buy") for i in items]


def _open(sig: pd.DataFrame, held: set[str]) -> pd.DataFrame:
    return sig[sig["eligible"] & ~sig.index.isin(held)]


def _hold(sig, held, free, rng, day):
    c = _open(sig, held).sort_values(["cov30"], ascending=False, kind="stable")
    return _buys(list(c.index[:free]))


def _random(sig, held, free, rng, day):
    c = list(_open(sig, held).sort_index().index)
    if not c or free <= 0:
        return []
    pick = rng.choice(len(c), size=min(free, len(c)), replace=False)
    return _buys([c[i] for i in pick])


def _centre(sig, held, free, rng, day):
    c = _open(sig, held)
    c = c[c["q50_ret"] > 0].sort_values("q50_ret", ascending=False, kind="stable")
    return _buys(list(c.index[:free]))


def _reversion_picks(sig, held, free):
    c = _open(sig, held)
    c = c[c["ret3"] < 0].sort_values("ret3", kind="stable")
    return c.iloc[: max(free, 0)]


def _reversion(sig, held, free, rng, day):
    return _buys(list(_reversion_picks(sig, held, free).index))


def _band_edge(sig, held, free, rng, day):
    c = _open(sig, held)
    c = c[c["band_rel"].notna() & c["band_pos"].notna()]
    if c.empty:
        return []
    c = c[(c["band_rel"] <= c["band_rel"].quantile(TIGHT_BAND_QUANTILE)) & (c["band_pos"] <= LOW_EDGE)]
    return _buys(list(c.sort_values("band_pos", kind="stable").index[:free]))


def _limit(sig, held, free, rng, day):
    picks = _reversion_picks(sig, held, free)
    return [
        Order(i, "buy", limit=float(m) * (1 - LIMIT_DISCOUNT), expires=day + timedelta(days=LIMIT_DAYS))
        for i, m in picks["mid"].items()
    ]


def _s(name: str, max_hold: int, needs: bool, fn, **params) -> Strategy:
    return Strategy(StrategyConfig(name, params, max_hold), needs, fn)


STRATEGIES: dict[str, Strategy] = {
    s.config.name: s
    for s in (
        _s("control_hold", 30, False, _hold),
        _s("control_random", 7, False, _random),
        _s("centre_long", 7, True, _centre, horizon=7),
        _s("mean_reversion", 7, False, _reversion, lookback=3),
        _s("band_edge", 7, True, _band_edge, tight_q=TIGHT_BAND_QUANTILE, low_edge=LOW_EDGE),
        _s("limit_patient", 7, False, _limit, lookback=3, discount=LIMIT_DISCOUNT, days=LIMIT_DAYS),
    )
}
