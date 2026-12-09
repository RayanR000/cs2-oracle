"""The quantile-width read (docs/research/2026-12-09-quantile-width-preregistration.md).

Synthetic panels with a known answer. The harness has to be right before the frozen model is read once.
"""

from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest
from scripts import quantile_width_read as qw

CFG = qw.Config(
    fit_start=date(2026, 1, 1),
    fit_end=date(2026, 2, 28),
    fit_resolved_by=date(2026, 3, 5),
    cal_start=date(2026, 3, 1),
    cal_end=date(2026, 3, 20),
    cal_resolved_by=date(2026, 3, 25),
    window_start=date(2026, 4, 1),
    window_dates=20,
)
PRICE = {1: 2.0, 2: 10.0, 3: 50.0}


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    monkeypatch.setattr(qw, "N_BOOT", 200)
    monkeypatch.setattr(qw, "N_PLACEBO", 30)
    monkeypatch.setattr(qw, "LGB_PARAMS", {**qw.LGB_PARAMS, "n_estimators": 60, "min_child_samples": 40})


def _raw(sigma_of, *, start=date(2026, 1, 1), n_dates=110, per_tier=40, hs=(3, 7, 14), seed=3):
    """Raw rows (pre-`prepare`). sigma_of(tier, bm, rng) -> true return sd; served half-width is a fixed 0.12."""
    rng = np.random.default_rng(seed)
    rows, item = [], 0
    for k in range(n_dates):
        d = start + timedelta(days=k)
        for tier, price, h in [(t, p, h) for t, p in PRICE.items() for h in hs]:
            for _ in range(per_tier):
                item += 1
                bm = rng.uniform(0.8, 1.2)
                r = rng.normal(0, sigma_of(tier, bm, rng))
                hw = 0.12
                rows.append(
                    dict(
                        item_id=item % 150 + 1000 * tier,
                        forecast_date=d,
                        h=h,
                        b=price,
                        lo=price * (1 - hw),
                        hi=price * (1 + hw),
                        a=price * (1 + r),
                        resolved_at=pd.Timestamp(d) + pd.Timedelta(days=int(h)),
                        bm=bm,
                        wedge=0.0,
                    )
                )
    return pd.DataFrame(rows)


def _frozen(tmp_path, raw):
    df = qw.prepare(raw)
    meta = qw.freeze(df, tmp_path / "art", CFG)
    return df, qw.Artifact(tmp_path / "art"), meta


# a world where the served band is calibrated per tier AND by a hidden feature the multiplier cannot see
def _tilted(tier, bm, rng):
    return 0.05 * bm**4  # width driven by bm, same across tiers


def _calibrated(tier, bm, rng):
    return 0.12 / 1.2816  # served band is already right for everyone (80% interval)


def test_winkler_penalises_misses():
    assert qw.winkler(np.array([1.0]), np.array([0.9]), np.array([1.1]))[0] == pytest.approx(0.2)
    # miss by 0.1 below: width 0.2 + (2/0.2)*0.1
    assert qw.winkler(np.array([0.8]), np.array([0.9]), np.array([1.1]))[0] == pytest.approx(0.2 + 1.0)


def test_short_window_is_refused_and_computes_nothing(tmp_path):
    raw = _raw(_calibrated, n_dates=100)  # ends before the window
    df, art, _ = _frozen(tmp_path, raw)
    res = qw.read_horizon(df, art, 3, CFG)
    assert res["refused"] and res["need"] == 20
    assert "REFUSED" in qw.render(res)


def test_freeze_is_one_time_and_hash_is_stable(tmp_path):
    df = qw.prepare(_raw(_calibrated, n_dates=100))
    meta = qw.freeze(df, tmp_path / "a", CFG)
    with pytest.raises(FileExistsError):
        qw.freeze(df, tmp_path / "a", CFG)
    assert qw.artifact_hash(tmp_path / "a") == meta["sha256"]
    meta2 = qw.freeze(df, tmp_path / "b", CFG)
    assert meta2["fit_rows"] == meta["fit_rows"] and meta2["k"] == meta["k"]


def test_freeze_uses_no_row_from_the_window(tmp_path):
    raw = _raw(_calibrated, n_dates=140)
    df = qw.prepare(raw)
    meta = qw.freeze(df, tmp_path / "art", CFG)
    inside = df[(df.forecast_date >= CFG.window_start)]
    assert len(inside) > 0
    # fit + calibration rows are bounded by their dates and resolution cut-offs, never the window
    assert meta["fit_rows"] + meta["cal_rows"] <= len(df[df.forecast_date <= CFG.cal_end])


def test_trailing_features_use_only_resolved_outcomes():
    raw = _raw(_calibrated, n_dates=40, per_tier=3)
    base = qw.prepare(raw)
    mutated = raw.copy()
    last = mutated.forecast_date.max()
    mutated.loc[mutated.forecast_date == last, "a"] *= 10  # change only the newest outcomes
    after = qw.prepare(mutated)
    key = ["item_id", "h", "forecast_date"]
    m = base.merge(after, on=key, suffixes=("", "_2"))
    # a row's trailing features cannot depend on outcomes whose forecast date is after it
    earlier = m[m.forecast_date < last]
    assert np.allclose(earlier.t_az.fillna(-1), earlier.t_az_2.fillna(-1))
    assert np.allclose(earlier.t_miss.fillna(-1), earlier.t_miss_2.fillna(-1))


def test_calibrated_world_has_no_case_over_the_multiplier(tmp_path):
    raw = _raw(_calibrated, n_dates=140)
    df, art, _ = _frozen(tmp_path, raw)
    res = qw.read_horizon(df, art, 3, CFG)
    assert not res["refused"]
    assert res["verdict"] in ("KILL", "UNDERPOWERED")
    assert res["verdict"] != "PASS"


def test_a_hidden_tilt_the_multiplier_cannot_see_passes(tmp_path):
    raw = _raw(_tilted, n_dates=140)
    df, art, _ = _frozen(tmp_path, raw)
    res = qw.read_horizon(df, art, 3, CFG)
    assert res["ratio_mult"] < 0.98 and res["ci"]["ratio_mult"][1] < 1.0
    assert abs(res["coverage"] - 80) <= qw.COVERAGE_TOL_PP
    assert res["verdict"] == "PASS"
    assert res["placebo_ratio"] > 1.0


def test_regime_shift_that_breaks_coverage_is_killed(tmp_path):
    fit = _raw(_calibrated, n_dates=100)
    win = _raw(lambda t, bm, rng: 0.12, start=date(2026, 4, 11), n_dates=40, seed=9)  # far wider than the band
    df = qw.prepare(pd.concat([fit, win]))
    art_dir = tmp_path / "art"
    qw.freeze(df, art_dir, CFG)
    res = qw.read_horizon(df, qw.Artifact(art_dir), 3, CFG)
    assert abs(res["coverage"] - 80) > qw.COVERAGE_TOL_PP
    assert res["verdict"] == "KILL"


def test_overall_combines_primary_horizons():
    assert qw.overall({3: "PASS", 7: "PASS"}) == "PASS"
    assert qw.overall({3: "PASS", 7: "KILL"}) == "KILL"
    assert qw.overall({3: "PASS", 7: "UNDERPOWERED"}) == "UNDERPOWERED"
    assert qw.overall({3: "VOID", 7: "PASS"}) == "VOID"
    assert qw.overall({3: "PASS"}) == "INCOMPLETE"


# --- PyTorch challenger arm (amendment 2) ------------------------------------------------------


@pytest.fixture
def _fast_nn(monkeypatch):
    pytest.importorskip("torch")  # optional extra; CI installs only `dev`
    from scripts import quantile_width_nn as qn

    monkeypatch.setattr(qn, "NN_PARAMS", {**qn.NN_PARAMS, "epochs": 3})
    return qn


def test_nn_freeze_is_deterministic_and_one_time(tmp_path, _fast_nn):
    qn = _fast_nn
    df = qw.prepare(_raw(_calibrated, n_dates=100))
    a = qn.freeze_nn(df, tmp_path / "a", CFG)
    b = qn.freeze_nn(df, tmp_path / "b", CFG)
    assert a["weights_sha256"] == b["weights_sha256"] and a["k"] == b["k"]
    with pytest.raises(FileExistsError):
        qn.freeze_nn(df, tmp_path / "a", CFG)


def test_nn_challenger_scores_against_the_lightgbm_rival(tmp_path, _fast_nn):
    qn = _fast_nn
    df = qw.prepare(_raw(_tilted, n_dates=140))
    qw.freeze(df, tmp_path / "lgb", CFG)
    qn.freeze_nn(df, tmp_path / "nn", CFG)
    res = qw.read_horizon(df, qn.NNArtifact(tmp_path / "nn"), 3, CFG, rival=qw.Artifact(tmp_path / "lgb"))
    assert not res["refused"]
    assert np.isfinite(res["ratio_rival"]) and "ratio_rival" in res["ci"]
    assert res["verdict_vs_rival"] in ("PASS", "NO_GAIN_OVER_LGBM", "KILL", "UNDERPOWERED", "VOID")
    assert "challenger verdict" in qw.render(res)


def test_nn_against_itself_shows_no_gain(tmp_path, _fast_nn):
    qn = _fast_nn
    df = qw.prepare(_raw(_tilted, n_dates=140))
    qn.freeze_nn(df, tmp_path / "nn", CFG)
    art = qn.NNArtifact(tmp_path / "nn")
    res = qw.read_horizon(df, art, 3, CFG, rival=art)
    assert res["ratio_rival"] == pytest.approx(1.0)
    assert res["verdict_vs_rival"] != "PASS"


def test_rival_verdict_passes_only_on_a_clear_win():
    base = {"verdict": "PASS", "ratio_rival": 0.95, "ci": {"ratio_rival": (0.90, 0.99)}}
    assert qw.rival_verdict(base) == "PASS"
    assert qw.rival_verdict({**base, "ci": {"ratio_rival": (0.90, 1.01)}}) == "NO_GAIN_OVER_LGBM"
    assert qw.rival_verdict({**base, "verdict": "KILL"}) == "KILL"
