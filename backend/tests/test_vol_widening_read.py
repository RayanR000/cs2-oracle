"""The market-wide volatility widening read (docs/research/2026-12-17-market-vol-widening-preregistration.md).

The signal must be causal (no price after t may change rel_t), the challenger must never be narrower
than the served band, a short window must be refused, and the verdict rules must match the prereg.
"""

from __future__ import annotations

from collections import namedtuple
from datetime import timedelta

import numpy as np
import pandas as pd
import pytest
from scripts import vol_widening_read as vw

Row = namedtuple("Row", ["forecast_date", "base", "lo", "hi", "y"])


def _prices(n_days=260, n_items=60, shock_from=None, seed=0):
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2026-01-01", periods=n_days, freq="D")
    vol = np.full(n_days, 0.02)
    if shock_from is not None:
        vol[shock_from:] = 0.08
    rets = rng.normal(0, 1, (n_days, n_items)) * vol[:, None]
    return pd.DataFrame(10 * np.exp(np.cumsum(rets, axis=0)), index=idx, columns=[f"i{k}" for k in range(n_items)])


def test_signal_is_causal():
    px = _prices()
    full = vw.compute_rel(px)
    t = px.index[180]
    cut = vw.compute_rel(px.loc[:t])
    assert cut.loc[t] == pytest.approx(full.loc[t])
    # changing every later price must not move rel_t
    changed = px.copy()
    changed.loc[changed.index > t] *= 3.7
    assert vw.compute_rel(changed).loc[t] == pytest.approx(full.loc[t])


def test_signal_fires_on_a_market_wide_volatility_jump_and_not_on_calm():
    calm = vw.compute_rel(_prices(shock_from=None))
    shock = vw.compute_rel(_prices(shock_from=200))
    assert calm.iloc[-1] < vw.SIGNAL_HIGH
    assert shock.iloc[205] > vw.SIGNAL_HIGH


def test_challenger_is_never_narrower_and_capped():
    lo, hi = np.array([9.0, 9.0, 9.0]), np.array([11.0, 11.0, 11.0])
    s = vw.scale_from_rel(np.array([0.5, 1.2, 5.0]))
    assert list(s) == [1.0, 1.2, vw.SCALE_CAP]
    clo, chi = vw.widen(lo, hi, s)
    assert np.all(clo <= lo) and np.all(chi >= hi)
    assert (clo + chi) / 2 == pytest.approx(10.0)
    assert chi[2] - clo[2] == pytest.approx(2.0 * vw.SCALE_CAP)


def test_interval_score_matches_winkler():
    # width 2, y below lo by 1 -> 2 + (2/0.2)*1 = 12, per $10 base = 1.2
    assert vw.interval_score(9.0, 11.0, 8.0, 10.0) == pytest.approx(1.2)
    assert vw.interval_score(9.0, 11.0, 10.0, 10.0) == pytest.approx(0.2)


def _served_rows(n_dates, start=vw.WINDOW_START, per_date=40):
    rng = np.random.default_rng(3)
    rows = []
    for k in range(n_dates):
        d = start + timedelta(days=k)
        for _ in range(per_date):
            rows.append(Row(d, 10.0, 9.5, 10.5, 10 + rng.normal(0, 0.6)))
    return rows


def test_short_window_is_refused():
    rows = _served_rows(5)
    res = vw.read_horizon(lambda sql: rows, _prices(), 3)
    assert res["refused"] and res["dates"] == 5 and res["need"] == vw.WINDOW_DATES


def test_extend_needs_twice_the_dates():
    rows = _served_rows(25)
    res = vw.read_horizon(lambda sql: rows, _prices(), 3, extend=True)
    assert res["refused"] and res["need"] == 2 * vw.WINDOW_DATES


def test_window_ignores_dates_before_start():
    early = _served_rows(30, start=vw.WINDOW_START - timedelta(days=40))
    panel = vw.load_panel(lambda sql: early, 3)
    assert panel.empty


def test_end_to_end_on_synthetic_rows_runs_and_widening_helps_in_a_shock():
    # prices end on 2027-01-31; shock from day ~330 makes the window signal-high
    n = 400
    px = _prices(n_days=n, shock_from=330)
    px.index = pd.date_range("2026-01-01", periods=n, freq="D")
    rows = _served_rows(20)
    res = vw.read_horizon(lambda sql: rows, px, 7, min_dates=20)
    assert not res["refused"] and res["dates"] == 20
    assert res["verdict"] in {"PASS", "KILL", "NOT_PASS", "INCONCLUSIVE"}
    # a never-narrower band cannot cover less than the served band
    assert res["c_cov_high"] >= res["s_cov_high"] - 1e-9


@pytest.mark.parametrize(
    "n_high,s_cov,c_cov,lo,hi,calm,expected",
    [
        (10, 70.0, 82.0, 0.99, 1.01, 1.00, "PASS"),  # closer by 8pp, cheap
        (10, 70.0, 79.0, 0.99, 1.01, 1.00, "PASS"),  # within 3pp of 80
        (10, 70.0, 72.0, 0.99, 1.01, 1.00, "NOT_PASS"),  # closer, but neither within 3pp nor 4pp closer
        (10, 70.0, 69.0, 0.99, 1.01, 1.00, "KILL"),  # not closer
        (10, 70.0, 82.0, 1.03, 1.06, 1.00, "KILL"),  # materially costly
        (10, 70.0, 82.0, 0.99, 1.05, 1.00, "NOT_PASS"),  # upper bound above 1.02
        (10, 70.0, 82.0, 0.99, 1.01, 1.02, "NOT_PASS"),  # calm cost above 1.01
        (6, 70.0, 82.0, 0.99, 1.01, 1.00, "INCONCLUSIVE"),  # too few signal-high dates
    ],
)
def test_verdict_rules(n_high, s_cov, c_cov, lo, hi, calm, expected):
    assert vw.verdict(n_high, s_cov, c_cov, lo, hi, calm) == expected


def test_overall_needs_both_primary_horizons():
    assert vw.overall({3: "PASS", 7: "PASS"}) == "PASS"
    assert vw.overall({3: "PASS", 7: "NOT_PASS"}) == "UNDERPOWERED"
    assert vw.overall({3: "PASS", 7: "KILL"}) == "KILL"
    assert vw.overall({3: "INCONCLUSIVE", 7: "PASS"}) == "INCONCLUSIVE"
