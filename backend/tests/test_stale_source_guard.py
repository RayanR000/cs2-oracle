"""A frozen ask feed must stop voting once its quote has not moved for
STALE_RUN_DAYS consecutive observations.

`aggregator_youpin` repeated every item's price from 2026-09-02 and kept voting
in ~69% of item-days (docs/specs/2026-12-21-stale-source-guard-design.md).
"""

from datetime import date, timedelta

import numpy as np
import pandas as pd
from models.forecaster import ItemForecaster
from models.item_parser import STALE_RUN_DAYS, drop_stale_ballots, stale_ballot_mask, stale_run_days_setting

D0 = date(2026, 10, 1)


def _rows(days_prices, source="aggregator_youpin", item="item-a"):
    return pd.DataFrame(
        [(item, D0 + timedelta(days=d - 1), p, 1.0, source) for d, p in days_prices],
        columns=["item_id", "date", "price", "volume", "source"],
    )


def _unstale(df, run_days):
    """Rows the run rule alone keeps (no live-ballot fallback)."""
    return df[~stale_ballot_mask(df, run_days)]


def _kept_days(df):
    return sorted({(d - D0).days + 1 for d in df["date"]})


def test_default_is_eight(monkeypatch):
    monkeypatch.delenv("STALE_RUN_DAYS", raising=False)
    assert STALE_RUN_DAYS == 8
    assert stale_run_days_setting() == 8
    monkeypatch.setenv("STALE_RUN_DAYS", "0")
    assert stale_run_days_setting() == 0


def test_identical_for_run_days_is_dropped_from_that_day():
    out = _unstale(_rows([(d, 100.0) for d in range(1, 11)]), 8)
    assert _kept_days(out) == [1, 2, 3, 4, 5, 6, 7]


def test_changed_price_resets_run():
    rows = [(d, 100.0) for d in range(1, 5)] + [(d, 101.0) for d in range(5, 13)]
    out = _unstale(_rows(rows), 8)
    assert _kept_days(out) == list(range(1, 12))


def test_gap_does_not_reset_run():
    days = [1, 2, 3, 10, 11, 12, 13, 14]
    out = _unstale(_rows([(d, 100.0) for d in days]), 8)
    assert _kept_days(out) == [1, 2, 3, 10, 11, 12, 13]


def test_two_prices_same_day_resets_run():
    rows = [(d, 100.0) for d in range(1, 13)] + [(4, 120.0)]
    out = _unstale(_rows(rows), 8)
    # Day 4 is two-valued, so it restarts the run, and day 5 cannot equal a
    # two-valued predecessor and restarts it again: days 5..11 are runs 1..7,
    # day 12 is run 8 and drops. Both day-4 rows are kept.
    assert _kept_days(out) == list(range(1, 12))
    assert len(out[out["date"] == D0 + timedelta(days=3)]) == 2


def test_null_source_exempt():
    out = _unstale(_rows([(d, 5.0) for d in range(1, 31)], source=None), 8)
    assert len(out) == 30


def test_run_days_zero_disables():
    df = _rows([(d, 100.0) for d in range(1, 31)])
    out = _unstale(df, 0)
    assert len(out) == 30


def test_runs_are_per_item_and_source():
    a = _rows([(d, 100.0) for d in range(1, 11)], item="item-a")
    b = _rows([(d, 100.0) for d in range(5, 11)], item="item-b")
    c = _rows([(d, 100.0) for d in range(1, 11)], item="item-a", source="aggregator_buff163")
    out = _unstale(pd.concat([a, b, c], ignore_index=True), 8)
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


def _frozen_archive(archive):
    """youpin frozen from 2026-09-02 inside the live spread (so the 2-sigma
    mask cannot remove it; only the stale guard can); three live asks move."""
    archive.mkdir()
    rows = []
    for k in range(60):
        day = date(2026, 9, 1) + timedelta(days=k)
        rows.append(("ak", day, "aggregator_youpin", 53.0 if k else 49.0, 1))
        for j, src in enumerate(["aggregator_buff163", "aggregator_csfloat", "aggregator_skinport"]):
            rows.append(("ak", day, src, 50.0 + j + 0.1 * k, 1))
    pd.DataFrame(rows, columns=["item_slug", "day", "source", "mean_price", "volume"]).to_parquet(
        archive / "prices-2026.parquet"
    )


def test_load_voted_prices_window_edge_matches_full_history(tmp_path, monkeypatch):
    from backtest.price_resolution import load_voted_prices

    monkeypatch.delenv("STALE_RUN_DAYS", raising=False)
    archive = tmp_path / "archive"
    _frozen_archive(archive)
    edge = load_voted_prices(archive, ["ak"], date(2026, 10, 5), date(2026, 10, 20), max_span_days=0)
    full = load_voted_prices(archive, ["ak"], date(2026, 9, 1), date(2026, 10, 20), max_span_days=0)
    full = full[full["date"] >= date(2026, 10, 5)].reset_index(drop=True)
    pd.testing.assert_frame_equal(edge.reset_index(drop=True), full)
    # youpin is stale on every window date, so each price is the live median
    k = edge["date"].map(lambda x: (x - date(2026, 9, 1)).days)
    np.testing.assert_allclose(edge["price"].to_numpy(), (51.0 + 0.1 * k).to_numpy(), rtol=1e-12)
    assert edge["date"].min() == date(2026, 10, 5)


def test_stale_ballot_dropped_when_a_live_one_votes():
    frozen = _rows([(d, 100.0) for d in range(1, 11)])
    live = _rows([(d, 50.0 + d) for d in range(1, 11)], source="aggregator_buff163")
    out = drop_stale_ballots(pd.concat([frozen, live], ignore_index=True), run_days=8)
    assert _kept_days(out[out["source"] == "aggregator_youpin"]) == [1, 2, 3, 4, 5, 6, 7]
    assert len(out[out["source"] == "aggregator_buff163"]) == 10


def test_all_stale_group_drops_out():
    """An item-day priced only by dead feeds gets no price: a frozen quote is
    not a market price. Under the feed condition this is 0.48% of >=$1
    item-days (Oct-Dec 2026, 22 items, all youpin/sync); the first, per-item
    rule would have made it 5.9%, which is why it once kept voting."""
    a = _rows([(d, 100.0) for d in range(1, 11)])
    b = _rows([(d, 30.0) for d in range(1, 11)], source="aggregator_sync")
    out = drop_stale_ballots(pd.concat([a, b], ignore_index=True), run_days=8)
    assert _kept_days(out) == [1, 2, 3, 4, 5, 6, 7]
    assert len(out) == 14


def test_gap_wider_than_seven_days_breaks_the_run():
    # days 1-3 then 12-19: the 9-day gap breaks the run, as in models/staleness.py
    days = [1, 2, 3, *list(range(12, 20))]
    out = _unstale(_rows([(d, 100.0) for d in days]), 8)
    assert _kept_days(out) == [1, 2, 3, *list(range(12, 19))]


def test_mask_is_positional_under_a_duplicate_index():
    df = pd.concat(
        [
            _rows([(d, 100.0) for d in range(1, 11)]),
            _rows([(d, 50.0 + d) for d in range(1, 11)], source="aggregator_buff163"),
        ]
    )
    assert df.index.duplicated().any()
    m = stale_ballot_mask(df, 8)
    assert int(m.sum()) == 3
    assert set(df.loc[m.to_numpy(), "source"]) == {"aggregator_youpin"}


def test_load_voted_prices_window_edge_with_gappy_frozen_feed(tmp_path, monkeypatch):
    """A frozen feed that quotes every 5 days: any window start must vote as a
    full-history read does (the run is bounded by the 7-day gap break, so the
    widening is exact)."""
    from backtest.price_resolution import load_voted_prices

    monkeypatch.delenv("STALE_RUN_DAYS", raising=False)
    archive = tmp_path / "archive"
    archive.mkdir()
    rows = []
    for k in range(120):
        day = date(2026, 7, 1) + timedelta(days=k)
        if k % 5 == 0:
            rows.append(("ak", day, "aggregator_youpin", 53.0, 1))
        for j, src in enumerate(["aggregator_buff163", "aggregator_csfloat", "aggregator_skinport"]):
            rows.append(("ak", day, src, 50.0 + j + 0.02 * k, 1))
    pd.DataFrame(rows, columns=["item_slug", "day", "source", "mean_price", "volume"]).to_parquet(
        archive / "prices-2026.parquet"
    )
    full = load_voted_prices(archive, ["ak"], date(2026, 7, 1), date(2026, 10, 28), max_span_days=0)
    for start in [date(2026, 8, 20), date(2026, 9, 3), date(2026, 9, 14)]:
        edge = load_voted_prices(archive, ["ak"], start, date(2026, 10, 28), max_span_days=0)
        want = full[full["date"] >= start].reset_index(drop=True)
        pd.testing.assert_frame_equal(edge.reset_index(drop=True), want)


def _feed(n_days, flat_items, moving_items, source="aggregator_csfloat"):
    """One feed quoting some items flat and some moving every day."""
    rows = []
    for d in range(1, n_days + 1):
        day = D0 + timedelta(days=d - 1)
        for it in flat_items:
            rows.append((it, day, 0.03, 1.0, source))
        for k, it in enumerate(moving_items):
            rows.append((it, day, 10.0 + k + 0.01 * d, 1.0, source))
    return pd.DataFrame(rows, columns=["item_id", "date", "price", "volume", "source"])


def test_flat_item_on_a_live_feed_is_not_stale():
    """A $0.03 sticker sits at $0.03 for weeks; its feed still moves on other
    items, so the quote is honest, not frozen."""
    df = _feed(20, ["sticker"], ["m1", "m2"])
    assert not stale_ballot_mask(df, 8).any()


def test_feed_unchanged_on_every_item_is_stale():
    df = _feed(20, ["sticker", "s2", "s3"], [])
    out = _unstale(df[df["item_id"] == "sticker"], 8)
    assert _kept_days(out) == [1, 2, 3, 4, 5, 6, 7]
    assert stale_ballot_mask(df, 8).sum() == 3 * 13


def test_lone_live_outlier_does_not_take_over_a_flat_cheap_item():
    """Five venues quote $0.03 flat; one lists at ~$4.77 and wiggles. The vote
    stays at the cheap consensus (the 2026-11 Grim / malbsMd stickers)."""
    parts = [
        _feed(20, ["sticker"], ["m1", "m2"], source=s)
        for s in ("aggregator_buff163", "aggregator_csfloat", "aggregator_csmoney", "aggregator_csgotrader")
    ]
    out = []
    for d in range(1, 21):
        out.append(("sticker", D0 + timedelta(days=d - 1), 4.77 - 0.01 * (d % 2), 1.0, "aggregator_skinport"))
    parts.append(pd.DataFrame(out, columns=["item_id", "date", "price", "volume", "source"]))
    df = pd.concat(parts, ignore_index=True)
    voted = ItemForecaster._apply_multi_source_voting(df)
    s = voted[voted["item_id"] == "sticker"]["price"]
    assert (s < 0.1).all()
