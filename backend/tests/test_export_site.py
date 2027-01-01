"""The public-site export (docs/specs/2026-12-16-public-site-design.md)."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import pandas as pd
import pytest
from db import ops_store
from scripts import export_site

from tests._rows import ForecastOutcome, Item, ItemForecast

FD = dt.date(2026, 12, 16)


@pytest.fixture(autouse=True)
def _no_price_archive(monkeypatch):
    """main() reads the price archive for item history; the tests have none."""
    monkeypatch.setattr(export_site, "load_history", lambda fd, names: {})


def _read():
    return ops_store.reader(("item_forecasts", "forecast_outcomes", "items"))


def _items(session):
    session.add(Item(id=1, item_id="ak-redline", name="AK-47 | Redline (Field-Tested)", type="skin", is_backfilled=1))
    session.add(Item(id=2, item_id="cheap", name="Cheap Sticker", type="sticker", is_backfilled=1))
    session.add(Item(id=3, item_id="gone", name="Not Served", type="skin", is_backfilled=0))


def _forecast(session, fid, item_id, fd, h, low, high, price):
    session.add(
        ItemForecast(
            id=fid,
            item_id=item_id,
            forecast_date=fd,
            horizon_days=h,
            price_low=low,
            price_mid=(low + high) / 2,
            price_high=high,
            current_price=price,
            direction="up",
            confidence="high",
        )
    )


def _seed_forecasts(session):
    _items(session)
    _forecast(session, 1, 1, FD - dt.timedelta(days=1), 3, 1.0, 2.0, 10.0)  # older date: ignored
    _forecast(session, 2, 1, FD, 3, 9.0, 11.0, 10.0)
    _forecast(session, 3, 1, FD, 7, 8.5, 11.5, 10.0)
    _forecast(session, 4, 2, FD, 3, 0.4, 0.6, 0.5)  # sub-$1
    _forecast(session, 5, 3, FD, 3, 9.0, 11.0, 10.0)  # not served
    session.commit()


def _outcome(session, n, fd, h, price, actual, item_id=1):
    session.add(
        ForecastOutcome(
            forecast_id=n,
            item_id=item_id,
            forecast_date=fd,
            horizon_days=h,
            target_date=fd + dt.timedelta(days=h),
            base_price=price,
            current_price=price,
            predicted_price_low=price * 0.9,
            predicted_price_mid=price,
            predicted_price_high=price * 1.1,
            actual_price=actual,
            direction_correct=1,
            abs_error=0.1,
        )
    )


def test_build_items_latest_date_only_and_skips_sub_dollar(session):
    _seed_forecasts(session)
    fd, items = export_site.build_items(_read())
    assert fd == FD
    assert [i["id"] for i in items] == [1]
    assert items[0]["ranges"] == {"3": {"low": 9.0, "high": 11.0}, "7": {"low": 8.5, "high": 11.5}}
    assert items[0]["tier"] == 2 and "mid" not in items[0]["ranges"]["3"]
    assert items[0]["name"] == "AK-47 | Redline (Field-Tested)"


def test_missing_horizon_is_absent_not_null(session):
    _seed_forecasts(session)
    _, items = export_site.build_items(_read())
    assert "30" not in items[0]["ranges"]


def test_accuracy_hit_rate_and_thin_cell_is_none(session):
    _items(session)
    d = dt.date(2026, 12, 1)
    for k in range(250):  # tier 2 ($10): 200 inside [9, 11], 50 outside
        _outcome(session, k, d, 3, 10.0, 10.0 if k < 200 else 13.0)
    for k in range(50):  # tier 3 ($50): too thin
        _outcome(session, 1000 + k, d, 3, 50.0, 50.0)
    session.commit()
    acc = export_site.build_accuracy(_read())
    assert acc["by_tier"]["3"]["2"] == pytest.approx(0.8)
    assert acc["by_tier"]["3"]["3"] is None
    assert acc["window_dates"] == 30


def test_accuracy_uses_only_last_window_dates(session):
    _items(session)
    start = dt.date(2026, 11, 1)
    for k in range(31):  # the oldest date is all misses; it falls outside a 30-date window
        _outcome(session, k, start + dt.timedelta(days=k), 3, 10.0, 99.0 if k == 0 else 10.0)
    session.commit()
    assert export_site.build_accuracy(_read(), min_rows=1)["by_tier"]["3"]["2"] == 1.0


def test_accuracy_skips_sub_dollar_and_unestablished(session):
    _items(session)
    d = dt.date(2026, 12, 1)
    _outcome(session, 1, d, 3, 10.0, 10.0)
    _outcome(session, 2, d, 3, 10.0, 99.0, item_id=3)  # not established
    _outcome(session, 3, d, 3, 0.5, 9.0, item_id=2)  # sub-$1
    session.commit()
    acc = export_site.build_accuracy(_read(), min_rows=1)
    assert acc["by_tier"]["3"] == {"1": None, "2": 1.0, "3": None, "4": None, "5": None}


def test_weekly_series(session):
    _items(session)
    for k in range(14):
        _outcome(session, k, dt.date(2026, 11, 30) + dt.timedelta(days=k), 7, 10.0, 10.0 if k < 7 else 99.0)
    session.commit()
    weekly = export_site.build_accuracy(_read(), min_rows=1)["weekly"]
    assert weekly == [
        {"week": "2026-11-30", "horizon": 7, "hit_rate": 1.0},
        {"week": "2026-12-07", "horizon": 7, "hit_rate": 0.0},
    ]


def test_write_site_data_refuses_empty_and_leaves_old_output(tmp_path, session):
    _items(session)
    session.commit()
    out = tmp_path / "data"
    out.mkdir()
    (out / "keep.txt").write_text("old")
    with pytest.raises(RuntimeError, match="no forecasts"):
        export_site.write_site_data(out, _read())
    assert (out / "keep.txt").read_text() == "old"


def test_write_site_data_files(tmp_path, session):
    _seed_forecasts(session)
    counts = export_site.write_site_data(tmp_path / "data", _read())
    assert counts["items"] == 1
    meta = json.loads((tmp_path / "data/meta.json").read_text())
    assert meta["forecast_date"] == "2026-12-16" and meta["n_items"] == 1
    item = (tmp_path / "data/item/1.json").read_text()
    assert json.loads(item)["forecast_date"] == "2026-12-16"
    assert "direction" not in item and "confidence" not in item
    assert json.loads((tmp_path / "data/items.json").read_text()) == [
        {
            "id": 1,
            "name": "AK-47 | Redline (Field-Tested)",
            "tier": 2,
            "current_price": 10.0,
            "img": None,
            "color": None,
            "c7": None,
            "c30": None,
            "range7": [8.5, 11.5],
            "spark": [None] * 30,
            "stability": None,
        }
    ]
    assert "by_tier" in json.loads((tmp_path / "data/accuracy.json").read_text())


def test_cli_exits_1_when_empty(tmp_path, session, capsys):
    _items(session)
    session.commit()
    assert export_site.main(["--out", str(tmp_path / "data")]) == 1


def test_accuracy_reports_each_horizons_own_window(session):
    _items(session)
    start = dt.date(2026, 11, 1)
    for k in range(31):  # h=3 runs 31 dates; h=7 stops 5 dates earlier
        _outcome(session, k, start + dt.timedelta(days=k), 3, 10.0, 10.0)
    for k in range(26):
        _outcome(session, 100 + k, start + dt.timedelta(days=k), 7, 10.0, 10.0)
    session.commit()
    w = export_site.build_accuracy(_read(), min_rows=1)["windows"]
    assert w["3"] == {"start": "2026-11-02", "end": "2026-12-01"}  # last 30 of 31 dates
    assert w["7"] == {"start": "2026-11-01", "end": "2026-11-26"}  # only 26 dates exist
    assert w["14"] is None and w["30"] is None  # no scored rows


# --- the 95% range (docs/changelog/2026-12-23-site-95-range.md) ---------------------------------


def test_widen_is_the_band_at_k_1_and_symmetric_in_log():
    lo, hi = export_site.widen(8.0, 12.5, 1.0)
    assert (lo, hi) == pytest.approx((8.0, 12.5))
    lo, hi = export_site.widen(8.0, 12.5, 2.0)
    c = (8.0 * 12.5) ** 0.5
    assert lo == pytest.approx(c * (8.0 / c) ** 2) and hi == pytest.approx(c * (12.5 / c) ** 2)
    assert lo < 8.0 and hi > 12.5


def _wide_frame(rows):
    """rows: (forecast_date, horizon, price, low, high, actual)."""
    return export_site.outcome_frame(rows)


def test_wide_factor_uses_only_outcomes_resolved_before_asof():
    asof = dt.date(2026, 12, 20)
    old = [(dt.date(2026, 12, 1), 3, 10.0, 9.0, 11.0, 10.0)] * 300  # all inside: k = 1
    late = [(dt.date(2026, 12, 18), 3, 10.0, 9.0, 11.0, 30.0)] * 300  # resolves 12-21: not yet known
    f = export_site.wide_factors(_wide_frame(old + late), asof)
    assert f[3][2] == pytest.approx(1.0)


def test_wide_factor_floors_at_1_and_widens_for_misses():
    asof = dt.date(2026, 12, 20)
    inside = [(dt.date(2026, 12, 1), 3, 10.0, 9.0, 11.0, 10.0)] * 200
    far = [(dt.date(2026, 12, 2), 3, 10.0, 9.0, 11.0, 14.0)] * 100  # a third miss far above
    f = export_site.wide_factors(_wide_frame(inside + far), asof)
    assert f[3][2] > 1.5
    _, hi95 = export_site.widen(9.0, 11.0, f[3][2])
    assert hi95 >= 14.0 - 1e-6  # the far misses are now inside


def test_thin_tier_falls_back_to_pooled_and_no_factor_when_pooled_is_thin():
    asof = dt.date(2026, 12, 20)
    t2 = [(dt.date(2026, 12, 1), 3, 10.0, 9.0, 11.0, 10.0)] * 250
    t4 = [(dt.date(2026, 12, 1), 3, 200.0, 180.0, 220.0, 400.0)] * 5
    f = export_site.wide_factors(_wide_frame(t2 + t4), asof)
    assert f[3][4] == f[3]["pooled"]
    thin = export_site.wide_factors(_wide_frame(t4), asof)
    assert 3 not in thin


def test_items_carry_the_95_range_when_a_factor_exists(session):
    _seed_forecasts(session)
    for n in range(250):
        _outcome(session, 100 + n, FD - dt.timedelta(days=10), 3, 10.0, 10.0 if n % 5 else 13.0)
    session.commit()
    _, items = export_site.build_items(_read())
    r3 = items[0]["ranges"]["3"]
    assert r3["low95"] < r3["low"] and r3["high95"] > r3["high"]
    assert "low95" not in items[0]["ranges"]["7"]  # no resolved h=7 outcomes


def test_accuracy_reports_walk_forward_95_hit_rate(session):
    _items(session)
    n = 0
    for d in range(40):
        fd = dt.date(2026, 11, 1) + dt.timedelta(days=d)
        for i in range(10):
            n += 1
            _outcome(session, n, fd, 3, 10.0, 10.0 if i % 5 else 12.0)  # 20% land outside the 80% band
    session.commit()
    acc = export_site.build_accuracy(_read(), min_rows=50)
    assert acc["by_tier"]["3"]["2"] == pytest.approx(0.8)
    assert acc["by_tier_95"]["3"]["2"] == pytest.approx(1.0)
    assert acc["wide"]["live_from"] == export_site.WIDE_LIVE_FROM


# --- ratings, private until switched on (docs/specs/2026-12-23-rating-pages-design.md) ----------


def _log(rows):
    """rows: (forecast_date, item name, rank_pct, rating)."""
    log = pd.DataFrame(rows, columns=["forecast_date", "item_slug", "rank_pct", "rating"])
    log["forecast_date"] = pd.to_datetime(log["forecast_date"])
    return log.assign(current_price=10.0, created_at=log["forecast_date"] + pd.Timedelta(27, "h"))


def _moves(log, moves):
    return log[["forecast_date", "item_slug"]].assign(official=moves)


def test_ratings_are_off_and_the_workflow_cannot_preview_them():
    assert export_site.RATINGS_PUBLIC is False
    site = Path(__file__).resolve().parents[2] / ".github" / "workflows" / "site.yml"
    assert "preview-ratings" not in site.read_text()


def test_nothing_in_the_public_files_mentions_a_rating_while_off(session, tmp_path, monkeypatch):
    _seed_forecasts(session)
    monkeypatch.setattr(export_site, "load_ratings", lambda: pytest.fail("the private log was read"))
    assert export_site.main(["--out", str(tmp_path / "data")]) == 0
    files = [p for p in (tmp_path / "data").rglob("*") if p.is_file()]
    assert files and not [p for p in files if "rating" in p.read_text() or p.name in ("movers.json", "picks.json")]


def test_preview_writes_ratings(session, tmp_path, monkeypatch):
    _seed_forecasts(session)
    log = _log([(FD, "AK-47 | Redline (Field-Tested)", 1.0, "strong"), (FD, "Not Shown", 0.5, "weak")])
    monkeypatch.setattr(export_site, "load_ratings", lambda: (log, _moves(log, [None, None])))
    assert export_site.main(["--out", str(tmp_path / "data"), "--preview-ratings"]) == 0
    read = lambda n: json.loads((tmp_path / "data" / n).read_text())  # noqa: E731
    assert read("meta.json")["ratings"] is True
    assert read("item/1.json")["rating"] == {"label": "strong", "place": 1, "of": 2}
    assert [m["id"] for m in read("movers.json")["all"]["strongest"]] == [1]
    assert read("movers.json")["all"]["weakest"] == []  # rated, but not an item the site shows
    assert read("picks.json") == {"days": [], "summary": None, "groups": {}}


def test_a_missed_night_shows_no_rating():
    items = [{"id": 1, "name": "A", "tier": 1, "current_price": 2.0}]
    log = _log([(FD - dt.timedelta(days=1), "A", 1.0, "strong")])
    assert export_site.add_ratings(items, log, FD) is None
    assert "rating" not in items[0]


def test_price_filter_ranks_each_group_alone_and_hides_unproven_lists():
    n = 40  # cheap items hold every top place; the dear group's best is only average overall
    names, price = [f"i{k}" for k in range(n)], [30.0] * 20 + [2.0] * 20
    log = _log([(FD, name, (k + 1) / n, "average") for k, name in enumerate(names)]).assign(current_price=price)
    items = [{"id": k, "name": names[k], "tier": 3 if k < 20 else 1, "current_price": price[k]} for k in range(n)]
    m = export_site.add_ratings(items, log, FD)
    assert {k: list(v) for k, v in m.items()} == {
        "all": ["strongest", "weakest"], "1": ["strongest", "weakest"], "3": ["strongest"],
    }  # fmt: skip
    assert [x["id"] for x in m["all"]["strongest"]] == [39, 38, 37, 36]
    assert [x["id"] for x in m["3"]["strongest"]] == [19, 18]
    assert [x["id"] for x in m["1"]["weakest"]] == [20, 21]


def _day_log(day):
    names = [f"i{k}" for k in range(20)]
    label = ["weak"] * 2 + ["average"] * 16 + ["strong"] * 2
    return _log([(day, n, (k + 1) / 20, label[k]) for k, n in enumerate(names)])


def test_picks_keep_the_losers_and_the_market_beside_them():
    log = _day_log(dt.date(2026, 12, 1))
    moves = [0.05, 0.04] + [0.0] * 16 + [-0.10, 0.02]  # one strong pick lost badly, both weak ones won
    p = export_site.build_picks(log, _moves(log, moves), {"i19": 7})
    day = p["days"][0]
    assert [(x["name"], x["move"], x["id"]) for x in day["strong"]] == [("i19", 0.02, 7), ("i18", -0.1, None)]
    assert [x["name"] for x in day["weak"]] == ["i0", "i1"]
    assert day["beat"] == 0.5 and day["market"] == 0.0
    assert p["summary"]["n_days"] == 1 and p["summary"]["days_won"] == 0
    assert p["groups"] == {"2": {"n_days": 1, "beat": 0.5}}  # every item here is $10


def test_picks_skip_unfinished_and_late_days():
    done, late, open_ = (_day_log(dt.date(2026, 12, d)) for d in (1, 2, 3))
    late["created_at"] += pd.Timedelta(5, "D")
    log = pd.concat([done, late, open_], ignore_index=True)
    moves = _moves(log, 0.01)[log["forecast_date"] < pd.Timestamp("2026-12-03")]
    assert [d["date"] for d in export_site.build_picks(log, moves, {})["days"]] == ["2026-12-01"]


# --- price history and pictures (docs/changelog/2026-12-27-site-redesign.md) ----------------------


def _price_rows(days: dict[int, dict[str, float]]) -> str:
    """days: {days before FD: {source: price}} as voting input rows for item "A"."""
    values = ", ".join(
        f"('A', DATE '{FD - dt.timedelta(days=ago)}', {price}, 0.0, '{source}')"
        for ago, quotes in days.items()
        for source, price in quotes.items()
    )
    return f"SELECT * FROM (VALUES {values}) t(item_id, date, price, volume, source)"


def test_history_is_the_voted_three_day_median_ending_at_the_forecast_date():
    venues = ("aggregator_buff163", "aggregator_csfloat", "aggregator_skinport")
    days = {ago: dict.fromkeys(venues, p) for ago, p in ((2, 10.0), (1, 30.0), (0, 12.0))}
    days[0]["aggregator_buff163_buy"] = 1.0  # a bid never votes
    days[0]["aggregator_steam_90d"] = 99.0  # nor a trailing average
    prices, sources = export_site.voted_history(_price_rows(days), FD)["A"]
    assert len(prices) == export_site.HISTORY_DAYS
    assert prices[-3:] == [10.0, 20.0, 12.0] and prices[-4] is None
    assert sources[-1] == 3


def test_change_needs_enough_marketplaces_at_both_ends():
    prices = [None] * 82 + [10.0] + [None] * 6 + [12.0]
    assert export_site.change_pct((prices, [3] * 90), 7) == 20.0
    assert export_site.change_pct((prices, [3] * 82 + [2] + [3] * 7), 7) is None
    assert export_site.change_pct((prices, [3] * 90), 30) is None


def test_images_match_exactly_or_by_base_name_and_never_fail_the_export(session, tmp_path):
    _seed_forecasts(session)
    path = tmp_path / "all.json"
    path.write_text(
        json.dumps(
            {"x": {"name": "AK-47 | Redline", "image": "https://example.test/ak.png", "rarity": {"color": "#d32ce6"}}}
        )
    )
    export_site.write_site_data(tmp_path / "data", _read(), images=export_site.load_images(path))
    assert json.loads((tmp_path / "data/item/1.json").read_text())["img"] == "https://example.test/ak.png"
    assert json.loads((tmp_path / "data/item/1.json").read_text())["color"] == "#d32ce6"
    path.write_text("<html>")
    assert export_site.load_images(path) == {}
    assert export_site.load_images(tmp_path / "missing.json") == {}


# --- new releases (docs/changelog/2026-12-30-site-new-release-record.md) -------------------------


def _young(session):
    released = dt.datetime(2026, 7, 8)
    session.add(Item(id=9, item_id="new", name="New Skin", type="skin", is_backfilled=0, release_date=released))


def test_a_new_release_is_flagged_and_an_established_item_is_not(session):
    _seed_forecasts(session)
    _young(session)
    _forecast(session, 9, 9, FD, 3, 9.0, 11.0, 10.0)
    session.commit()
    _, items = export_site.build_items(_read())
    assert {i["id"]: i.get("new_release") for i in items} == {1: None, 9: True}


def test_new_releases_have_their_own_record_and_leave_the_tables_alone(session):
    _items(session)
    _young(session)
    start = dt.date(2026, 11, 20)
    for k in range(10):  # established always inside; new releases miss on the last 7 dates
        _outcome(session, k, start + dt.timedelta(days=k), 3, 10.0, 10.0)
        _outcome(session, 100 + k, start + dt.timedelta(days=k), 3, 10.0, 10.0 if k < 3 else 13.0, item_id=9)
    session.commit()
    acc = export_site.build_accuracy(_read(), min_rows=1)
    assert acc["by_tier"]["3"]["2"] == 1.0
    new = acc["new_releases"]
    assert (new["hit_rate"], new["recent_hit_rate"], new["hit_rate_95"]) == (0.3, 0.0, None)
    assert (new["horizon"], new["start"], new["end"]) == (3, "2026-11-20", "2026-11-29")


def test_new_release_record_is_none_when_thin(session):
    _items(session)
    _outcome(session, 1, dt.date(2026, 12, 1), 3, 10.0, 10.0)
    session.commit()
    assert export_site.build_accuracy(_read())["new_releases"] is None
