"""Tests for the Steam sell-listing snapshot collector (TastyRock prices endpoint).

The parser is pure, so the schema contract is tested offline. The theme is the one every collector in
this repo has to honour: a schema change or a frozen feed must *fail the run*, never drain or
mislabel the archive quietly behind a green badge.
"""

from __future__ import annotations

import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pandas as pd
import pytest

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from collectors.steam_listings import (  # noqa: E402
    COLUMNS,
    SteamListingsError,
    collect,
    listings_parquet_path,
    parse_prices,
    write_rows,
)

DAY = date(2026, 12, 11)
AT = datetime(2026, 12, 11, 23, 30, tzinfo=UTC)
FRESH = int((AT - timedelta(hours=3)).timestamp())


def _entry(name, cents=759, volume=40, updated=FRESH):
    return {"market_hash_name": name, "price_cents": cents, "volume": volume, "updated_at": updated}


def _payload(*entries):
    return {"notice": "x", "appid": 730, "currency": "USD", "count": len(entries), "items": list(entries)}


class TestParsing:
    def test_one_row_per_item_with_the_expected_schema(self):
        rows = parse_prices(_payload(_entry("AK-47 | Redline (Field-Tested)"), _entry("AWP | Asiimov (FT)")), DAY, AT)
        assert list(rows.columns) == COLUMNS and len(rows) == 2
        assert rows["source"].unique().tolist() == ["tastyrock_steam"]
        assert rows["day"].unique().tolist() == [DAY]

    def test_price_is_dollars_and_listings_are_a_nullable_integer(self):
        row = parse_prices(_payload(_entry("X", cents=1234, volume=7)), DAY, AT).iloc[0]
        assert row["steam_lowest_ask"] == pytest.approx(12.34)
        assert row["steam_listings"] == 7
        assert str(parse_prices(_payload(_entry("X")), DAY, AT)["steam_listings"].dtype) == "Int64"

    def test_zero_listings_is_a_real_zero_and_a_missing_price_is_null(self):
        e = _entry("X", volume=0)
        del e["price_cents"]
        row = parse_prices(_payload(e), DAY, AT).iloc[0]
        assert row["steam_listings"] == 0 and pd.isna(row["steam_lowest_ask"])

    def test_entries_without_a_name_or_a_valid_volume_are_skipped(self):
        good = [_entry(f"Keep{k}") for k in range(5)]
        rows = parse_prices(_payload(*good, {"price_cents": 5, "volume": 1}, _entry("Bad", volume=-3), "junk"), DAY, AT)
        assert rows["item_slug"].tolist() == [f"Keep{k}" for k in range(5)]

    def test_a_list_payload_is_a_schema_change(self):
        with pytest.raises(SteamListingsError, match="shape changed"):
            parse_prices([_entry("X")], DAY, AT)

    def test_a_missing_items_key_is_a_schema_change(self):
        with pytest.raises(SteamListingsError, match="shape changed"):
            parse_prices({"data": []}, DAY, AT)

    def test_a_renamed_volume_key_fails_instead_of_returning_nothing(self):
        renamed = [
            {"market_hash_name": f"i{k}", "price_cents": 5, "listings": 3, "updated_at": FRESH} for k in range(10)
        ]
        with pytest.raises(SteamListingsError, match="parsed 0 rows"):
            parse_prices(_payload(*renamed), DAY, AT)

    def test_a_mostly_unparseable_payload_is_refused(self):
        good = [_entry(f"ok{k}") for k in range(2)]
        bad = [{"market_hash_name": f"b{k}"} for k in range(8)]
        with pytest.raises(SteamListingsError, match="schema change"):
            parse_prices(_payload(*good, *bad), DAY, AT)

    def test_a_frozen_feed_is_refused_not_labelled_as_today(self):
        stale = int((AT - timedelta(days=5)).timestamp())
        with pytest.raises(SteamListingsError, match="frozen"):
            parse_prices(_payload(_entry("X", updated=stale)), DAY, AT)

    def test_one_stale_item_among_fresh_ones_is_fine(self):
        stale = int((AT - timedelta(days=30)).timestamp())
        rows = parse_prices(_payload(_entry("Fresh"), _entry("Old", updated=stale)), DAY, AT)
        assert len(rows) == 2


class TestWriting:
    def test_writes_the_monthly_partition(self, tmp_path):
        rows = parse_prices(_payload(_entry("A"), _entry("B")), DAY, AT)
        assert write_rows(rows, tmp_path, DAY) == 2
        assert listings_parquet_path(tmp_path, DAY).name == "steam-listings-2026-12.parquet"
        assert len(pd.read_parquet(listings_parquet_path(tmp_path, DAY))) == 2

    def test_rerunning_a_day_replaces_that_days_rows(self, tmp_path):
        write_rows(parse_prices(_payload(_entry("A", volume=1)), DAY, AT), tmp_path, DAY)
        write_rows(parse_prices(_payload(_entry("A", volume=9)), DAY, AT), tmp_path, DAY)
        out = pd.read_parquet(listings_parquet_path(tmp_path, DAY))
        assert len(out) == 1 and out.iloc[0]["steam_listings"] == 9

    def test_a_new_day_appends_and_an_empty_frame_writes_nothing(self, tmp_path):
        write_rows(parse_prices(_payload(_entry("A")), DAY, AT), tmp_path, DAY)
        nxt = date(2026, 12, 12)
        write_rows(parse_prices(_payload(_entry("A")), nxt, AT), tmp_path, nxt)
        assert len(pd.read_parquet(listings_parquet_path(tmp_path, DAY))) == 2
        assert write_rows(pd.DataFrame(columns=COLUMNS), tmp_path, DAY) == 0


class _Resp:
    def __init__(self, status=200, payload=None, bad_json=False):
        self.status_code, self._payload, self._bad = status, payload, bad_json
        self.content = b"x" * 10

    def json(self):
        if self._bad:
            raise ValueError("not json")
        return self._payload


class _Session:
    def __init__(self, resp):
        self.resp = resp
        self.calls = []

    def get(self, url, **kw):
        self.calls.append((url, kw))
        return self.resp


class TestCollect:
    @pytest.fixture(autouse=True)
    def _clock(self, monkeypatch):
        """collect() stamps datetime.now(UTC); the fixture feed is dated near AT, so pin the clock
        or the frozen-feed guard (MAX_FEED_AGE) trips as the fixture ages."""
        import collectors.steam_listings as sl

        class _Pinned(datetime):
            @classmethod
            def now(cls, tz=None):
                return AT

        monkeypatch.setattr(sl, "datetime", _Pinned)

    def test_summary_carries_the_row_count_the_zero_row_guard_reads(self, tmp_path):
        sess = _Session(_Resp(payload=_payload(_entry("A"), _entry("B", volume=0))))
        out = collect(tmp_path, DAY, session=sess)
        assert out["steam_listing_rows"] == 2 and out["items_with_listings"] == 1 and out["status"] == "success"
        assert len(sess.calls) == 1 and "tastyrock.com/api/public/prices/730" in sess.calls[0][0]

    def test_dry_run_fetches_but_writes_nothing(self, tmp_path):
        out = collect(tmp_path, DAY, dry_run=True, session=_Session(_Resp(payload=_payload(_entry("A")))))
        assert out["steam_listing_rows"] == 0 and not list(tmp_path.iterdir())

    @pytest.mark.parametrize("resp", [_Resp(status=503), _Resp(status=404), _Resp(bad_json=True)])
    def test_http_errors_and_non_json_fail_the_run(self, tmp_path, resp):
        with pytest.raises(SteamListingsError):
            collect(tmp_path, DAY, session=_Session(resp))
        assert not list(tmp_path.iterdir())
