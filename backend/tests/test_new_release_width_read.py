"""The new-release width read (docs/research/2026-12-30-new-release-width-preregistration.md)."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
from scripts import new_release_width_read as nrw

WINDOW = list(pd.date_range(nrw.WINDOW_START, periods=20))
DATES = list(pd.date_range(end=WINDOW[-1], periods=35))


def _raw(sigma: float, n_items=150, mult=0.5, seed=3):
    """A served band of +-5% on items whose 3-day move has standard deviation *sigma*."""
    rng = np.random.default_rng(seed)
    rows = []
    for d in DATES:
        for a in 10 * (1 + rng.normal(0, sigma, n_items)):
            rows.append((d.date(), d + pd.Timedelta(4, "D"), 10.0, 10.0, a, 9.5, 10.0, 10.5, mult))
    return pd.DataFrame(rows, columns=["d", "resolved", "q", "b", "a", "lo", "m", "hi", "mult"])


def test_a_too_narrow_band_passes_and_a_right_sized_one_fails():
    r = nrw.evaluate(nrw.build(_raw(0.10)), WINDOW)
    assert r["verdict"] == "PASS", r["failed"]
    assert r["coverage"]["own"] == pytest.approx(0.8, abs=0.03) and r["coverage"]["served"] < 0.5
    assert nrw.evaluate(nrw.build(_raw(0.05 / 1.2816)), WINDOW)["verdict"] == "FAIL"


def test_factor_is_measured_against_the_base_band():
    """The served multiplier is divided out, so the factor does not depend on what was served."""
    x = nrw.build(_raw(0.10))
    f = nrw.factors(x)[WINDOW[0]]
    # P80 of |move| is 1.2816 sigma; the base half-width is 5% / 0.5.
    assert f == pytest.approx(1.2816 * 0.10 / 0.10, rel=0.06)


def test_factor_sees_only_outcomes_resolved_on_an_earlier_day():
    raw = _raw(0.10)
    d = WINDOW[5]
    before = nrw.factors(nrw.build(raw))[d]
    late = pd.to_datetime(raw["resolved"]) >= d
    raw.loc[late, "a"] = 100.0
    assert nrw.factors(nrw.build(raw))[d] == before


def test_factor_is_capped_and_early_dates_have_none():
    f = nrw.factors(nrw.build(_raw(0.60)))
    assert set(f.values()) == {nrw.FACTOR_CAP}
    assert min(f) == DATES[11]  # 7 dates, each resolved 4 days later, visible the day after


def test_void_on_thin_or_unknown_rows():
    assert nrw.evaluate(nrw.build(_raw(0.10, n_items=50)), WINDOW)["verdict"] == "VOID"
    raw = _raw(0.10)
    raw["mult"] = raw["mult"].where(np.arange(len(raw)) % 10 > 0)
    assert nrw.evaluate(nrw.build(raw), WINDOW)["verdict"] == "VOID"


def test_verdict_needs_every_bar():
    ok = {"rows": 4000, "dates": 20, "unknown": 0.0, "served": (0.9, 0.85, 0.95), "flat": (0.95, 0.9, 1.0)}
    ok |= {"coverage": {"own": 0.79, "served": 0.6}, "tiers": {1: (9, 0.7, 0.6), 2: (9, 0.7, 0.6), 3: (9, 0.7, 0.6)}}
    assert nrw.verdict(ok) == ("PASS", [])
    for bad in (
        {"served": (0.98, 0.9, 0.99)},
        {"served": (0.9, 0.8, 1.01)},
        {"flat": (1.01, 0.9, 1.1)},
        {"coverage": {"own": 0.99, "served": 0.7}},
        {"tiers": {2: (9, 0.55, 0.6)}},
    ):
        assert nrw.verdict(ok | bad)[0] == "FAIL"


def test_short_window_is_refused(tmp_path, monkeypatch, capsys):
    raw = _raw(0.10)
    monkeypatch.setattr(nrw, "load", lambda _: raw[pd.to_datetime(raw["d"]) < WINDOW[19]])
    assert nrw.main(["--read", "--archive-dir", str(tmp_path)]) == 2
    assert "REFUSED. 19" in capsys.readouterr().out
