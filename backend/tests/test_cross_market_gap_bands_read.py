"""The gap-by-price-band read (docs/research/2026-12-12-gap-by-price-band-preregistration.md)."""

from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest
from scripts import cross_market_gap_bands_read as gb
from scripts import cross_market_gap_read as cg

from tests.test_cross_market_gap_read import CFG

PRICES = {"cheap": 3.0, "mid": 10.0, "dear": 40.0}


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    monkeypatch.setattr(cg, "N_BOOT", 200)
    monkeypatch.setattr(cg, "N_PLACEBO", 30)


def _panel(slopes: dict, listings=50, n_dates=90, per_band=120, seed=2):
    rng = np.random.default_rng(seed)
    out, sup = [], []
    for k in range(n_dates):
        d = date(2026, 1, 1) + timedelta(days=k)
        for band, b in PRICES.items():
            for i in range(per_band):
                g = rng.normal(0, 0.1)
                m = b * np.exp(rng.normal(0, 0.02))
                a = m * np.exp(slopes[band] * g + rng.normal(0, 0.05))
                slug = f"{band}{i}"
                for h in (7, 14):
                    out.append((slug, d, h, b, m, a, pd.Timestamp(d) + pd.Timedelta(days=h)))
                sup.append((slug, d, b * np.exp(g), listings))
    o = pd.DataFrame(out, columns=["s", "d", "h", "b", "m", "a", "resolved_at"])
    return cg.prepare(o, pd.DataFrame(sup, columns=["s", "d", "ask", "min_listings"]))


def test_band_edges():
    s = gb.band_of(pd.Series([0.99, 4.99, 5.0, 24.99, 25.0, 100.0]))
    assert s.tolist() == ["cheap", "cheap", "mid", "mid", "dear", "dear"]


def test_short_window_is_refused(tmp_path):
    df = _panel({"cheap": 0.3, "mid": 0.0, "dear": 0.0})
    art = cg.freeze(df, tmp_path / "a", CFG)
    res = gb.read_bands(df[df["d"] < date(2026, 3, 10)], art, 7, CFG)
    assert res["refused"] and "REFUSED" in gb.render(res)


def test_cheap_only_signal_passes(tmp_path):
    df = _panel({"cheap": 0.6, "mid": 0.0, "dear": 0.0})
    art = cg.freeze(df, tmp_path / "a", CFG)
    res = gb.read_bands(df, art, 7, CFG)
    assert res["ratio"]["cheap"] < 0.97 and res["diff"] < 0 and res["verdict"] == "PASS"


def test_uniform_signal_fails_concentration(tmp_path):
    df = _panel({"cheap": 0.3, "mid": 0.3, "dear": 0.3})
    art = cg.freeze(df, tmp_path / "a", CFG)
    res = gb.read_bands(df, art, 7, CFG)
    assert res["verdict"] == "FAIL" and abs(res["diff"]) < 0.05


def test_no_signal_fails(tmp_path):
    df = _panel({"cheap": 0.0, "mid": 0.0, "dear": 0.0})
    art = cg.freeze(df, tmp_path / "a", CFG)
    assert gb.read_bands(df, art, 7, CFG)["verdict"] == "FAIL"


def test_thin_books_fail_the_liquid_bar(tmp_path):
    df = _panel({"cheap": 0.6, "mid": 0.0, "dear": 0.0}, listings=3)
    art = cg.freeze(df, tmp_path / "a", CFG)
    res = gb.read_bands(df, art, 7, CFG)
    assert res["liquid_cheap_rows_per_date"] == 0 and res["verdict"] == "FAIL"


def test_too_few_cheap_rows_is_void(tmp_path):
    df = _panel({"cheap": 0.6, "mid": 0.0, "dear": 0.0}, per_band=40)
    art = cg.freeze(df, tmp_path / "a", CFG)
    assert gb.read_bands(df, art, 7, CFG)["verdict"] == "VOID"


def test_verdict_needs_every_bar():
    ok = {
        "placebo_cheap": 1.01,
        "cheap_rows_per_date": 150,
        "ratio": {"cheap": 0.95, "liquid_cheap": 0.97},
        "ci": {"cheap": (0.9, 0.99), "diff": (-0.1, -0.01)},
        "diff": -0.05,
    }
    assert gb.verdict(ok) == "PASS"
    assert gb.verdict({**ok, "placebo_cheap": 0.99}) == "VOID"
    assert gb.verdict({**ok, "ratio": {"cheap": 0.95, "liquid_cheap": 0.99}}) == "FAIL"
    assert gb.verdict({**ok, "ci": {"cheap": (0.9, 1.01), "diff": (-0.1, -0.01)}}) == "FAIL"
    assert gb.verdict({**ok, "ci": {"cheap": (0.9, 0.99), "diff": (-0.1, 0.01)}}) == "FAIL"
