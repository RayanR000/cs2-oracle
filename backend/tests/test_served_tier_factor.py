"""The served per-(horizon, tier) factor (docs/research/2026-12-13-tier-feedback-factor-preregistration.md).

The replay's `factor_map` is the reference: the live estimator must return exactly its numbers on the
same panel, honour the lag rule, and the forecaster must scale each row by its own tier's factor
while leaving the band byte-identical when there are no tier factors.
"""

from __future__ import annotations

from datetime import timedelta

import numpy as np
import pandas as pd
import pytest
from models import served_recalibration as sr
from models.forecaster import ItemForecaster
from scripts import tier_feedback_replay as tfr

from tests.test_tier_feedback_replay import GRADIENT, START, Row, _panel, _reader


@pytest.fixture(autouse=True)
def _no_geometry_floor(monkeypatch):
    monkeypatch.setattr(tfr, "_geometry_floor", lambda: None)
    monkeypatch.setattr(tfr.serve_universe, "established_sql", lambda alias: "TRUE")
    monkeypatch.setattr(tfr, "TIER_FACTOR_MIN", sr.TIER_FACTOR_MIN)  # served floor differs from the prereg's


def _live_frame(rows: list[Row], horizon: int) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "forecast_date": [r.forecast_date for r in rows],
            "resolved_at": [r.resolved_at for r in rows],
            "horizon_days": horizon,
            "price_tier": [sr.price_tier(r.current_price) for r in rows],
            "predicted_price_low": [r.lo for r in rows],
            "predicted_price_mid": [r.mid for r in rows],
            "predicted_price_high": [r.hi for r in rows],
            "actual_price": [r.y for r in rows],
            "band_multiplier": [r.m for r in rows],
        }
    )


def test_matches_the_replay_factor_map_on_every_window_date():
    rows = _panel(GRADIENT, n_dates=12, per_cell=120)
    ref_panel = tfr.load_panel(_reader(rows), 3)
    live = _live_frame(rows, 3)
    for k in range(0, 12, 3):
        t = START + timedelta(days=k)
        ref = tfr.factor_map(ref_panel, np.datetime64(t, "D"), ref_panel["tier"].to_numpy(), tiered=True)
        got = sr.tier_factors_from_panel(live, [3], as_of=t).get(3)
        assert got == pytest.approx(ref), (t, got, ref)


def test_a_row_resolved_after_as_of_never_enters():
    rows = _panel(GRADIENT, n_dates=6, per_cell=120)
    live = _live_frame(rows, 3)
    t = START + timedelta(days=3)
    before = sr.tier_factors_from_panel(live, [3], as_of=t)[3]
    late = live.copy()
    late.loc[late["forecast_date"] == t - timedelta(days=3), "resolved_at"] = t + timedelta(days=1)
    after = sr.tier_factors_from_panel(late, [3], as_of=t)[3]
    assert after != before  # that date left the visible window


def test_a_thin_horizon_is_omitted_and_a_thin_cell_falls_back_to_pooled():
    rows = _panel(GRADIENT, n_dates=10, per_cell=120)
    live = _live_frame(rows, 3)
    assert sr.tier_factors_from_panel(live, [3], as_of=START - timedelta(days=39)) == {}  # < MIN_FEEDBACK_DATES
    thin = live[(live["price_tier"] != 3) | (np.arange(len(live)) % 40 == 0)]
    cell = sr.tier_factors_from_panel(thin, [3], as_of=START + timedelta(days=9))[3]
    assert cell[3] == cell[4] == cell[5]  # tier 3 under the 200-row guard -> pooled, like tiers 4-5


def test_tier_factors_follow_the_gradient():
    rows = _panel(GRADIENT, n_dates=10, per_cell=150)
    cell = sr.tier_factors_from_panel(_live_frame(rows, 3), [3], as_of=START + timedelta(days=9))[3]
    assert cell[1] > cell[2] > cell[3]  # narrow tier widens, wide tier narrows


# --- forecaster seam ----------------------------------------------------------------------------


def _f(tmp_path):
    return ItemForecaster(serving_reads=True, model_dir=str(tmp_path))


def test_multipliers_none_without_tier_factors(tmp_path):
    assert _f(tmp_path).served_tier_multipliers(3, [2.0, 30.0]) is None


def test_multipliers_cut_on_serve_time_tier_and_tier_zero_keeps_scalar(tmp_path):
    f = _f(tmp_path)
    f.served_coverage_factor = {3: 0.8}
    f.served_tier_factor = {3: {1: 1.3, 2: 1.0, 3: 0.4, 4: 0.9, 5: 0.9}}
    got = f.served_tier_multipliers(3, [0.5, 2.0, 10.0, 50.0, 150.0])
    assert got.tolist() == [0.8, 1.3, 1.0, 0.4, 0.9]


def test_multipliers_reclamp_and_survive_nan(tmp_path):
    f = _f(tmp_path)
    f.served_tier_factor = {3: {1: 99.0, 2: float("nan"), 3: 0.01, 4: 1.0, 5: 1.0}}
    got = f.served_tier_multipliers(3, [2.0, 10.0, 50.0])
    assert got.tolist() == [sr.FACTOR_MAX, 1.0, sr.TIER_FACTOR_MIN]


def test_blended_multiplier_accepts_per_row_factors():
    prior = {"mask": np.array([True, False, True]), "band_mult": np.array([1.0, np.nan, np.nan])}
    out = ItemForecaster._blended_band_multiplier(np.array([0.6, 0.8, 1.2]), prior, 0.15)
    assert out == pytest.approx([0.85 * 0.6 + 0.15 * 1.0, 0.8, 1.2])  # unknown prior read as the row's own
    scalar = ItemForecaster._blended_band_multiplier(0.6, prior, 0.15)
    assert scalar == pytest.approx([0.85 * 0.6 + 0.15 * 1.0, 0.6, 0.6])
