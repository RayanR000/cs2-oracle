"""The per-(horizon, tier) feedback replay (docs/research/2026-12-13-tier-feedback-factor-preregistration.md).

Synthetic panels with a known answer: a tier-specific miscalibration must PASS, a level shift that
every tier shares must be KILLED (the tier dimension adds nothing), a row resolved after the
forecast date must never enter the fit, and a thin cell must fall back to the pooled factor. The
harness has to be right before the real window is read once.
"""

from __future__ import annotations

from collections import namedtuple
from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest
from scripts import tier_feedback_replay as tfr

Row = namedtuple("Row", ["forecast_date", "resolved_at", "current_price", "base", "lo", "mid", "hi", "y", "m"])
PRICE = {1: 2.0, 2: 10.0, 3: 50.0}
START = date(2026, 12, 14)
Z80 = 1.2816


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    monkeypatch.setattr(tfr, "N_BOOT", 300)
    monkeypatch.setattr(tfr, "N_PLACEBO", 40)
    monkeypatch.setattr(tfr, "_geometry_floor", lambda: None)  # no geometry cutover in synthetic data
    monkeypatch.setattr(tfr.serve_universe, "established_sql", lambda alias: "TRUE")


def _panel(sigma_of_tier, *, horizon=3, warm=40, n_dates=20, per_cell=150, half=0.2, m=1.0, seed=1):
    """Rows for `warm` dates before START and `n_dates` from it. The published band is mid*(1 +- half*m);
    the actual price is mid*(1 + sigma_tier * N(0,1)). resolved_at = forecast_date + horizon days."""
    rng = np.random.default_rng(seed)
    rows = []
    for k in range(-warm, n_dates):
        d = START + timedelta(days=k)
        for tier in (1, 2, 3):
            z = rng.standard_normal(per_cell)
            for zi in z:
                y = 10.0 * (1 + sigma_of_tier[tier] * zi)
                rows.append(
                    Row(
                        d,
                        d + timedelta(days=horizon),
                        PRICE[tier],
                        PRICE[tier],
                        10.0 * (1 - half * m),
                        10.0,
                        10.0 * (1 + half * m),
                        y,
                        m,
                    )
                )
    return rows


def _reader(rows):
    return lambda sql: rows


# sigma so a +-0.2 band covers ~68 / 80 / 92% in tiers 1 / 2 / 3, marginal ~80%
GRADIENT = {1: 0.2 / 1.0, 2: 0.2 / Z80, 3: 0.2 / 1.75}
FLAT = {1: 0.2 / Z80, 2: 0.2 / Z80, 3: 0.2 / Z80}
SHIFT = {1: 0.2 / 0.6, 2: 0.2 / 0.6, 3: 0.2 / 0.6}  # every tier too narrow by the same amount


def test_a_tier_specific_miscalibration_passes():
    res = tfr.replay_horizon(_reader(_panel(GRADIENT)), 3)
    assert not res["refused"] and res["dates"] == 20
    assert res["cov_served"][1] < 74 and res["cov_served"][3] > 86  # the served band is tilted
    assert abs(res["g_tierless"]) > tfr.BAR_G_PP  # the pooled factor cannot remove it
    cov = res["cov_tiered"]
    for k in ("all", 1, 2, 3):
        assert abs(cov[k] - 80) <= 3, (k, cov)
    assert abs(res["g_tiered"]) <= tfr.BAR_G_PP
    assert res["ratio_tierless"] < 1.0 and res["ratio_tierless_ci"][1] < 1.0
    assert res["verdict"] == "PASS"


def test_a_level_shift_shared_by_every_tier_is_killed():
    """A pooled factor fixes it as well as a tiered one, so the tier dimension adds nothing."""
    res = tfr.replay_horizon(_reader(_panel(SHIFT)), 3)
    assert res["cov_served"]["all"] < 70  # the shift is real
    assert abs(res["cov_tiered"]["all"] - 80) <= 3  # and both online factors repair it
    assert abs(res["cov_tierless"]["all"] - 80) <= 3
    lo, hi = res["ratio_tierless_ci"]
    assert lo <= 1.0 <= hi
    assert res["verdict"] == "KILL"


def test_a_calibrated_flat_panel_is_killed():
    res = tfr.replay_horizon(_reader(_panel(FLAT)), 7)
    assert res["verdict"] == "KILL"


def test_the_placebo_leaves_a_gradient_behind():
    """Permuted tier labels must not repair the gradient the real labels repair."""
    res = tfr.replay_horizon(_reader(_panel(GRADIENT)), 3)
    assert res["placebo_abs_g_mean"] > 3 * abs(res["g_tiered"])
    assert res["placebo_abs_g_p5"] > abs(res["g_tiered"])


def test_void_when_the_placebo_does_not_leave_a_gradient():
    res = {
        "g_tierless": 15.0,
        "g_tiered": 4.0,
        "placebo_abs_g_p5": 3.0,
        "ratio_tierless_ci": (0.9, 0.99),
        "ratio_served_ci": (0.9, 0.99),
        "ratio_served": 0.95,
        "ratio_tierless": 0.95,
        "cov_tiered": {"all": 80, 1: 80, 2: 80, 3: 80},
    }
    assert tfr.verdict(res) == "VOID"


def test_calibration_off_with_a_clear_score_win_is_underpowered_not_pass():
    res = {
        "g_tierless": 15.0,
        "g_tiered": 1.0,
        "placebo_abs_g_p5": 12.0,
        "ratio_tierless_ci": (0.90, 0.97),
        "ratio_served_ci": (0.90, 0.97),
        "ratio_served": 0.93,
        "ratio_tierless": 0.94,
        "cov_tiered": {"all": 73.0, 1: 70.0, 2: 74.0, 3: 76.0},  # fails the +-3pp bar
    }
    assert tfr.verdict(res) == "UNDERPOWERED"


def test_a_tiered_band_that_is_worse_than_tierless_is_killed_not_underpowered():
    res = {
        "g_tierless": 1.0,
        "g_tiered": 1.0,
        "placebo_abs_g_p5": 0.0,
        "ratio_tierless_ci": (1.02, 1.06),  # wholly above 1: the tier dimension hurts
        "ratio_served_ci": (0.9, 0.99),
        "ratio_served": 0.95,
        "ratio_tierless": 1.04,
        "cov_tiered": {"all": 80, 1: 80, 2: 80, 3: 80},
    }
    assert tfr.verdict(res) == "KILL"


def test_identical_bands_are_killed_even_when_the_interval_has_zero_width():
    """Tiered == tierless gives ratio 1.000 with a degenerate interval; float noise must not escape KILL."""
    for horizon in (3, 7):
        res = tfr.replay_horizon(_reader(_panel(FLAT, horizon=horizon)), horizon)
        assert res["verdict"] == "KILL", res


def test_a_short_window_is_refused_and_computes_nothing():
    res = tfr.replay_horizon(_reader(_panel(GRADIENT, n_dates=12)), 3)
    assert res["refused"] and res["dates"] == 12 and res["need"] == 20
    assert "REFUSED" in tfr.render(res)


def test_the_window_is_the_first_twenty_dates_so_later_dates_never_enter():
    short = _panel(GRADIENT, n_dates=20)
    longer = _panel(GRADIENT, n_dates=26)
    a = tfr.replay_horizon(_reader(short), 3)
    b = tfr.replay_horizon(_reader(longer), 3)
    assert a["dates"] == b["dates"] == 20
    assert a["cov_tiered"] == pytest.approx(b["cov_tiered"], nan_ok=True)


def _prepared(rows, horizon=3):
    return tfr.load_panel(_reader(rows), horizon)


def test_lag_rule_a_row_resolved_after_t_never_enters_the_fit():
    rows = _panel(GRADIENT)
    panel = _prepared(rows)
    t = np.datetime64(START + timedelta(days=5), "D")
    tiers = panel["tier"].to_numpy()
    before = tfr.factor_map(panel, t, tiers, tiered=True)
    # a wild miss, forecast long ago (so it is inside the 30-date fit window) but resolved after t
    late = Row(
        START - timedelta(days=2),
        START + timedelta(days=6),
        2.0,
        2.0,
        8.0,
        10.0,
        12.0,
        1000.0,
        1.0,
    )
    panel2 = _prepared(rows + [late] * 400)
    after = tfr.factor_map(panel2, t, panel2["tier"].to_numpy(), tiered=True)
    assert after == before
    # sanity: the same rows DO move the factor once they are resolved
    t_later = np.datetime64(START + timedelta(days=7), "D")
    assert tfr.factor_map(panel2, t_later, panel2["tier"].to_numpy(), tiered=True)[1] > before[1]


def test_a_thin_cell_falls_back_to_the_pooled_factor():
    rows = _panel(GRADIENT, per_cell=150)
    # tier 3 left with a handful of rows per date
    thin = [r for r in rows if r.current_price != PRICE[3]] + [r for r in rows if r.current_price == PRICE[3]][::60]
    panel = _prepared(thin)
    t = np.datetime64(START, "D")
    f = tfr.factor_map(panel, t, panel["tier"].to_numpy(), tiered=True)
    pooled = tfr.factor_map(panel, t, panel["tier"].to_numpy(), tiered=False)
    assert f[3] == pooled[3]  # fallback
    assert f[1] != pooled[1]  # a populated cell keeps its own factor


def test_under_the_minimum_dates_the_band_stays_as_published():
    rows = [r for r in _panel(GRADIENT, warm=3)]
    panel = _prepared(rows)
    t = np.datetime64(START, "D")
    assert tfr.factor_map(panel, t, panel["tier"].to_numpy(), tiered=True) is None


def test_the_factor_is_clamped():
    rows = _panel({1: 5.0, 2: 5.0, 3: 5.0})  # absurdly wide misses
    panel = _prepared(rows)
    t = np.datetime64(START, "D")
    f = tfr.factor_map(panel, t, panel["tier"].to_numpy(), tiered=False)
    assert max(f.values()) == tfr.FACTOR_MAX


def test_band_multiplier_is_scored_against_the_base_band():
    """Rows served at m=2 with half 0.4 have base half 0.2: the replay must read them as the same band."""
    a = _prepared(_panel(GRADIENT, m=1.0))
    b = _prepared(_panel(GRADIENT, m=2.0, half=0.2))
    assert b["bh_hi"].iloc[0] == pytest.approx(a["bh_hi"].iloc[0])
    assert np.allclose(a["r"].to_numpy(), b["r"].to_numpy())


def test_unknown_band_multiplier_rows_are_dropped():
    rows = _panel(GRADIENT)
    # NULL multiplier on/after FEEDBACK_FIRST_SERVED_DATE is unknown -> dropped
    nulled = [r._replace(m=None) for r in rows]
    assert _prepared(nulled).empty


def test_render_and_overall():
    res = tfr.replay_horizon(_reader(_panel(GRADIENT)), 3)
    text = tfr.render(res)
    assert "tiered" in text and "verdict:" in text
    assert tfr.overall({3: "PASS", 7: "PASS"}) == "PASS"
    assert tfr.overall({3: "PASS", 7: "KILL"}) == "KILL"
    assert tfr.overall({3: "PASS"}) == "INCOMPLETE"
    assert tfr.overall({3: "PASS", 7: "UNDERPOWERED"}) == "UNDERPOWERED"
    assert tfr.overall({3: "VOID", 7: "KILL"}) == "VOID"
    assert isinstance(pd.Series([1]).sum(), (int, np.integer))


def test_a_tier_cell_may_narrow_below_the_pooled_floor():
    """Amendment 1: a tier that needs a band under half the base band is not held at FACTOR_MIN."""
    rows = _panel({1: 0.2 / Z80, 2: 0.2 / Z80, 3: 0.02})  # tier 3 needs a factor far below 0.5
    panel = _prepared(rows)
    t = np.datetime64(START, "D")
    f = tfr.factor_map(panel, t, panel["tier"].to_numpy(), tiered=True)
    assert tfr.TIER_FACTOR_MIN <= f[3] < tfr.FACTOR_MIN
    pooled = tfr.factor_map(panel, t, panel["tier"].to_numpy(), tiered=False)
    assert min(pooled.values()) >= tfr.FACTOR_MIN  # the tierless comparator keeps the old floor
