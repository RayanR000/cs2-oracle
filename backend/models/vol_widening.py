"""Market-wide volatility widening of the served band (serving layer; off unless the flag is set).

The signal and constants are the ones frozen in docs/research/2026-12-17-market-vol-widening-preregistration.md
(`scripts/vol_widening_read.compute_rel`; a test asserts the two agree). The multiplier is
`clip(rel_t, 1.0, 1.6)`: widen-only, never narrower than the band without it.

It enters through the same per-row multiplier as the tier factor, so it is recorded in
`item_forecasts.band_multiplier` and divided back out by the feedback refit
(`served_recalibration`), which keeps scoring the base band. Any failure returns 1.0 (no widening).
"""

from __future__ import annotations

import logging
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)

ALPHA_FAST, ALPHA_SLOW = 0.06, 0.015
MIN_FAST, MIN_SLOW = 20, 40
BASELINE_DAYS, BASELINE_MIN = 60, 30
MIN_BASE_PRICE = 1.0
FILL_LIMIT_DAYS = 3
SCALE_FLOOR, SCALE_CAP = 1.0, 1.6
LOOKBACK_DAYS = 420  # EWMA warm-up (slow alpha 0.015) + the 60-day baseline


def compute_rel(prices: pd.DataFrame) -> pd.Series:
    """rel_t per day (index = day, columns = item). Causal: only data on or before each day."""
    px = prices.sort_index().asfreq("D").ffill(limit=FILL_LIMIT_DAYS)
    sq = np.log(px).diff() ** 2
    fast = np.sqrt(sq.ewm(alpha=ALPHA_FAST, min_periods=MIN_FAST, ignore_na=True).mean())
    slow = np.sqrt(sq.ewm(alpha=ALPHA_SLOW, min_periods=MIN_SLOW, ignore_na=True).mean())
    m = (fast / slow).where(px >= MIN_BASE_PRICE).median(axis=1)
    base = m.rolling(BASELINE_DAYS, min_periods=BASELINE_MIN).median().shift(1)
    return (m / base).rename("rel")


def scale_from_rel(rel: float | None) -> float:
    if rel is None or not np.isfinite(rel):
        return 1.0
    return float(np.clip(rel, SCALE_FLOOR, SCALE_CAP))


def load_recent_panel(as_of: date, archive_dir: Path | None = None) -> pd.DataFrame:
    """Daily median price per item over the lookback, up to and including *as_of* (universe-filtered)."""
    import duckdb
    from db.archive import prices_relation

    from models.item_parser import archive_universe_sql_filter

    start = as_of - timedelta(days=LOOKBACK_DAYS)
    con = duckdb.connect()
    rel = prices_relation(
        con,
        archive_dir,
        columns=["item_slug", "day", "source", "mean_price"],
        where=(
            f"mean_price > 0 AND source <> 'aggregator_sync' AND {archive_universe_sql_filter()} "
            f"AND day >= DATE '{start.isoformat()}' AND day <= DATE '{as_of.isoformat()}'"
        ),
    )
    df = con.sql(f"SELECT item_slug, day, median(mean_price) AS p FROM {rel} GROUP BY 1, 2").df()
    df["day"] = pd.to_datetime(df["day"])
    return df.pivot(index="day", columns="item_slug", values="p")


def served_scale(as_of: date, archive_dir: Path | None = None) -> float:
    """The widening multiplier for forecasts made on *as_of*; 1.0 on any failure or thin history."""
    try:
        rel = compute_rel(load_recent_panel(as_of, archive_dir))
        rel = rel[rel.index <= pd.Timestamp(as_of)].dropna()
        if rel.empty or rel.index[-1] < pd.Timestamp(as_of) - timedelta(days=FILL_LIMIT_DAYS):
            return 1.0
        return scale_from_rel(float(rel.iloc[-1]))
    except Exception as exc:  # serving must never fail on this layer
        logger.warning(f"vol widening unavailable, serving unwidened band: {exc}")
        return 1.0
