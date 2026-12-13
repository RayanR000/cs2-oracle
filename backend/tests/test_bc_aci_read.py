"""The BC-ACI read (docs/research/2026-12-12-bias-corrected-aci-preregistration.md).

Synthetic panels with a known answer. The lag rule, the dead zone, the placebo, the refusal guard and
the verdict logic have to be right before the real panel is read once.
"""

from __future__ import annotations

from collections import namedtuple
from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest
from scripts import bc_aci_read as bc

Row = namedtuple("Row", ["forecast_date", "resolved_at", "b", "a", "lo", "hi"])
H = 3
START = date(2026, 9, 1)


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    monkeypatch.setattr(bc, "N_BOOT", 200)
    monkeypatch.setattr(bc, "N_PLACEBO", 20)
    monkeypatch.setattr(bc, "WINDOW_START", date(2026, 10, 15))


def _panel(bias_of_day, *, n_days=70, per_day=300, seed=1, sigma=0.5, shock=None):
    """Rows over n_days. Band is 10 +/- 1 (hw 1); actual = 10 + bias(day) + sigma-noise. Resolves h days later."""
    rng = np.random.default_rng(seed)
    rows = []
    for k in range(n_days):
        d = START + timedelta(days=k)
        bias = bias_of_day(k)
        price = rng.choice([2.0, 10.0, 50.0], size=per_day)
        for p in price:
            a = 10 + bias + rng.normal(0, sigma)
            rows.append(Row(d, d + timedelta(days=H), float(p), a, 9.0, 11.0))
    return bc.prepare(
        pd.DataFrame(rows, columns=list(Row._fields)).rename(columns={"forecast_date": "fd", "resolved_at": "rd"})
    )


def test_u_is_normalised_to_served_half_width():
    df = bc.prepare(pd.DataFrame([(START, START, 5.0, 12.0, 9.0, 11.0)], columns=["fd", "rd", "b", "a", "lo", "hi"]))
    assert df["u"].iloc[0] == pytest.approx(2.0)  # (12 - 10) / 1: outside the served band


def test_lag_rule_unresolved_rows_never_enter_state():
    """A huge residual that resolves only after t must not move anything issued at t."""
    base = _panel(lambda k: 0.0, n_days=30)
    poisoned = base.copy()
    last = poisoned["fd"].max()
    mask = poisoned["fd"] == last
    poisoned.loc[mask, "a"] = 1000.0
    poisoned["u"] = (poisoned["a"] - poisoned["m"]) / poisoned["hw"]
    poisoned.loc[mask, "rd"] = last + timedelta(days=60)  # resolves far in the future
    a, b = bc.replay(base), bc.replay(poisoned)
    # issued parameters on every date up to and including `last` are identical: the poison is not usable yet
    cols = ["q_aci", "q_bc", "shift_bc"]
    pd.testing.assert_frame_equal(a[cols].reset_index(drop=True), b[cols].reset_index(drop=True))


def test_no_issue_before_initialisation():
    iss = bc.replay(_panel(lambda k: 0.0, n_days=40))
    assert not iss["initialised"].iloc[0]
    assert iss["initialised"].iloc[-1]
    assert iss.loc[~iss["initialised"], "fd"].max() < iss.loc[iss["initialised"], "fd"].min()


def test_calibrated_null_does_not_activate_and_equals_aci():
    res = bc.read_panel(_panel(lambda k: 0.0), 3)
    assert not res["refused"]
    assert res["active_share"] < bc.MIN_ACTIVE_SHARE
    assert res["verdict"] == "NOT_EXERCISED"
    assert res["ratio_aci"] == pytest.approx(1.0, abs=1e-9)


def test_persistent_bias_activates_the_correction_and_beats_aci():
    # an actual level offset of +1.5 hw appears on day 20 and stays: ACI widens, BC-ACI re-centres
    panel = _panel(lambda k: 1.5 if k >= 20 else 0.0, n_days=75)
    res = bc.read_panel(panel, 3)
    assert not res["refused"]
    assert res["active_share"] > 0.5
    assert res["mean_shift"] > 0.5
    assert res["ratio_aci"] < 1.0
    assert res["placebo_ratio"] > res["ratio_aci"]  # permuting the shifts destroys the gain


def test_refuses_with_too_few_window_dates():
    res = bc.read_panel(_panel(lambda k: 0.0, n_days=36), 3)
    assert res["refused"]
    assert res["n_dates"] < bc.WINDOW_DATES
    assert "REFUSED" in bc.render(res)


def test_window_is_the_first_n_dates_so_later_dates_do_not_change_the_answer():
    long = _panel(lambda k: 1.5 if k >= 20 else 0.0, n_days=75)
    short = long[long["fd"] <= START + timedelta(days=66)]
    a, b = bc.read_panel(long, 3), bc.read_panel(short, 3)
    assert a["ratio_aci"] == pytest.approx(b["ratio_aci"])
    assert a["cov_m"] == pytest.approx(b["cov_m"])


def _res(**kw):
    base = dict(
        active_share=0.8,
        placebo_ratio=1.05,
        cov_m=80.0,
        ci_aci=(0.90, 0.97),
        ci_served=(0.85, 0.95),
        ratio_served=0.90,
        ratio_aci=0.95,
        gap_m=2.0,
        gap_s=3.0,
        wins=17,
    )
    return base | kw


def test_verdict_pass_and_each_failure():
    assert bc.verdict(_res(), 3) == "PASS"
    assert bc.verdict(_res(active_share=0.1), 3) == "NOT_EXERCISED"
    assert bc.verdict(_res(placebo_ratio=0.97), 3) == "VOID"
    assert bc.verdict(_res(cov_m=70.0), 3) == "KILL"
    assert bc.verdict(_res(ci_aci=(0.95, 1.02)), 3) == "KILL"
    assert bc.verdict(_res(wins=10), 3) == "UNDERPOWERED"
    assert bc.verdict(_res(ratio_served=0.99), 3) == "UNDERPOWERED"
    assert bc.verdict(_res(gap_m=6.0), 3) == "UNDERPOWERED"
    assert bc.verdict(_res(cov_m=84.0), 30) == "PASS"  # +-5pp at h=30
    assert bc.verdict(_res(cov_m=84.0), 3) == "KILL"  # +-3pp elsewhere
