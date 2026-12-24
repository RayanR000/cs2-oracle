"""The private ratings log and its read (docs/research/2026-12-23-skin-ratings-preregistration.md), on synthetic data."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import yaml
from scripts import item_ratings as ir
from scripts import item_ratings_read as rr
from scripts.learned_band_h3_read import ASK_VENUES, BID, LIVE

N_ITEMS, N_DAYS = 40, 60
DAYS = pd.date_range("2026-09-10", periods=N_DAYS, freq="D")
ASOF = pd.Timestamp("2026-11-01")


def _data() -> dict[str, pd.DataFrame]:
    rng = np.random.default_rng(0)
    slugs = [f"item{i}" for i in range(N_ITEMS)]
    logp = pd.DataFrame(1.5 + rng.normal(0, 0.02, (N_DAYS, N_ITEMS)).cumsum(axis=0), DAYS, slugs)
    long = logp.rename_axis("d").reset_index().melt("d", var_name="item_slug", value_name="lp")
    key, price = long[["item_slug", "d"]], np.exp(long["lp"])
    quotes = pd.concat([key.assign(s=s, p=price * np.exp(rng.normal(0, 0.005, len(long)))) for s in (*LIVE, BID)])
    ask = dict(min_ask=price, p25_ask=price, median_ask=price, n=10.0, d5=5.0, age=3.0, inflow=1.0)
    supply = pd.concat([key.assign(s=s, **ask) for s in ASK_VENUES])
    sales = key.assign(sales_24h=1.0, sales_7d=5.0, sales_30d=9.0, sales_90d=9.0, median_30d=price)
    served = key.assign(base=price, mid=price * 1.01, lo=price * 0.9, hi=price * 1.1)
    return {"served": served, "quotes": quotes, "supply": supply, "sales": sales}


@pytest.fixture(autouse=True)
def small_panel(monkeypatch):
    monkeypatch.setattr(ir, "MIN_TRAIN_DATES", 10)
    monkeypatch.setattr(ir, "MIN_RATED", 10)
    monkeypatch.setattr(ir, "N_TREES", 5)
    monkeypatch.setattr(ir, "LGB_PARAMS", {**ir.LGB_PARAMS, "min_child_samples": 20, "num_threads": 1})


def test_a_past_day_rates_the_same_with_and_without_the_future():
    """The replay slices one full panel; the nightly run only ever has data up to its own day."""
    data = _data()
    full = ir.rate(*ir.panel(data), ASOF)
    live = ir.rate(*ir.panel(ir.cut(data, ASOF)), ASOF)
    pd.testing.assert_frame_equal(full, live)


def test_training_moves_have_finished_by_the_rating_day(monkeypatch):
    import lightgbm as lgb

    x, features = ir.panel(_data())
    r = ir.rate(x, features, ASOF)
    assert r["train_last_date"].max() == ASOF - pd.Timedelta(ir.ENTRY_LAG + ir.H, "D")
    seen = {}
    real = lgb.Dataset
    monkeypatch.setattr(lgb, "Dataset", lambda f, y: seen.update(n=len(f)) or real(f, y))
    ir.rate(x, features, ASOF)
    done = (x["d"] <= ASOF - pd.Timedelta(ir.ENTRY_LAG + ir.H, "D")) & x["label"].notna()
    assert seen["n"] == done.sum()


def test_the_move_starts_a_day_after_the_rating():
    live = pd.DataFrame({"a": np.arange(20.0) ** 2}, pd.date_range("2026-11-01", periods=20, freq="D"))
    rows = pd.DataFrame({"d": [pd.Timestamp("2026-11-03"), pd.Timestamp("2026-11-15")], "item_slug": ["a", "a"]})
    got = ir.late_move(live, rows)
    assert got[0] == 10.0**2 - 3.0**2  # 11-04 to 11-11
    assert np.isnan(got[1])  # not finished
    assert np.isnan(ir.late_move(live, rows.assign(item_slug="missing"))).all()


def test_live_price_needs_three_venues():
    q = pd.DataFrame(
        {"d": ASOF, "item_slug": ["a"] * 3 + ["b"] * 2, "s": [*LIVE[:3], *LIVE[:2]], "p": [1.0, 2.0, 4.0, 5.0, 5.0]}
    )
    p = ir.live_price(q)
    assert p.loc[ASOF, "a"] == pytest.approx(np.log(2.0))
    assert "b" not in p.columns or np.isnan(p.loc[ASOF, "b"])


def test_labels_split_the_day():
    r = ir.rate(*ir.panel(_data()), ASOF)
    assert r["rating"].value_counts().to_dict() == {"strong": 4, "above": 8, "average": 16, "below": 8, "weak": 4}
    assert set(r.loc[r["rank_pct"] > rr.TOP, "rating"]) == {"strong"}
    assert set(r.loc[r["rank_pct"] <= rr.BOTTOM, "rating"]) == {"weak"}


def test_items_without_a_live_price_are_not_rated():
    data = _data()
    q = data["quotes"]
    data["quotes"] = q[~((q["item_slug"] == "item3") & (q["d"] == ASOF))]
    assert "item3" not in set(ir.rate(*ir.panel(data), ASOF)["item_slug"])


def _run(tmp_path, monkeypatch, now, data=None):
    monkeypatch.setattr(ir, "load", lambda _: ir.cut(data or _data(), ASOF))
    return ir.run(tmp_path, now)


def test_first_write_wins(tmp_path, monkeypatch):
    now = datetime(2026, 11, 2, 3, tzinfo=UTC)
    assert _run(tmp_path, monkeypatch, now) == (ASOF, N_ITEMS)
    before = ir.log_path(tmp_path, ASOF).read_bytes()
    assert _run(tmp_path, monkeypatch, now) == (ASOF, 0)
    assert ir.log_path(tmp_path, ASOF).read_bytes() == before
    log = ir.read_log(tmp_path)
    assert list(log.columns) == ir.COLUMNS and len(log) == N_ITEMS


def test_a_second_day_is_added_to_the_month(tmp_path):
    r = ir.rate(*ir.panel(_data()), ASOF)
    now = datetime(2026, 11, 2, 3, tzinfo=UTC)
    ir.append(tmp_path, r, now)
    ir.append(tmp_path, r.assign(forecast_date=ASOF + pd.Timedelta(1, "D")), now)
    assert ir.read_log(tmp_path)["forecast_date"].nunique() == 2


def test_an_old_day_is_never_filled_in(tmp_path, monkeypatch):
    with pytest.raises(ir.NotRated, match="never filled in"):
        _run(tmp_path, monkeypatch, datetime(2026, 11, 3, 3, tzinfo=UTC))
    assert ir.read_log(tmp_path).empty


@pytest.mark.parametrize("name", ["quotes", "supply"])
def test_stale_inputs_are_refused(tmp_path, monkeypatch, name):
    data = _data()
    data[name] = data[name][data[name]["d"] < ASOF]
    with pytest.raises(ir.NotRated, match=name):
        _run(tmp_path, monkeypatch, datetime(2026, 11, 2, 3, tzinfo=UTC), data)


# --- read --------------------------------------------------------------------------------------


def _picks(signal: float, n_days=20, n=100) -> pd.DataFrame:
    rng = np.random.default_rng(1)
    parts = []
    for d in pd.date_range(rr.WINDOW_START, periods=n_days, freq="D"):
        rank = rng.permutation(np.arange(1, n + 1)) / n
        move = signal * (rank - 0.5) + rng.normal(0, 0.03, n)
        noise = {k: rng.normal(size=n) for k in rr.RIVALS}
        price = np.resize([2.0, 10.0], n)  # two price groups of 50
        parts.append(
            pd.DataFrame(
                {"forecast_date": d, "rank_pct": rank, "current_price": price, "official": move, "live": move, **noise}
            )
        )
    return pd.concat(parts, ignore_index=True)


def test_a_real_signal_passes_and_noise_fails():
    good, bad = rr.evaluate(_picks(0.10)), rr.evaluate(_picks(0.0))
    assert good["verdict"] == "PASS" and good["failed"] == []
    assert bad["verdict"] == "FAIL"
    assert "PASS" in rr.render(good, "T") and "failed:" in rr.render(bad, "T")


def test_one_yardstick_is_not_enough():
    p = _picks(0.10)
    p["live"] = np.random.default_rng(2).normal(0, 0.03, len(p))
    res = rr.evaluate(p)
    assert res["verdict"] == "FAIL" and all(f.startswith("live") for f in res["failed"])


def test_losing_to_the_served_centre_fails():
    p = _picks(0.10)
    p["base_served_centre"] = p["official"]
    assert any("served centre" in f for f in rr.evaluate(p)["failed"])


def test_a_price_group_is_ranked_and_judged_only_against_itself():
    p = _picks(0.10, n_days=1)
    cheap = p["current_price"] == 2.0
    p.loc[cheap, "rank_pct"] = 0.5 + p.loc[cheap, "rank_pct"] / 2  # every overall top pick is now a cheap item
    p.loc[~cheap, "rank_pct"] = p.loc[~cheap, "rank_pct"] / 2
    p.loc[cheap, "official"] += 1.0
    g = rr.in_group(p, 2)
    assert set(g["current_price"]) == {10.0} and (g["rank_pct"] > rr.TOP).sum() == 5
    assert rr.per_day(g, "official")["market"].iloc[0] == p.loc[~cheap, "official"].median()


def test_lag_counts_weak_picks_below_the_market():
    p = pd.DataFrame(
        {"forecast_date": ASOF, "rank_pct": np.arange(1, 21) / 20, "m": [-1.0, 5.0, *[0.0] * 16, 2.0, -3.0]}
    )
    t = rr.per_day(p, "m").iloc[0]
    assert t["beat"] == 0.5 and t["lag"] == 0.5


def test_groups_are_reported_and_never_decide():
    p = _picks(0.10)
    before = rr.evaluate(p)
    assert set(before["official"]["groups"]) == {"$1-5", "$5-20"}  # none in $20-100
    assert "within $5-20 (report only" in rr.render(before, "T")
    small = p.groupby("forecast_date").head(30)  # 15 of each group a day
    assert rr.groups(small, "official") == {}
    unscored = p.assign(official=p["official"].where(p["current_price"] == 2.0))
    assert set(rr.groups(unscored, "official")) == {"$1-5"}
    before["official"]["groups"]["$1-5"]["beat"] = (0.0, 0.0, 0.0)
    assert rr.failures(before) == []


def _log(n_days, delay_h=27, version=ir.VERSION):
    d = pd.date_range("2026-12-23", periods=n_days, freq="D")
    return pd.DataFrame({"forecast_date": d, "created_at": d + pd.Timedelta(delay_h, "h"), "version": version})


def test_window_is_the_first_twenty_days_logged_on_time():
    days = rr.window(_log(40))
    assert len(days) == 20 and days[0] == rr.WINDOW_START  # 12-23 is before it
    assert rr.window(_log(40, delay_h=60)) == []
    assert rr.window(_log(40, version="ratings-v2")) == []
    assert rr.window(pd.DataFrame(columns=ir.COLUMNS)) == []


def test_read_waits_for_the_last_day_to_finish():
    days = rr.window(_log(40))
    done = pd.DataFrame({"forecast_date": [days[-1]]})
    assert rr.ready(days, done)
    assert not rr.ready(days, pd.DataFrame({"forecast_date": [days[-2]]}))
    assert not rr.ready(days[:-1], done)


def test_official_move_uses_the_next_days_forecast(monkeypatch):
    rows = [("a", datetime(2026, 12, 25).date(), 10.0, 11.0)]
    monkeypatch.setattr(rr.ops_store, "reader", lambda *a, **k: lambda sql: rows)
    o = rr.official_move(Path("."))
    assert o["forecast_date"].iloc[0] == pd.Timestamp("2026-12-24") and o["official"].iloc[0] == pytest.approx(0.1)


# --- workflow ----------------------------------------------------------------------------------


def test_the_nightly_step_precedes_publish_and_never_blocks():
    wf = Path(__file__).resolve().parents[2] / ".github" / "workflows" / "price-forecast.yml"
    steps = yaml.safe_load(wf.read_text())["jobs"]["forecast"]["steps"]
    names = [s.get("name") for s in steps]
    i = names.index("Item ratings (private log)")
    assert names.index("Run ML price forecasting") < i < names.index("Publish updated archive (flat history)")
    assert steps[i]["continue-on-error"] is True and steps[i]["timeout-minutes"] <= 10
    assert steps[i]["working-directory"] == "./backend"
    assert steps[i]["run"] == "python scripts/item_ratings.py --archive-dir ../archive/price-archive"
