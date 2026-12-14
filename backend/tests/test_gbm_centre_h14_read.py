"""The GBM-centre h=14 read (docs/research/2026-12-09-gbm-centre-h14-preregistration.md).

Synthetic panels with a known answer: a centre that predicts must PASS, a noise centre must be
REFUTED, a flat centre or a mid-window retrain must VOID, and a short or pre-window panel must REFUSE.
"""

from __future__ import annotations

from collections import namedtuple
from datetime import timedelta

import numpy as np
import pytest
from scripts import gbm_centre_h14_read as g

Row = namedtuple(
    "Row",
    ["forecast_date", "item_id", "base_price", "actual_price", "current_price", "predicted_price_mid", "model_version"],
)
N_ITEMS = 300


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    monkeypatch.setattr(g, "N_BOOT", 300)
    monkeypatch.setattr(g, "N_PLACEBO", 60)


def _rows(effect, *, n_dates=20, start=g.WINDOW_START, flat=False, retrain_at=None, seed=1, quote=100.0):
    rng = np.random.default_rng(seed)
    out = []
    for k in range(n_dates):
        d = start + timedelta(days=k)
        mv = "v2" if retrain_at is not None and k >= retrain_at else "v1"
        for i in range(N_ITEMS):
            rh = 0.0 if flat else rng.normal(0, 0.02)
            r = effect * rh + rng.normal(0, 0.03)
            out.append(Row(d, i, 100.0, 100.0 * (1 + r), quote, quote * (1 + rh), mv))
    return out


def _read(rows):
    return lambda sql: rows


def test_a_predictive_centre_passes():
    res = g.read(_read(_rows(effect=1.0)))
    assert not res["refused"] and res["dates"] == 20
    assert res["skill"] > g.BAR_SKILL and res["ci"][0] > 0
    assert res["verdict"] == "PASS"


def test_a_noise_centre_is_refuted_not_voided():
    assert g.read(_read(_rows(effect=0.0)))["verdict"] == "REFUTED"


def test_a_flat_centre_is_void():
    assert g.read(_read(_rows(effect=1.0, flat=True)))["verdict"] == "VOID (centre flat)"


def test_a_retrain_inside_the_window_is_void():
    res = g.read(_read(_rows(effect=1.0, retrain_at=10)))
    assert res["verdict"] == "VOID (model changed in window)"


def test_short_window_is_refused():
    res = g.read(_read(_rows(effect=1.0, n_dates=19)))
    assert res == {"refused": True, "dates": 19, "need": 20}


def test_dates_before_the_window_never_enter():
    early = _rows(effect=1.0, n_dates=20, start=g.WINDOW_START - timedelta(days=30))
    assert g.read(_read(early))["refused"]


def test_only_the_first_20_dates_are_read():
    a = g.read(_read(_rows(effect=1.0, n_dates=20)))
    b = g.read(
        _read(
            _rows(effect=1.0, n_dates=20)
            + _rows(effect=0.0, n_dates=5, start=g.WINDOW_START + timedelta(days=20), seed=9)
        )
    )
    assert a["skill"] == b["skill"] and b["last"] == a["last"]


def test_r_hat_is_read_off_the_quote_not_the_base():
    """A centre on a quote 5% off the base must score identically to one on the base itself."""
    on_base = g.read(_read(_rows(effect=1.0)))
    on_quote = g.read(_read(_rows(effect=1.0, quote=105.0)))
    assert on_base["skill"] == pytest.approx(on_quote["skill"])
