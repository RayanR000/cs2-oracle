"""The served-coverage context columns reach item_forecasts, and a failure never costs the run."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

import pandas as pd
import pytest
from db import ops_partitions, ops_store
from forecast_context import CONTEXT_KEYS

from tests.test_forecast_exceed_p_persistence import _result

TODAY = date(2026, 12, 20)
FCAST = {"low": 9.0, "mid": 10.5, "high": 12.0, "direction": "up", "confidence": "low"}


def _synthetic_outcomes():
    recs = []
    for i in range(20):
        d = TODAY - timedelta(days=3 + i)
        for j in range(30):
            recs.append(
                dict(
                    forecast_date=pd.Timestamp(d),
                    target_date=pd.Timestamp(d) + pd.Timedelta(days=3),
                    horizon_days=7,
                    current_price=10.0,
                    actual_price=10.2,
                    in_interval=1 if j < 21 else 0,
                )
            )
    df = pd.DataFrame(recs)
    df["tier"] = "T2"
    return df


def _write(results, monkeypatch=None):
    from scripts.forecast_prices import _write_forecasts

    return _write_forecasts(results, "lgbm-v3", {"ak_1": 1}, TODAY, forecast_date_override=TODAY)


def _stored(table="item_forecasts"):
    return ops_store.reader((table,))("SELECT * FROM item_forecasts")


def test_write_forecasts_stores_context_columns(allow_closed_writes):
    with patch("forecast_context.load_outcomes", return_value=_synthetic_outcomes()):
        n = _write(_result(dict(FCAST)))
    assert n == 1
    (row,) = _stored()
    assert row.tier == "T2"
    assert row.coverage_n == 14 * 30
    assert row.measured_coverage_14d == pytest.approx(70.0, abs=2.0)


def test_annotation_failure_does_not_fail_run(allow_closed_writes):
    with patch("forecast_context.load_outcomes", side_effect=RuntimeError("boom")):
        n = _write(_result(dict(FCAST)))
    assert n == 1
    (row,) = _stored()
    assert row.tier is None and row.measured_coverage_14d is None and row.vol_flag is None


def test_unreadable_outcomes_store_leaves_nulls(allow_closed_writes):
    # temp OPS_DIR has no forecast_outcomes partitions -> real MissingTable path
    n = _write(_result(dict(FCAST)))
    assert n == 1
    (row,) = _stored()
    assert row.measured_coverage_14d is None


def test_old_partition_rows_read_back_null_for_new_columns(allow_closed_writes):
    with patch("forecast_context.load_outcomes", return_value=_synthetic_outcomes()):
        _write(_result(dict(FCAST)))
    path = ops_partitions.month_files("item_forecasts")[0]
    import duckdb

    con = duckdb.connect()
    drop = ", ".join(CONTEXT_KEYS)
    con.execute(f"COPY (SELECT * EXCLUDE ({drop}) FROM read_parquet('{path}')) TO '{path}.old' (FORMAT PARQUET)")
    Path(f"{path}.old").replace(path)
    (row,) = _stored()
    assert row.tier is None and row.coverage_n is None


def test_load_outcomes_sql_reads_real_partitions(allow_closed_writes):
    from forecast_context import load_outcomes

    frame = pd.DataFrame(
        {
            "id": [1, 2],
            "forecast_id": [11, 12],
            "item_id": [1, 1],
            "forecast_date": [date(2026, 12, 10), date(2026, 12, 11)],
            "horizon_days": [3, 3],
            "target_date": [pd.Timestamp("2026-12-13"), pd.Timestamp("2026-12-14")],
            "current_price": [10.0, 0.5],
            "actual_price": [10.5, 0.6],
            "in_interval": [1, 1],
        }
    )
    ops_partitions.upsert("forecast_outcomes", frame)
    df = load_outcomes()
    assert len(df) == 1  # the sub-$1 row is excluded
    assert list(df["tier"]) == ["T2"]


def test_predict_path_does_not_read_context_columns():
    src = (Path(__file__).resolve().parents[1] / "models" / "forecaster.py").read_text()
    for name in ("measured_coverage_14d", "coverage_n", "vol_ratio", "vol_flag"):
        assert name not in src


def test_mirror_accepts_null_day_then_populated_day(allow_closed_writes):
    """An all-NULL context day must not fix the single-file mirror's column types for the next day."""
    from db import parquet

    with patch("forecast_context.load_outcomes", side_effect=RuntimeError("boom")):
        _write(_result(dict(FCAST)))
    nxt = _result(dict(FCAST))
    nxt["anchor_date"] = date(2026, 12, 21)
    from scripts.forecast_prices import _write_forecasts

    with patch("forecast_context.load_outcomes", return_value=_synthetic_outcomes()):
        _write_forecasts(nxt, "lgbm-v3", {"ak_1": 1}, date(2026, 12, 21), forecast_date_override=date(2026, 12, 21))
    df = parquet.read_table("item_forecasts")
    assert len(df) == 2
    assert df["coverage_n"].notna().sum() == 1


def test_failed_load_on_redispatch_keeps_earlier_context(allow_closed_writes):
    """A same-day redispatch whose outcome load fails must not blank context the first run wrote."""
    with patch("forecast_context.load_outcomes", return_value=_synthetic_outcomes()):
        _write(_result(dict(FCAST)))
    (first,) = _stored()
    assert first.coverage_n == 14 * 30
    with patch("forecast_context.load_outcomes", return_value=None):
        _write(_result(dict(FCAST)))
    (again,) = _stored()
    assert again.coverage_n == first.coverage_n
    assert again.measured_coverage_14d == first.measured_coverage_14d
    assert again.tier == "T2"
