"""The learned h=3 band read (docs/research/2026-12-23-learned-band-h3-preregistration.md), on synthetic data."""

from __future__ import annotations

import copy

import numpy as np
import pandas as pd
import pytest
from scripts import learned_band_h3_read as lb

GOOD = {
    "placebo": 1.1,
    "served": (0.90, 0.85, 0.95),
    "rescaled": (0.92, 0.87, 0.97),
    "live": (0.93, 0.9, 0.99),
    "coverage": {"c": 0.77, "s": 0.71, "r": 0.75},
    "tiers": {1: (100, 0.78, 0.72), 2: (100, 0.75, 0.80), 3: (100, 0.71, 0.90), 4: (5, 0.40, 0.90)},
}


def _raw(n_items=30, n_days=50):
    rng = np.random.default_rng(0)
    days = pd.date_range("2026-09-10", periods=n_days, freq="D")
    logp = 1.5 + rng.normal(0, 0.02, (n_days, n_items)).cumsum(axis=0)
    slugs = [f"item{i}" for i in range(n_items)]
    long = (
        pd.DataFrame(logp, days, slugs).rename_axis("d").reset_index().melt("d", var_name="item_slug", value_name="lp")
    )
    quotes = pd.concat(
        [long.assign(s=s, p=np.exp(long["lp"] + rng.normal(0, 0.005, len(long)))) for s in (*lb.LIVE, lb.BID)]
    )[["item_slug", "d", "s", "p"]]
    ask = np.exp(long["lp"])
    supply = pd.concat(
        [
            long[["item_slug", "d"]].assign(
                s=s, min_ask=ask, p25_ask=ask, median_ask=ask, n=10.0, d5=5.0, age=3.0, inflow=1.0
            )
            for s in lb.ASK_VENUES
        ]
    )
    sales = long[["item_slug", "d"]].assign(sales_24h=1.0, sales_7d=5.0, sales_30d=9.0, sales_90d=9.0, median_30d=ask)
    base = pd.DataFrame(np.exp(logp), days, slugs)
    out = base.iloc[: -lb.H].rename_axis("d").reset_index().melt("d", var_name="item_slug", value_name="base")
    out["act"] = base.shift(-lb.H).iloc[: -lb.H].melt()["value"].to_numpy()
    out["lo"], out["hi"] = out["base"] * 0.9, out["base"] * 1.1
    return out, quotes, supply, sales


def test_features_never_read_a_later_day():
    out, quotes, supply, sales = _raw()
    day = pd.Timestamp("2026-10-10")
    x, features = lb.build(out, quotes, supply, sales)
    q2, s2, v2 = quotes.copy(), supply.copy(), sales.copy()
    # unequal shocks: an equal one cancels in the features taken relative to the day's median item
    for f, cols in (
        (q2, ["p"]),
        (s2, ["min_ask", "p25_ask", "median_ask", "n", "d5"]),
        (v2, ["sales_7d", "median_30d"]),
    ):
        later = f["d"] > day
        f.loc[later, cols] = f.loc[later, cols].mul(1 + f.loc[later, "item_slug"].str[4:].astype(int), axis=0)
    x2, _ = lb.build(out, q2, s2, v2)
    keep = x["d"] <= day
    pd.testing.assert_frame_equal(x.loc[keep, features], x2.loc[keep, features])
    assert not np.allclose(x.loc[~keep, "ret7"], x2.loc[~keep, "ret7"], equal_nan=True)


def test_training_labels_clear_the_embargo(monkeypatch):
    import lightgbm as lgb
    from models.forecaster import embargo_days

    x, features = lb.build(*_raw())
    monkeypatch.setattr(lb, "FIRST_CUT", pd.Timestamp("2026-10-05"))
    seen = []

    class Fake:
        def predict(self, f):
            return np.zeros(len(f))

    monkeypatch.setattr(lgb, "Dataset", lambda f, y: f)
    monkeypatch.setattr(lgb, "train", lambda params, data, n: seen.append(x.loc[data.index, "d"].max()) or Fake())
    p = lb.predict(x, features, pd.Timestamp("2026-10-20"))
    cuts = [pd.Timestamp("2026-10-05") + pd.Timedelta(7 * k, "D") for k in range(3)]
    assert seen[::2] == [c - pd.Timedelta(embargo_days(lb.H), "D") for c in cuts]
    assert p["d"].min() == cuts[0] and p["d"].max() == pd.Timestamp("2026-10-20")


def _band(half: float):
    rng = np.random.default_rng(1)
    d = np.repeat(pd.date_range("2026-10-01", periods=40, freq="D"), 100)
    return pd.DataFrame({"d": d, "tier": 1, "y": rng.normal(0, 0.05, len(d)), "m_lo": -half, "m_hi": half})


def test_rescale_corrects_a_wide_band_using_only_resolved_dates():
    p = _band(0.12)
    _, hi = lb.rescale(p, "m_lo", "m_hi")
    assert hi[:400].tolist() == [0.12] * 400  # nothing resolved yet
    assert 0.05 < hi[-1] < 0.08  # the 90th percentile of the true move is 0.064
    changed = p.assign(y=p["y"].where(p["d"] < p["d"].max() - pd.Timedelta(lb.H, "D"), 9.0))
    assert lb.rescale(changed, "m_lo", "m_hi")[1][-1] == hi[-1]


def test_window_takes_the_first_dates_and_counts_the_rest():
    dates = pd.date_range("2026-12-20", periods=30, freq="D")
    got, have = lb.window(dates)
    assert (got[0], got[-1], len(got), have) == (lb.WINDOW_START, pd.Timestamp("2027-01-12"), 20, 26)


def test_short_window_refuses_and_computes_nothing(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(lb, "load", lambda _: (pd.DataFrame({"d": pd.date_range("2026-12-24", periods=19)}),) * 4)
    monkeypatch.setattr(lb, "build", lambda *_: pytest.fail("built before the window was complete"))
    assert lb.main(["--read", "--archive-dir", str(tmp_path)]) == 2
    assert "REFUSED: 19" in capsys.readouterr().out


def test_verdict_passes_when_every_bar_holds():
    assert lb.verdict(GOOD) == ("PASS", [])


@pytest.mark.parametrize(
    "key,value",
    [
        ("served", (0.98, 0.95, 0.99)),
        ("served", (0.96, 0.90, 1.01)),
        ("rescaled", (0.99, 0.95, 0.995)),
        ("rescaled", (0.97, 0.93, 1.02)),
        ("live", (1.01, 0.97, 1.04)),
        ("coverage", {"c": 0.69, "s": 0.71, "r": 0.75}),
        ("tiers", {1: (100, 0.66, 0.72)}),
    ],
)
def test_each_bar_can_fail_alone(key, value):
    r = copy.deepcopy(GOOD) | {key: value}
    v, failed = lb.verdict(r)
    assert v == "FAIL" and len(failed) == 1


def test_a_placebo_that_does_not_lose_voids_the_read():
    assert lb.verdict(GOOD | {"placebo": 0.99})[0] == "VOID"


def test_coverage_is_judged_by_distance_from_target_not_by_being_wider():
    assert lb.verdict(GOOD | {"coverage": {"c": 0.79, "s": 0.88, "r": 0.8}})[0] == "PASS"
