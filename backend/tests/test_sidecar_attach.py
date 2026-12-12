# backend/tests/test_sidecar_attach.py
import sys
from datetime import date
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).parent.parent))
from models.forecaster import ItemForecaster


def _daily():
    return pd.DataFrame(
        {
            "item_id": ["AK | X", "AK | X"],
            "date": [date(2026, 5, 1), date(2026, 5, 2)],
            "price": [10.0, 11.0],
            "volume": [0, 0],  # archive volume is dead
        }
    )


def test_volume_overwritten_from_sidecar(tmp_path, monkeypatch):
    vp = pd.DataFrame(
        {"item_id": ["AK | X"], "date": [date(2026, 5, 1)], "steam_volume": [55], "steam_sale_median": [10.0]}
    )
    vp.to_parquet(tmp_path / "volume-panel.parquet", index=False)
    f = ItemForecaster.__new__(ItemForecaster)
    f.archive_dir = tmp_path
    out = f._attach_sidecars(_daily())
    assert out.loc[out["date"] == date(2026, 5, 1), "volume"].iloc[0] == 55
    assert out.loc[out["date"] == date(2026, 5, 2), "volume"].iloc[0] == 0  # unmatched keeps 0


def test_missing_sidecar_is_noop(tmp_path):
    f = ItemForecaster.__new__(ItemForecaster)
    f.archive_dir = tmp_path  # empty dir
    out = f._attach_sidecars(_daily())
    assert list(out.columns) == ["item_id", "date", "price", "volume"]


def test_raw_sidecar_columns_excluded_from_feature_cols():
    """Raw sidecar literals must never be selectable, even with an empty shelf.

    Belt-and-braces: today they're kept out only because _feature_group() maps
    them to "other", which the default allowlist drops. An A/B can
    widen the allowlist to admit "other", which would then admit these RAW
    columns too -- and buff_listing_count has no gating flag at all, so it
    would leak training-only availability into the model. Exclusion must be
    structural (named in _select_feature_cols), not incidental to the shelf.
    """
    df = pd.DataFrame(
        {
            "item_id": ["AK | X"],
            "date": [date(2026, 5, 1)],
            "price": [10.0],
            "volume": [55.0],
            "buff_listing_count": [40.0],
            "steam_sale_median": [9.9],
        }
    )
    selected = ItemForecaster._select_feature_cols(df, horizons=[3, 7, 14, 30], shelved=set())
    for raw_col in ("buff_listing_count", "steam_sale_median"):
        assert raw_col not in selected
    # "volume" itself was already excluded pre-existing (raw literal, like
    # "price") -- this change did not touch that. Confirm price/volume
    # exclusion is unaffected by the new additions, not accidentally widened.
    assert "price" not in selected
    assert "volume" not in selected


def test_merge_normalizes_sidecar_date_dtype(tmp_path):
    """A Timestamp-typed sidecar date must still join onto daily's python date.

    _attach_sidecars normalizes the sidecar's date column before merging, so a
    dtype drift between a sidecar writer and `daily` can't silently zero out
    coverage via an all-NaN merge.
    """
    vp = pd.DataFrame(
        {
            "item_id": ["AK | X"],
            "date": pd.to_datetime([pd.Timestamp(2026, 5, 1)]),
            "steam_volume": [55],
            "steam_sale_median": [10.0],
        }
    )
    vp.to_parquet(tmp_path / "volume-panel.parquet", index=False)
    f = ItemForecaster.__new__(ItemForecaster)
    f.archive_dir = tmp_path
    out = f._attach_sidecars(_daily())
    assert out.loc[out["date"] == date(2026, 5, 1), "volume"].iloc[0] == 55


def test_supply_history_not_read_when_flag_off(tmp_path, monkeypatch):
    """supply-history feeds only SUPPLY_CHURN_FEATURES: off, the file is not
    read and the frame keeps its rows; on, the column joins."""
    pd.DataFrame({"item_id": ["AK | X"], "date": [date(2026, 5, 1)], "buff_listing_count": [1.0]}).to_parquet(
        tmp_path / "supply-history.parquet", index=False
    )
    f = ItemForecaster.__new__(ItemForecaster)
    f.archive_dir = tmp_path
    monkeypatch.delenv("SUPPLY_CHURN_FEATURES", raising=False)
    out = f._attach_sidecars(_daily(), include_volume_panel=False)
    assert list(out.columns) == ["item_id", "date", "price", "volume"]
    assert len(out) == 2
    monkeypatch.setenv("SUPPLY_CHURN_FEATURES", "1")
    assert "buff_listing_count" in f._attach_sidecars(_daily(), include_volume_panel=False).columns
