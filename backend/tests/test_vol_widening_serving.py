"""Serving layer for the market-wide vol widening: parity with the frozen instrument, widen-only, off by default."""

from datetime import date

import numpy as np
import pandas as pd

from models import vol_widening
from models.forecaster import ItemForecaster
from scripts import vol_widening_read as read


def _panel(n_days=300, n_items=30, shock_from=None, seed=0):
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2026-01-01", periods=n_days, freq="D")
    vol = np.full(n_days, 0.01)
    if shock_from is not None:
        vol[shock_from:] = 0.05
    r = rng.normal(0, 1, (n_days, n_items)) * vol[:, None]
    return pd.DataFrame(10 * np.exp(np.cumsum(r, axis=0)), index=idx, columns=[f"i{k}" for k in range(n_items)])


def test_signal_matches_frozen_instrument():
    px = _panel(shock_from=250)
    pd.testing.assert_series_equal(vol_widening.compute_rel(px), read.compute_rel(px))


def test_scale_is_widen_only_and_capped():
    assert vol_widening.scale_from_rel(0.4) == 1.0
    assert vol_widening.scale_from_rel(1.2) == 1.2
    assert vol_widening.scale_from_rel(5.0) == 1.6
    assert vol_widening.scale_from_rel(float("nan")) == 1.0
    assert vol_widening.scale_from_rel(None) == 1.0


def test_shock_raises_scale_calm_does_not():
    calm = vol_widening.compute_rel(_panel()).dropna().iloc[-1]
    shock = vol_widening.compute_rel(_panel(shock_from=270)).dropna().iloc[-1]
    assert vol_widening.scale_from_rel(calm) < 1.15
    assert vol_widening.scale_from_rel(shock) > 1.3


def test_failure_serves_unwidened(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("archive unreadable")

    monkeypatch.setattr(vol_widening, "load_recent_panel", boom)
    assert vol_widening.served_scale(date(2026, 12, 20)) == 1.0


def test_flag_off_by_default_and_needs_serving_reads():
    assert ItemForecaster.VOL_WIDENING is False
    f = ItemForecaster.__new__(ItemForecaster)
    f.serving_reads = True
    assert f.served_vol_widening(date(2026, 12, 20)) == 1.0
    f.VOL_WIDENING = True
    f.serving_reads = False
    assert f.served_vol_widening(date(2026, 12, 20)) == 1.0
