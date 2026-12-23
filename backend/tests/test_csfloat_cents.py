"""The csmarketapi CSFloat backfill is quoted in cents through 2025-09-08.

docs/changelog/2026-12-23-training-data-audit.md: 91x the backfill series before
2025-09-09, 0.97x from that day. prices_relation converts it on read, so every
reader (training, serving, outcomes, replays) sees dollars.
"""

import sys
from pathlib import Path

import duckdb
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

from db.archive import CSFLOAT_CENTS_LAST_DAY, CSFLOAT_CENTS_SOURCE, csfloat_cents_fix_enabled, prices_relation


def _archive(tmp_path: Path) -> Path:
    d = tmp_path / "price-archive"
    d.mkdir()
    pd.DataFrame(
        {
            "item_slug": ["a", "a", "a", "a", "b"],
            "day": pd.to_datetime(["2025-09-07", "2025-09-08", "2025-09-09", "2025-09-08", "2025-09-08"]),
            "source": [CSFLOAT_CENTS_SOURCE] * 3 + ["csmarketapi_marketcsgo", None],
            "mean_price": [12000.0, 11800.0, 121.0, 119.0, 118.0],
            "volume": [1, 2, 3, 4, 5],
        }
    ).to_parquet(d / "prices-2025.parquet")
    return d


def _read(d: Path, columns=("item_slug", "day", "source", "mean_price", "volume")) -> pd.DataFrame:
    con = duckdb.connect()
    rel = prices_relation(con, archive_dir=d, columns=list(columns))
    return con.execute(f"SELECT * FROM {rel} ORDER BY ALL").df()


def test_constants_match_the_audit():
    assert CSFLOAT_CENTS_SOURCE == "csmarketapi_csfloat"
    assert str(CSFLOAT_CENTS_LAST_DAY) == "2025-09-08"


def test_csfloat_through_last_day_is_divided_by_100(tmp_path, monkeypatch):
    monkeypatch.setenv("CSFLOAT_CENTS_FIX", "1")
    df = _read(_archive(tmp_path))
    cf = df[df.source == CSFLOAT_CENTS_SOURCE]
    cf = cf.set_index(cf.day.dt.strftime("%Y-%m-%d"))["mean_price"]
    assert cf["2025-09-07"] == pytest.approx(120.0)
    assert cf["2025-09-08"] == pytest.approx(118.0)
    assert cf["2025-09-09"] == pytest.approx(121.0)  # already dollars


def test_other_sources_and_null_source_untouched(tmp_path, monkeypatch):
    monkeypatch.setenv("CSFLOAT_CENTS_FIX", "1")
    df = _read(_archive(tmp_path))
    assert df[df.source == "csmarketapi_marketcsgo"].mean_price.tolist() == [119.0]
    assert df[df.source.isna()].mean_price.tolist() == [118.0]
    assert df.volume.sum() == 15


def test_flag_defaults_off(monkeypatch):
    monkeypatch.delenv("CSFLOAT_CENTS_FIX", raising=False)
    assert not csfloat_cents_fix_enabled()


def test_flag_zero_reads_raw(tmp_path, monkeypatch):
    monkeypatch.setenv("CSFLOAT_CENTS_FIX", "0")
    assert not csfloat_cents_fix_enabled()
    df = _read(_archive(tmp_path))
    assert sorted(df[df.source == CSFLOAT_CENTS_SOURCE].mean_price) == [121.0, 11800.0, 12000.0]


def test_fix_applies_when_source_and_day_not_requested(tmp_path, monkeypatch):
    monkeypatch.setenv("CSFLOAT_CENTS_FIX", "1")
    df = _read(_archive(tmp_path), columns=("item_slug", "mean_price"))
    assert df.mean_price.max() == pytest.approx(121.0)


def test_where_sees_converted_price(tmp_path, monkeypatch):
    monkeypatch.setenv("CSFLOAT_CENTS_FIX", "1")
    con = duckdb.connect()
    rel = prices_relation(con, archive_dir=_archive(tmp_path), columns=["mean_price"], where="mean_price > 1000")
    assert con.execute(f"SELECT count(*) FROM {rel}").fetchone()[0] == 0


def test_archive_without_source_column_reads(tmp_path, monkeypatch):
    monkeypatch.setenv("CSFLOAT_CENTS_FIX", "1")
    d = tmp_path / "legacy"
    d.mkdir()
    pd.DataFrame(
        {"item_slug": ["x"], "day": pd.to_datetime(["2024-01-01"]), "mean_price": [5.0], "volume": [1]}
    ).to_parquet(d / "prices-2024.parquet")
    assert _read(d).mean_price.tolist() == [5.0]


def test_voted_cache_key_carries_the_flag(monkeypatch):
    from models.forecaster import ItemForecaster

    fc = ItemForecaster(prune_failed_groups=False)
    monkeypatch.setattr(fc, "_archive_fingerprint", lambda: "fp")
    monkeypatch.setenv("CSFLOAT_CENTS_FIX", "1")
    on = fc._voted_cache_key(400, True, None, "train")
    monkeypatch.setenv("CSFLOAT_CENTS_FIX", "0")
    off = fc._voted_cache_key(400, True, None, "train")
    assert on != off
