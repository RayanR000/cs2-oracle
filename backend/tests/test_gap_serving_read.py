"""The gap serving read (docs/research/2026-12-27-gap-serving-preregistration.md)."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
from scripts import gap_serving_read as gs

DATES = list(pd.date_range("2026-12-28", periods=20))
PASSED = "h=7: 20 window dates, beta +0.170, gap coverage 100%\nplacebo 1.01\nverdict: PASS\n"


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    monkeypatch.setattr(gs, "N_PLACEBO", 20)


def _raw(slope: float, n_items=120, seed=1):
    """Outcomes whose log(actual / mid) is `slope` times the ask gap."""
    rng = np.random.default_rng(seed)
    out, asks, quotes = [], [], []
    for d in DATES:
        for i in range(n_items):
            g, b, m = rng.normal(0, 0.1), 10.0, 10 * np.exp(rng.normal(0, 0.01))
            a = m * np.exp(slope * g + rng.normal(0, 0.03))
            out.append((f"i{i}", d, 7, b, m * 0.96, m, m * 1.04, a, d + pd.Timedelta(7, "D")))
            asks.append((f"i{i}", d, b * np.exp(g)))
            for v in gs.LIVE:
                quotes += [(f"i{i}", d, v, b)] if d < DATES[7] else []
    return (
        pd.DataFrame(out, columns=["s", "d", "h", "b", "lo", "m", "hi", "a", "resolved_at"]),
        pd.DataFrame(asks, columns=["s", "d", "ask"]),
        pd.DataFrame(quotes, columns=["s", "d", "v", "p"]),
    )


def _live(x: pd.DataFrame) -> pd.DataFrame:
    return x.assign(y_live=x["y"])


def test_real_signal_passes_and_no_signal_fails():
    good = gs.evaluate(_live(gs.prepare(*_raw(0.3))), 7, DATES, 0.3, (0.0, 0.0))
    assert good["verdict"] == "PASS", good["failed"]
    assert good["placebo"] >= 1 and good["bids"]["centre"][0] == pytest.approx(1.0)
    assert gs.evaluate(_live(gs.prepare(*_raw(0.0))), 7, DATES, 0.3, (0.0, 0.0))["verdict"] == "FAIL"


def test_missing_signal_means_no_shift():
    out, asks, quotes = _raw(0.3)
    x = gs.prepare(out, asks.iloc[:0], quotes)
    assert (x[["g", "bg", "bc"]] == 0).all().all()
    assert gs.evaluate(_live(x), 7, DATES, 0.3, (0.1, 0.1))["centre"][0] == 1.0


def test_live_move_and_bid_change_read_the_right_days():
    d = pd.Timestamp("2026-12-28")
    out = pd.DataFrame(
        [(s, d, 7, 10.0, 9.0, 10.0, 11.0, 10.0, d) for s in ("x", "y")],
        columns=["s", "d", "h", "b", "lo", "m", "hi", "a", "resolved_at"],
    )
    q = [("x", d, v, 10.0) for v in gs.LIVE] + [("x", d + pd.Timedelta(7, "D"), v, 12.0) for v in gs.LIVE]
    q += [("x", d, gs.BID, 8.0), ("x", d - pd.Timedelta(3, "D"), gs.BID, 4.0)]
    q += [("y", d, gs.BID, 8.0), ("y", d - pd.Timedelta(3, "D"), gs.BID, 8.0)]
    x = gs.prepare(out, pd.DataFrame(columns=["s", "d", "ask"]).astype({"d": "datetime64[ns]"}), _quotes(q))
    assert x["y_live"].iloc[0] == pytest.approx(1.2) and np.isnan(x["y_live"].iloc[1])
    assert x["bc"].iloc[0] == pytest.approx(np.log(2) / 2)


def _quotes(rows) -> pd.DataFrame:
    return pd.DataFrame(rows, columns=["s", "d", "v", "p"])


def test_the_whole_band_moves_with_the_centre():
    w = pd.DataFrame({"b": [10.0], "lo": [9.0], "m": [10.0], "hi": [11.0], "y": [1.15], "y_live": [1.1], "a": [11.5]})
    assert not gs.errors(w, 1.0)["hit"][0] and gs.errors(w, 1.1)["hit"][0]
    assert gs.errors(w, 1.1)["score"][0] == pytest.approx(0.22)


def test_first_read_gate():
    assert gs.first_read_passed(PASSED, 7)
    assert not gs.first_read_passed(PASSED, 14)
    assert not gs.first_read_passed(PASSED.replace("PASS", "FAIL"), 7)
    assert not gs.first_read_passed("h=7: REFUSED. 6 scoreable window dates, need 20.", 7)


def test_read_without_a_pass_loads_nothing(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(gs, "load", lambda *_: pytest.fail("data was loaded"))
    f = tmp_path / "read.txt"
    f.write_text(PASSED.replace("PASS", "FAIL"))
    args = ["--read", "--horizon", "7", "--archive-dir", str(tmp_path)]
    assert gs.main(args) == 2 and gs.main([*args, "--first-read", str(f)]) == 2
    assert "REFUSED" in capsys.readouterr().out


def test_short_window_is_refused(tmp_path, monkeypatch, capsys):
    out, asks, quotes = _raw(0.3)
    monkeypatch.setattr(gs, "load", lambda *_: (out[out["d"] < DATES[19]], asks, quotes))
    f = tmp_path / "read.txt"
    f.write_text(PASSED)
    assert gs.main(["--read", "--horizon", "7", "--archive-dir", str(tmp_path), "--first-read", str(f)]) == 2
    assert "19 scoreable dates" in capsys.readouterr().out


def test_window_is_the_first_dates_only():
    late = list(pd.date_range("2026-12-20", periods=40))
    dates, have = gs.window(late)
    assert dates == DATES and have == 32


def test_verdict_needs_every_bar():
    ok = (0.98, 0.97, 0.99)
    base = {"placebo": 1.01, "centre": ok, "dollar": ok, "score": ok, "live": ok, "wins": 16}
    base |= {"coverage": (0.78, 0.785), "tiers": {1: (100, 0.76, 0.77)}}
    assert gs.verdict(base)[0] == "PASS"
    for change in (
        {"centre": (0.98, 0.97, 1.001)},
        {"centre": (0.992, 0.98, 0.999)},
        {"dollar": (1.01, 1, 1.02)},
        {"score": (0.995, 0.99, 0.999)},
        {"live": (1.0, 0.99, 1.01)},
        {"wins": 12},
        {"coverage": (0.76, 0.785)},
        {"tiers": {1: (100, 0.70, 0.77)}},
    ):
        assert gs.verdict(base | change)[0] == "FAIL"
    assert gs.verdict(base | {"placebo": 0.99})[0] == "VOID"
