"""The window-CNN width read (docs/research/2026-12-10-window-cnn-width-preregistration.md).

Synthetic panels with a known answer: the true return volatility follows a regime that only the item's own
recent price path reveals. The harness has to be right before the frozen arm is read once.
"""

from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest
from scripts import quantile_width_read as qw

pytest.importorskip("torch")  # optional extra; CI installs only `dev`
from scripts import quantile_width_nn as qn
from scripts import window_cnn_width_read as wc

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
START, END = date(2025, 10, 1), date(2026, 6, 10)
HS = (3, 7, 14)


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    monkeypatch.setattr(qw, "N_BOOT", 200)
    monkeypatch.setattr(qw, "N_PLACEBO", 5)
    monkeypatch.setattr(wc, "FIT", {**wc.FIT, "epochs": 12})
    monkeypatch.setattr(qn, "NN_PARAMS", {**qn.NN_PARAMS, "epochs": 12})


def _days(a=START, b=END):
    return [a + timedelta(days=k) for k in range((b - a).days + 1)]


def _world(*, regime: bool, n_items=120, n_dates=140, seed=3):
    """(raw outcomes, voted prices, id->slug). With `regime`, daily vol flips between calm and wild with
    persistence, so the last weeks of the path predict the next move's size; the served band is a flat 0.12."""
    rng = np.random.default_rng(seed)
    days = _days()
    voted, rows, id_to_slug = [], [], {}
    for i in range(n_items):
        slug = f"item{i}"
        item_id = 1000 + i
        id_to_slug[item_id] = slug
        state, level, lp = 0, 0.0, []
        for _ in days:
            if regime and rng.random() < 0.04:
                state = 1 - state
            level += rng.normal(0, (0.05 if state else 0.008) if regime else 0.03)
            lp.append(level)
        price = 10.0 * np.exp(np.array(lp))
        keep = rng.random(len(days)) > 0.08  # a few unobserved days exercise the mask channel
        voted += [(slug, d, p) for d, p, k in zip(days, price, keep, strict=True) if k]
        for k in range(n_dates):
            d = date(2026, 1, 1) + timedelta(days=k)
            ix = (d - START).days
            for h in HS:
                b, a = float(price[ix]), float(price[ix + h])
                rows.append(
                    dict(
                        item_id=item_id,
                        forecast_date=d,
                        h=h,
                        b=b,
                        lo=b * 0.88,
                        hi=b * 1.12,
                        a=a,
                        resolved_at=pd.Timestamp(d) + pd.Timedelta(h, unit="D"),
                        bm=1.0,
                        wedge=0.0,
                    )
                )
    return pd.DataFrame(rows), pd.DataFrame(voted, columns=["item_id", "date", "price"]), id_to_slug


def _panel(**kw):
    raw, voted, id_to_slug = _world(**kw)
    df, W, dropped = wc.attach_windows(qw.prepare(raw), voted, id_to_slug, breaks=frozenset())
    return df, W, dropped


# --- windows -------------------------------------------------------------------------------------


def _toy(prices: dict, slug="a"):
    return pd.DataFrame({"item_id": slug, "date": list(prices), "price": list(prices.values())})


def test_window_values_mask_and_vol():
    days = _days(date(2026, 1, 1), date(2026, 3, 1))
    px = {d: 10.0 * (1.01**i) for i, d in enumerate(days)}  # constant growth: vol20 is near zero
    gap = date(2026, 2, 10)
    del px[gap]  # one unobserved day, forward-filled
    d = date(2026, 2, 20)
    pairs = pd.DataFrame({"slug": ["a"], "date": [d], "base": [px[d]]})
    W, vol = wc.build_windows(_toy(px), pairs, frozenset())
    assert wc.VOL_FLOOR <= vol[0] < 0.01  # near zero; the two-day gap return keeps it just above the floor
    j = wc.WINDOW - 1  # the forecast day is the last cell
    assert W[0, 1, j] == 1 and W[0, 0, j] == pytest.approx(0.0)  # price == base
    k = j - (d - gap).days
    assert W[0, 1, k] == 0 and W[0, 0, k] == -wc.CLIP  # filled day: value kept (clipped), mask 0
    assert W[0, 1].sum() == (d - days[0]).days  # observed days since the series began, minus the one gap


def test_rows_without_enough_history_get_no_window():
    days = _days(date(2026, 1, 1), date(2026, 1, 8))
    px = {d: 10.0 + i for i, d in enumerate(days)}  # 8 observations: below VOL_MIN + 1
    pairs = pd.DataFrame({"slug": ["a"], "date": [days[-1]], "base": [px[days[-1]]]})
    W, vol = wc.build_windows(_toy(px), pairs, frozenset())
    assert np.isnan(vol[0]) and not W.any()


def test_cells_before_the_latest_break_in_the_window_are_masked():
    days = _days(date(2026, 1, 1), date(2026, 3, 31))
    rng = np.random.default_rng(1)
    px = dict(zip(days, 10 * np.exp(np.cumsum(rng.normal(0, 0.02, len(days)))), strict=True))
    d, brk = date(2026, 3, 25), date(2026, 3, 10)
    pairs = pd.DataFrame({"slug": ["a"], "date": [d], "base": [px[d]]})
    plain, _ = wc.build_windows(_toy(px), pairs, frozenset())
    masked, _ = wc.build_windows(_toy(px), pairs, frozenset({brk}))
    cut = (brk - (d - timedelta(days=wc.WINDOW - 1))).days
    assert not masked[0, :, :cut].any()  # both channels zero before the break
    assert np.allclose(masked[0, :, cut:], plain[0, :, cut:])  # untouched from the break on
    assert plain[0, 1, :cut].any()


def test_attach_windows_drops_and_counts_rows_without_a_window():
    raw, voted, id_to_slug = _world(regime=False, n_items=6, n_dates=40)
    voted = voted[voted["item_id"] != "item0"]  # one item with no price history at all
    df, W, dropped = wc.attach_windows(qw.prepare(raw), voted, id_to_slug, breaks=frozenset())
    assert dropped == (40 * 3) and 1000 not in set(df["item_id"])
    assert df["wi"].max() < len(W)


# --- freeze and read -----------------------------------------------------------------------------


def test_freeze_is_one_time_and_deterministic(tmp_path):
    df, W, dropped = _panel(regime=True, n_items=12, n_dates=100)
    a = wc.freeze(df, W, tmp_path / "a", CFG, dropped, seeds=(1, 2))
    b = wc.freeze(df, W, tmp_path / "b", CFG, dropped, seeds=(1, 2))
    assert a["sha256"] == b["sha256"] and a["k"] == b["k"]
    assert a["rows_dropped_no_window"] == dropped and a["breaks"]
    with pytest.raises(FileExistsError):
        wc.freeze(df, W, tmp_path / "a", CFG, dropped, seeds=(1, 2))


def test_short_window_is_refused_and_computes_nothing(tmp_path):
    df, W, _ = _panel(regime=True, n_items=12, n_dates=100)  # ends before the window
    wc.freeze(df, W, tmp_path / "w", CFG, 0, seeds=(1,))
    qn.freeze_nn(df, tmp_path / "t", CFG)
    res = wc.read_horizon(df, W, wc.WindowArtifact(tmp_path / "w"), qn.NNArtifact(tmp_path / "t"), 3, CFG)
    assert res["refused"] and "REFUSED" in wc.render(res)


@pytest.fixture(scope="module")
def regime_read(tmp_path_factory):
    # module scope: one freeze, one read (the monkeypatched fast settings are re-applied here)
    mp = pytest.MonkeyPatch()
    mp.setattr(qw, "N_BOOT", 200)
    mp.setattr(qw, "N_PLACEBO", 5)
    mp.setattr(wc, "FIT", {**wc.FIT, "epochs": 12})
    mp.setattr(qn, "NN_PARAMS", {**qn.NN_PARAMS, "epochs": 6})
    tmp = tmp_path_factory.mktemp("art")
    df, W, _ = _panel(regime=True)
    wc.freeze(df, W, tmp / "w", CFG, 0, seeds=(1, 2, 3))
    qn.freeze_nn(df, tmp / "t", CFG)
    res = wc.read_horizon(df, W, wc.WindowArtifact(tmp / "w"), qn.NNArtifact(tmp / "t"), 3, CFG)
    yield res
    mp.undo()


def test_a_path_dependent_width_beats_the_multiplier_and_the_shuffled_windows(regime_read):
    res = regime_read
    assert not res["refused"]
    assert res["ratio_mult"] < qw.BAR_RATIO_MULT and res["ci"]["ratio_mult"][1] < 1.0
    assert res["ratio_wp"] < 1.0 and res["ci_wp"][1] < 1.0  # the item's own path is what helps
    assert np.isfinite(res["matched_ratio_vs_rival"]) and "ratio_rival" in res
    assert res["verdict"] in ("PASS", "NO_GAIN_OVER_TABULAR_NN", "UNDERPOWERED")
    assert "shuffled windows" in wc.render(res)


def test_shuffling_windows_permutes_within_a_date_only():
    df, _, _ = _panel(regime=False, n_items=10, n_dates=30)
    w = df[df["h"] == 3].reset_index(drop=True)
    wp = wc._permuted(w, np.random.default_rng(0))
    assert (wp["wi"] != w["wi"]).any()
    assert (
        wp.groupby("forecast_date")["wi"].apply(lambda s: sorted(s))
        == w.groupby("forecast_date")["wi"].apply(lambda s: sorted(s))
    ).all()
    assert (wp["b"] == w["b"]).all()  # the row's own tabular inputs are untouched


# --- bars ----------------------------------------------------------------------------------------


def _ok():
    return {
        "coverage": 80.5,
        "gap": 2.0,
        "ratio_served": 0.90,
        "ratio_mult": 0.93,
        "ratio_rival": 0.97,
        "ratio_wp": 0.90,
        "ci_wp": (0.88, 0.95),
        "ci": {"ratio_served": (0.88, 0.93), "ratio_mult": (0.90, 0.96), "ratio_rival": (0.95, 0.99)},
    }


def test_verdict_bars():
    assert wc.verdict(_ok()) == "PASS"
    assert wc.verdict({**_ok(), "coverage": 90.0}) == "KILL"
    assert wc.verdict({**_ok(), "ci": {**_ok()["ci"], "ratio_mult": (0.95, 1.02)}}) == "KILL"
    assert wc.verdict({**_ok(), "ci": {**_ok()["ci"], "ratio_rival": (0.97, 1.03)}}) == "NO_GAIN_OVER_TABULAR_NN"
    assert wc.verdict({**_ok(), "ratio_rival": 1.02}) == "NO_GAIN_OVER_TABULAR_NN"
    assert wc.verdict({**_ok(), "ci_wp": (0.95, 1.01)}) == "UNDERPOWERED"  # path not shown to matter
    assert wc.verdict({**_ok(), "gap": 8.0}) == "UNDERPOWERED"
    assert wc.verdict({**_ok(), "ratio_served": 0.97}) == "UNDERPOWERED"


def test_overall_combines_primary_horizons():
    assert wc.overall({3: "PASS", 7: "PASS"}) == "PASS"
    assert wc.overall({3: "PASS", 7: "KILL"}) == "KILL"
    assert wc.overall({3: "PASS", 7: "NO_GAIN_OVER_TABULAR_NN"}) == "NO_GAIN_OVER_TABULAR_NN"
    assert wc.overall({3: "PASS", 7: "UNDERPOWERED"}) == "UNDERPOWERED"
    assert wc.overall({3: "PASS"}) == "INCOMPLETE"
