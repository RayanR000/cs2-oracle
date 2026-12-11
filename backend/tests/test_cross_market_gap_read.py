"""The cross-market gap read (docs/research/2026-12-11-cross-market-gap-preregistration.md)."""

from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest
from scripts import cross_market_gap_read as cg

CFG = cg.Config(
    fit_start=date(2026, 1, 1),
    fit_end=date(2026, 2, 28),
    fit_resolved_by=date(2026, 3, 20),
    window_start=date(2026, 3, 1),
    window_dates=20,
)


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    monkeypatch.setattr(cg, "N_BOOT", 200)
    monkeypatch.setattr(cg, "N_PLACEBO", 30)


def _panel(slope: float, n_dates=90, n_items=150, seed=1):
    """Outcomes whose log(actual/mid) has `slope` times the (hidden) gap; the supply ask encodes the gap."""
    rng = np.random.default_rng(seed)
    out, sup = [], []
    for k in range(n_dates):
        d = date(2026, 1, 1) + timedelta(days=k)
        for i in range(n_items):
            b, g = 10.0, rng.normal(0, 0.1)
            for h in (7, 14):
                m = b * np.exp(rng.normal(0, 0.02))
                a = m * np.exp(slope * g + rng.normal(0, 0.05))
                out.append((f"i{i}", d, h, b, m, a, pd.Timestamp(d) + pd.Timedelta(days=h)))
            sup.append((f"i{i}", d, b * np.exp(g)))
    o = pd.DataFrame(out, columns=["s", "d", "h", "b", "m", "a", "resolved_at"])
    return cg.prepare(o, pd.DataFrame(sup, columns=["s", "d", "ask"]))


def test_short_window_is_refused_and_computes_nothing(tmp_path):
    df = _panel(0.3)
    art = cg.freeze(df, tmp_path / "a", CFG)
    res = cg.read(df[df["d"] < date(2026, 3, 10)], art, 7, CFG)
    assert res["refused"] and "REFUSED" in cg.render(res)


def test_freeze_is_one_time_and_recovers_the_slope(tmp_path):
    df = _panel(0.3)
    meta = cg.freeze(df, tmp_path / "a", CFG)
    assert meta["beta"]["7"] == pytest.approx(0.3, abs=0.03)
    with pytest.raises(FileExistsError):
        cg.freeze(df, tmp_path / "a", CFG)


def test_freeze_uses_no_window_row():
    df = _panel(0.3)
    t = df[(df["d"] >= CFG.fit_start) & (df["d"] <= CFG.fit_end)]
    assert t["d"].max() < CFG.window_start


def test_real_signal_passes(tmp_path):
    df = _panel(0.3)
    art = cg.freeze(df, tmp_path / "a", CFG)
    res = cg.read(df, art, 7, CFG)
    assert res["rel_ratio"] < 0.985 and res["placebo_rel"] >= 1.0 and res["verdict"] == "PASS"


def test_no_signal_fails(tmp_path):
    df = _panel(0.0)
    art = cg.freeze(df, tmp_path / "a", CFG)
    assert cg.read(df, art, 7, CFG)["verdict"] == "FAIL"


def test_verdict_needs_every_bar():
    base = {"placebo_rel": 1.01, "rel_ratio": 0.97, "ci_rel": (0.95, 0.99), "dollar_ratio": 0.98, "date_wins": 16}
    assert cg.verdict(base) == "PASS"
    assert cg.verdict({**base, "date_wins": 12}) == "FAIL"
    assert cg.verdict({**base, "ci_rel": (0.95, 1.01)}) == "FAIL"
    assert cg.verdict({**base, "dollar_ratio": 1.01}) == "FAIL"
    assert cg.verdict({**base, "placebo_rel": 0.99}) == "VOID"
