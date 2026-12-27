"""The newest-price read (docs/research/2026-12-27-newest-price-preregistration.md)."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
from scripts import newest_price_read as npr

DATES = list(pd.date_range("2026-12-28", periods=20))


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    monkeypatch.setattr(npr, "N_PLACEBO", 20)


def _raw(follow: float, n_items=120, seed=1):
    """The outcome keeps `follow` of the distance between the newest price and the median."""
    rng = np.random.default_rng(seed)
    out, audit = [], []
    for d in DATES:
        for i in range(n_items):
            b, lead = 10.0, rng.normal(0, 0.03)
            a = b * np.exp(follow * lead + rng.normal(0, 0.02))
            out.append((f"i{i}", d, 3, b, b * 0.97, b, b * 1.03, a))
            audit.append((f"i{i}", d, b * np.exp(lead), b))
    quotes = pd.DataFrame({"s": ["i0"], "d": [DATES[0]], "v": ["buff163"], "p": [10.0]})
    return (
        pd.DataFrame(out, columns=["s", "d", "h", "b", "lo", "m", "hi", "a"]),
        pd.DataFrame(audit, columns=["s", "d", "newest", "median"]),
        quotes,
    )


def _panel(follow: float) -> pd.DataFrame:
    x = npr.build(*_raw(follow))
    return x.assign(y_live=x["y"], y_move=x["y"])


def test_a_lagging_median_passes_and_pure_noise_fails():
    good = npr.evaluate(_panel(1.0), 3, DATES)
    assert good["verdict"] == "PASS", good["failed"]
    assert good["placebo"] > 1 and good["coverage"][0] > good["coverage"][1]
    assert npr.evaluate(_panel(0.0), 3, DATES)["verdict"] == "FAIL"


def test_multiplier_follows_the_switch():
    """Same choice as `_serving_base_price` with the flag on: newest unless over 10% away."""
    out, audit, quotes = _raw(1.0)
    audit.loc[0, "newest"], audit.loc[1, "newest"], audit.loc[2, "newest"] = 11.5, 10.9, np.nan
    x = npr.build(out, audit.drop(index=3), quotes)
    assert x["k"].iloc[:4].tolist() == pytest.approx([1.0, 1.09, 1.0, 1.0])
    assert x["audited"].iloc[:4].tolist() == [True, True, False, False]


def test_matches_the_production_rule(monkeypatch):
    monkeypatch.setenv("SERVE_OUTLIER_GATED_ANCHOR", "1")
    out, audit, quotes = _raw(1.0)
    audit.loc[:5, "newest"] = [11.5, 10.9, 8.5, 9.5, 10.0, 12.0]
    base, _ = npr.ItemForecaster._serving_base_price(audit["newest"], audit["median"])
    assert (npr.build(out, audit, quotes)["k"] * audit["median"]).to_numpy() == pytest.approx(base.to_numpy())


def test_live_level_and_move_are_different_yardsticks():
    out, audit, _ = _raw(1.0)
    d = DATES[0]
    quotes = [("i0", d, v, 11.0) for v in npr.LIVE] + [("i0", d + pd.Timedelta(3, "D"), v, 12.1) for v in npr.LIVE]
    x = npr.build(out, audit, pd.DataFrame(quotes, columns=["s", "d", "v", "p"]))
    assert x["y_live"].iloc[0] == pytest.approx(1.21) and x["y_move"].iloc[0] == pytest.approx(1.1)


def test_recentre_only_where_last_price_is_served():
    x = pd.DataFrame({"b": [10.0], "lo": [9.0], "m": [9.5], "hi": [11.0]})
    moved = npr.recentre(x, 3)
    assert moved["m"].iloc[0] == 10.0 and moved["lo"].iloc[0] == pytest.approx(90 / 9.5)
    assert npr.recentre(x, 7) is x


def test_short_window_is_refused(tmp_path, monkeypatch, capsys):
    out, audit, quotes = _raw(1.0)
    monkeypatch.setattr(npr, "load", lambda *_: (out[out["d"] < DATES[19]], audit, quotes))
    assert npr.main(["--read", "--horizon", "3", "--archive-dir", str(tmp_path)]) == 2
    assert "REFUSED. 19" in capsys.readouterr().out


def test_verdict_needs_every_bar():
    ok = (0.95, 0.94, 0.97)
    base = {"h": 3, "placebo": 1.05, "audited": 0.99, "centre": ok, "dollar": ok, "live": ok, "score": ok, "wins": 16}
    base |= {"coverage": (0.82, 0.80), "tiers": {1: (100, 0.76, 0.77)}}
    assert npr.verdict(base)[0] == "PASS"
    for change in (
        {"centre": (0.95, 0.9, 1.001)},
        {"centre": (0.99, 0.98, 0.999)},
        {"dollar": (1.01, 1, 1.02)},
        {"live": (0.99, 0.98, 1.0)},
        {"score": (0.995, 0.99, 0.999)},
        {"wins": 12},
        {"coverage": (0.78, 0.80)},
        {"tiers": {1: (100, 0.70, 0.77)}},
    ):
        assert npr.verdict(base | change)[0] == "FAIL"
    assert npr.verdict(base | {"placebo": 0.99})[0] == "VOID"
    assert npr.verdict(base | {"audited": 0.8})[0] == "VOID"
    assert npr.verdict(base | {"h": 30})[0] == "REPORTED"
