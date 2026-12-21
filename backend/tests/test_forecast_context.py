"""forecast_context: tier, trailing served coverage, volatility flag. Read-only, no lookahead."""

from __future__ import annotations

import math
from collections import namedtuple
from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest
from forecast_context import CONTEXT_KEYS, annotate_rows, compute_context, load_outcomes, tier_of

FD = date(2026, 12, 20)


def _outcomes(n_dates=20, rows_per_date=30, hit_rate=0.7, move=0.02, price=10.0, last_days_move=None, horizon=3):
    """One resolved date per day ending 3 days before FD (target_date < FD)."""
    recs = []
    for i in range(n_dates):
        d = FD - timedelta(days=3 + (n_dates - 1 - i))
        mv = move if (last_days_move is None or i < n_dates - 14) else last_days_move
        for j in range(rows_per_date):
            hit = 1 if (j / rows_per_date) < hit_rate else 0
            recs.append(
                dict(
                    forecast_date=d,
                    target_date=pd.Timestamp(d) + pd.Timedelta(days=3),
                    horizon_days=horizon,
                    current_price=price,
                    actual_price=price * math.exp(mv),
                    in_interval=hit,
                )
            )
    return pd.DataFrame(recs)


def test_tier_edges():
    assert tier_of(0.99) is None
    assert tier_of(1.0) == "T1"
    assert tier_of(4.99) == "T1"
    assert tier_of(5.0) == "T2"
    assert tier_of(20.0) == "T3"
    assert tier_of(100.0) == "T4"
    assert tier_of(float("nan")) is None
    assert tier_of(None) is None


def test_coverage_pooled_last_14_dates():
    o = _outcomes(n_dates=20, rows_per_date=30, hit_rate=0.7)
    c = compute_context(o, FD, 3, "T2")
    assert c.tier == "T2"
    assert c.coverage_n == 14 * 30
    assert c.measured_coverage_14d == pytest.approx(70.0, abs=2.0)


def test_no_lookahead():
    o = _outcomes()
    base = compute_context(o, FD, 3, "T2")
    extra = pd.DataFrame(
        [
            dict(
                forecast_date=FD - timedelta(days=1),
                target_date=pd.Timestamp(FD),
                horizon_days=3,
                current_price=10.0,
                actual_price=1.0,
                in_interval=0,
            )
        ]
        * 500
    )
    c = compute_context(pd.concat([o, extra], ignore_index=True), FD, 3, "T2")
    assert c.measured_coverage_14d == base.measured_coverage_14d
    assert c.coverage_n == base.coverage_n


def test_refuses_under_7_dates_or_200_rows():
    few_dates = compute_context(_outcomes(n_dates=6, rows_per_date=100), FD, 3, "T2")
    few_rows = compute_context(_outcomes(n_dates=20, rows_per_date=5), FD, 3, "T2")
    for c in (few_dates, few_rows):
        assert c.tier == "T2"
        assert c.measured_coverage_14d is None
        assert c.coverage_n is None


def test_other_horizon_and_tier_excluded():
    o = _outcomes(price=10.0, horizon=7)
    assert compute_context(o, FD, 3, "T2").measured_coverage_14d is None
    assert compute_context(_outcomes(price=10.0), FD, 3, "T3").measured_coverage_14d is None


def test_vol_ratio_and_flag():
    hot = compute_context(_outcomes(n_dates=70, move=0.01, last_days_move=0.02), FD, 3, "T2")
    assert hot.vol_ratio == pytest.approx(2.0, rel=0.05)
    assert hot.vol_flag is True
    calm = compute_context(_outcomes(n_dates=70, move=0.01), FD, 3, "T2")
    assert calm.vol_ratio == pytest.approx(1.0, rel=0.05)
    assert calm.vol_flag is False


def test_zero_baseline_gives_null_flag():
    c = compute_context(_outcomes(n_dates=70, move=0.0, last_days_move=0.02), FD, 3, "T2")
    assert c.vol_ratio is None
    assert c.vol_flag is None


def test_bad_rows_ignored():
    o = _outcomes()
    bad = pd.DataFrame(
        [
            dict(
                forecast_date=FD - timedelta(days=4),
                target_date=pd.Timestamp(FD - timedelta(days=1)),
                horizon_days=3,
                current_price=10.0,
                actual_price=10.0,
                in_interval=None,
            ),
            dict(
                forecast_date=FD - timedelta(days=4),
                target_date=pd.Timestamp(FD - timedelta(days=1)),
                horizon_days=3,
                current_price=10.0,
                actual_price=0.0,
                in_interval=1,
            ),
            dict(
                forecast_date=FD - timedelta(days=4),
                target_date=pd.Timestamp(FD - timedelta(days=1)),
                horizon_days=3,
                current_price=0.0,
                actual_price=5.0,
                in_interval=1,
            ),
        ]
    )
    c = compute_context(pd.concat([o, bad], ignore_index=True), FD, 3, "T2")
    ref = compute_context(o, FD, 3, "T2")
    assert c.coverage_n == ref.coverage_n
    assert not np.isnan(c.measured_coverage_14d)


# ---- Task 2: load + annotate ----
_Row = namedtuple(
    "Row", ["forecast_date", "target_date", "horizon_days", "current_price", "actual_price", "in_interval"]
)


def _row(price=10.0, h=3):
    return {"item_id": 1, "forecast_date": FD, "horizon_days": h, "current_price": price}


def test_annotate_sets_all_five_keys():
    out = annotate_rows([_row()], _outcomes().assign(tier="T2"))
    assert set(CONTEXT_KEYS) <= set(out[0])
    assert out[0]["tier"] == "T2"
    assert out[0]["measured_coverage_14d"] == pytest.approx(70.0, abs=2.0)


def test_annotate_sub_dollar_row_is_all_null():
    out = annotate_rows([_row(price=0.5)], _outcomes())
    assert all(out[0][k] is None for k in CONTEXT_KEYS)


def test_annotate_empty_outcomes_all_null():
    out = annotate_rows([_row()], load_outcomes(lambda sql: []))
    assert set(CONTEXT_KEYS) <= set(out[0])
    assert out[0]["tier"] == "T2"
    assert out[0]["measured_coverage_14d"] is None


def test_load_outcomes_builds_tier_column():
    rows = [_Row(FD - timedelta(days=5), FD - timedelta(days=2), 3, 50.0, 51.0, 1)]
    df = load_outcomes(lambda sql: rows)
    assert list(df["tier"]) == ["T3"]


def test_annotate_never_raises_on_bad_row():
    out = annotate_rows([{"item_id": 1, "forecast_date": FD, "horizon_days": 3}, _row()], _outcomes())
    assert out[0]["tier"] is None
    assert out[1]["tier"] == "T2"


def test_load_outcomes_drops_excluded_forecast_dates():
    """Frozen-quote dates the scored panel excludes must not enter the disclosed coverage."""
    rows = [
        _Row(date(2026, 7, 19), pd.Timestamp("2026-07-22"), 3, 10.0, 10.5, 1),  # excluded by backtest.scoring
        _Row(date(2026, 12, 10), pd.Timestamp("2026-12-13"), 3, 10.0, 10.5, 1),
    ]
    df = load_outcomes(lambda sql: rows)
    assert [d.date() for d in df["forecast_date"]] == [date(2026, 12, 10)]


def test_load_outcomes_failure_returns_none():
    """A failed load is distinguishable from 'no history', so the caller can skip annotation."""

    def boom(sql):
        raise RuntimeError("no table")

    assert load_outcomes(boom) is None
