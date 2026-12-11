"""The h=30 width read (docs/research/2026-12-11-quantile-width-h30-preregistration.md)."""

from __future__ import annotations

from datetime import date

import pytest
from scripts import quantile_width_h30 as q30
from scripts import quantile_width_read as qw

from tests.test_quantile_width_read import _calibrated, _raw, _tilted

CFG = q30.Config(
    fit_start=date(2026, 1, 1),
    fit_end=date(2026, 2, 10),
    fit_resolved_by=date(2026, 3, 15),
    cal_start=date(2026, 2, 11),
    cal_end=date(2026, 3, 5),
    cal_resolved_by=date(2026, 4, 10),
    window_start=date(2026, 3, 10),
    window_dates=20,
)


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    monkeypatch.setattr(qw, "N_BOOT", 200)
    monkeypatch.setattr(qw, "N_PLACEBO", 30)
    monkeypatch.setattr(qw, "LGB_PARAMS", {**qw.LGB_PARAMS, "n_estimators": 60, "min_child_samples": 40})


def _frozen(tmp_path, sigma):
    df = qw.prepare(_raw(sigma, hs=(30,), n_dates=100))
    meta = q30.freeze(df, tmp_path / "art", CFG)
    return df, qw.Artifact(tmp_path / "art"), meta


def test_short_window_is_refused(tmp_path):
    df, art, _ = _frozen(tmp_path, _tilted)
    res = q30.read(df[df["forecast_date"] < date(2026, 3, 20)], art, CFG)
    assert res["refused"] and "REFUSED" in q30.render(res)


def test_freeze_is_one_time_and_uses_only_h30(tmp_path):
    df, _art, meta = _frozen(tmp_path, _tilted)
    assert set(meta["k"]) == {"30"} and meta["fit_rows"] > 0 and meta["cal_rows"] > 0
    with pytest.raises(FileExistsError):
        q30.freeze(df, tmp_path / "art", CFG)


def test_freeze_uses_no_window_row():
    df = qw.prepare(_raw(_tilted, hs=(30,), n_dates=100))
    train, cal = q30.panels(df, CFG)
    assert train["forecast_date"].max() <= CFG.fit_end and cal["forecast_date"].max() <= CFG.cal_end
    assert cal["forecast_date"].max() < CFG.window_start


def test_hidden_tilt_beats_the_multiplier(tmp_path):
    df, art, _ = _frozen(tmp_path, _tilted)
    res = q30.read(df, art, CFG)
    assert res["ratio_mult"] < 1 and res["placebo_ratio"] > 1


def test_calibrated_world_has_no_case(tmp_path):
    df, art, _ = _frozen(tmp_path, _calibrated)
    assert q30.read(df, art, CFG)["verdict"] in {"KILL", "UNDERPOWERED"}


def test_verdict_needs_every_bar():
    base = {
        "placebo_ratio": 1.2,
        "coverage": 80.0,
        "ratio_served": 0.9,
        "ratio_mult": 0.95,
        "gap": 2.0,
        "date_wins": 18,
        "ci": {"ratio_mult": (0.9, 0.97), "ratio_served": (0.85, 0.94)},
    }
    assert q30.verdict(base) == "PASS"
    assert q30.verdict({**base, "date_wins": 14}) == "UNDERPOWERED"
    assert q30.verdict({**base, "coverage": 86.0}) == "KILL"
    assert q30.verdict({**base, "placebo_ratio": 0.9}) == "VOID"
    assert q30.verdict({**base, "ci": {**base["ci"], "ratio_mult": (0.9, 1.02)}}) == "KILL"
