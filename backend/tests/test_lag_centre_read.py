"""The lag-centre read (docs/research/2026-12-07-lag-centre-preregistration.md).

Synthetic panels with a known answer: a real lag effect must PASS, a null must be REFUTED (not voided),
a flat feature must VOID, and a short window must be REFUSED.
"""

from __future__ import annotations

from collections import namedtuple
from datetime import timedelta

import numpy as np
import pandas as pd
import pytest
from scripts import lag_centre_read as lcr

Row = namedtuple("Row", ["forecast_date", "slug", "base_price", "actual_price"])
N_ITEMS = 400


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    monkeypatch.setattr(lcr, "N_BOOT", 300)
    monkeypatch.setattr(lcr, "N_PLACEBO", 60)


def _world(effect, *, n_dates=20, start=lcr.WINDOW_START, flat=False, seed=1):
    """Outcome rows and a price reader. Each (item, date) is its own slug: obs [100, 100, 100(1+x)] so
    f = x exactly; the realised return is effect * x plus noise."""
    rng = np.random.default_rng(seed)
    rows, prices = [], []
    for k in range(n_dates):
        d = start + timedelta(days=k)
        for i in range(N_ITEMS):
            x = 0.0 if flat else (rng.normal(0, 0.012) if rng.random() < 0.1 else 0.0)
            slug = f"i{i}_{k}"
            for back, mult in ((2, 1.0), (1, 1.0), (0, 1 + x)):
                prices.append((slug, "aggregator_buff163", pd.Timestamp(d - timedelta(days=back)), 100.0 * mult))
            r = effect * x + rng.normal(0, 0.03)
            rows.append(Row(d, slug, 100.0, 100.0 * (1 + r)))
    long = pd.DataFrame(prices, columns=["slug", "source", "day", "p"])
    return (lambda sql: rows), (lambda panel: long)


def test_a_real_lag_effect_passes():
    read, prices = _world(effect=1.2)
    res = lcr.read_horizon(read, prices, 7)
    assert not res["refused"] and res["dates"] == 20
    assert res["skill"] > 0.005 and res["ci"][0] > 0
    assert res["verdict"] == "PASS"


def test_a_null_is_refuted_not_voided():
    read, prices = _world(effect=0.0)
    res = lcr.read_horizon(read, prices, 7)
    assert res["verdict"] == "REFUTED"


def test_a_flat_feature_is_void():
    read, prices = _world(effect=1.2, flat=True)
    res = lcr.read_horizon(read, prices, 14)
    assert res["verdict"] == "VOID (feature flat)"


def test_a_positive_placebo_voids_the_run():
    plc = np.full(50, 0.02)
    assert lcr.verdict(0.03, 0.02, (0.03, 0.03), plc, 0.2) == "VOID (placebo)"
    assert lcr.verdict(0.03, 0.02, (0.03, 0.03), np.full(50, -0.01), 0.2) == "PASS"


def test_a_short_window_is_refused():
    read, prices = _world(effect=1.2, n_dates=19)
    res = lcr.read_horizon(read, prices, 7)
    assert res["refused"] and res["dates"] == 19
    assert "REFUSED" in lcr.render(res)


def test_dates_before_the_window_start_never_enter():
    early = lcr.WINDOW_START - timedelta(days=40)
    read, prices = _world(effect=1.2, n_dates=25, start=early)
    assert lcr.read_horizon(read, prices, 7)["refused"]


def test_the_window_is_the_first_twenty_dates():
    read, prices = _world(effect=1.2, n_dates=30)
    a = lcr.read_horizon(read, prices, 7)
    assert a["dates"] == 20
    assert a == lcr.read_horizon(read, prices, 7)  # a re-run returns the same answer


def test_lag_feature_is_the_latest_over_the_three_obs_median():
    d = pd.Timestamp("2026-12-10")
    df = pd.DataFrame(
        {
            "slug": ["a"] * 3,
            "source": ["s"] * 3,
            "day": [d - pd.Timedelta(days=2), d - pd.Timedelta(days=1), d],
            "p": [100.0, 100.0, 110.0],
        }
    )
    f = lcr.lag_feature(df)
    assert f["f"].iloc[0] == pytest.approx(0.10)


def test_overall_needs_both_primaries():
    assert lcr.overall({7: "PASS", 14: "PASS"}) == "PASS (both primaries)"
    assert lcr.overall({7: "PASS", 14: "REFUTED"}) == "PARTIAL"
    assert lcr.overall({7: "REFUTED", 14: "REFUTED"}) == "REFUTED"
    assert lcr.overall({7: "PASS", 14: "VOID (placebo)"}) == "NO VERDICT"
