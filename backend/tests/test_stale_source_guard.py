"""A frozen ask feed must stop voting once its quote has not moved for
STALE_RUN_DAYS consecutive observations.

`aggregator_youpin` repeated every item's price from 2026-09-02 and kept voting
in ~69% of item-days (docs/specs/2026-12-21-stale-source-guard-design.md).
"""

from datetime import date, timedelta

import pandas as pd
from models.forecaster import ItemForecaster
from models.item_parser import STALE_RUN_DAYS, drop_stale_ballots, stale_run_days_setting

D0 = date(2026, 10, 1)


def _rows(days_prices, source="aggregator_youpin", item="item-a"):
    return pd.DataFrame(
        [(item, D0 + timedelta(days=d - 1), p, 1.0, source) for d, p in days_prices],
        columns=["item_id", "date", "price", "volume", "source"],
    )


def _kept_days(df):
    return sorted({(d - D0).days + 1 for d in df["date"]})


def test_default_is_eight(monkeypatch):
    monkeypatch.delenv("STALE_RUN_DAYS", raising=False)
    assert STALE_RUN_DAYS == 8
    assert stale_run_days_setting() == 8
    monkeypatch.setenv("STALE_RUN_DAYS", "0")
    assert stale_run_days_setting() == 0


def test_identical_for_run_days_is_dropped_from_that_day():
    out = drop_stale_ballots(_rows([(d, 100.0) for d in range(1, 11)]), run_days=8)
    assert _kept_days(out) == [1, 2, 3, 4, 5, 6, 7]


def test_changed_price_resets_run():
    rows = [(d, 100.0) for d in range(1, 5)] + [(d, 101.0) for d in range(5, 13)]
    out = drop_stale_ballots(_rows(rows), run_days=8)
    assert _kept_days(out) == list(range(1, 12))


def test_gap_does_not_reset_run():
    days = [1, 2, 3, 10, 11, 12, 13, 14]
    out = drop_stale_ballots(_rows([(d, 100.0) for d in days]), run_days=8)
    assert _kept_days(out) == [1, 2, 3, 10, 11, 12, 13]


def test_two_prices_same_day_resets_run():
    rows = [(d, 100.0) for d in range(1, 13)] + [(4, 120.0)]
    out = drop_stale_ballots(_rows(rows), run_days=8)
    # Day 4 is two-valued, so it restarts the run, and day 5 cannot equal a
    # two-valued predecessor and restarts it again: days 5..11 are runs 1..7,
    # day 12 is run 8 and drops. Both day-4 rows are kept.
    assert _kept_days(out) == list(range(1, 12))
    assert len(out[out["date"] == D0 + timedelta(days=3)]) == 2


def test_null_source_exempt():
    out = drop_stale_ballots(_rows([(d, 5.0) for d in range(1, 31)], source=None), run_days=8)
    assert len(out) == 30


def test_run_days_zero_disables():
    df = _rows([(d, 100.0) for d in range(1, 31)])
    out = drop_stale_ballots(df, run_days=0)
    assert len(out) == 30


def test_runs_are_per_item_and_source():
    a = _rows([(d, 100.0) for d in range(1, 11)], item="item-a")
    b = _rows([(d, 100.0) for d in range(5, 11)], item="item-b")
    c = _rows([(d, 100.0) for d in range(1, 11)], item="item-a", source="aggregator_buff163")
    out = drop_stale_ballots(pd.concat([a, b, c], ignore_index=True), run_days=8)
    assert len(out[out["item_id"] == "item-b"]) == 6
    assert len(out[(out["item_id"] == "item-a") & (out["source"] == "aggregator_buff163")]) == 7


def test_vote_ignores_frozen_source(monkeypatch):
    monkeypatch.delenv("STALE_RUN_DAYS", raising=False)
    frames = [_rows([(d, 100.0) for d in range(1, 11)])]
    for k, src in enumerate(["aggregator_buff163", "aggregator_csfloat", "aggregator_skinport"]):
        frames.append(_rows([(d, 50.0 + k + 0.1 * d) for d in range(1, 11)], source=src))
    voted = ItemForecaster._apply_multi_source_voting(pd.concat(frames, ignore_index=True))
    late = voted[voted["date"] >= D0 + timedelta(days=7)].sort_values("date")
    for _, r in late.iterrows():
        d = (r["date"] - D0).days + 1
        assert r["price"] == 51.0 + 0.1 * d
        assert r["n_ask_sources"] == 3
