"""Served-coverage context for forecast rows: how often the stated 80% range has actually held.

Read-only disclosure. Nothing here touches bands, centres, conformal factors or training, and the
predict path never reads the columns this produces. Constants are fixed by
docs/specs/2026-12-20-served-coverage-honesty-design.md and are not tuned.
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass
from datetime import date

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)

TIER_EDGES = (1.0, 5.0, 20.0, 100.0)
COVERAGE_WINDOW_DATES = 14
COVERAGE_MIN_DATES = 7
COVERAGE_MIN_ROWS = 200
VOL_BASE_DATES = 56
VOL_FLAG_RATIO = 1.5

OUTCOME_COLUMNS = ["forecast_date", "target_date", "horizon_days", "current_price", "actual_price", "in_interval"]


def tier_of(price: float | None) -> str | None:
    """T1 [1,5), T2 [5,20), T3 [20,100), T4 [100,inf); None under $1 or when unknown."""
    if price is None or not isinstance(price, int | float | np.number) or math.isnan(price) or price < TIER_EDGES[0]:
        return None
    n = sum(price >= e for e in TIER_EDGES)
    return f"T{n}"


@dataclass(frozen=True)
class Context:
    tier: str
    measured_coverage_14d: float | None
    coverage_n: int | None
    vol_ratio: float | None
    vol_flag: bool | None


def compute_context(outcomes: pd.DataFrame, forecast_date: date, horizon: int, tier: str) -> Context:
    """Context for one (horizon, tier) as of `forecast_date`. Only outcomes with target_date < forecast_date."""
    empty = Context(tier, None, None, None, None)
    if outcomes is None or outcomes.empty:
        return empty
    o = outcomes[outcomes["horizon_days"] == horizon]
    o = o[(o["target_date"] < pd.Timestamp(forecast_date)) & o["in_interval"].notna()]
    o = o[(o["current_price"] > 0) & (o["actual_price"] > 0)]
    if o.empty:
        return empty
    o = o[o["current_price"].map(tier_of) == tier]
    if o.empty:
        return empty
    dates = sorted(o["forecast_date"].unique())
    recent = dates[-COVERAGE_WINDOW_DATES:]
    rec = o[o["forecast_date"].isin(recent)]

    cov = n = None
    if len(recent) >= COVERAGE_MIN_DATES and len(rec) >= COVERAGE_MIN_ROWS:
        cov = float(rec["in_interval"].astype(float).mean() * 100.0)
        n = int(len(rec))

    ratio = flag = None
    base_dates = dates[-(COVERAGE_WINDOW_DATES + VOL_BASE_DATES) : -COVERAGE_WINDOW_DATES]
    if len(recent) == COVERAGE_WINDOW_DATES and len(base_dates) >= COVERAGE_MIN_DATES:
        mv = (np.log(o["actual_price"] / o["current_price"])).abs()
        cur = float(mv[o["forecast_date"].isin(recent)].median())
        base = float(mv[o["forecast_date"].isin(base_dates)].median())
        if base > 0 and not math.isnan(cur):
            ratio = cur / base
            flag = bool(ratio >= VOL_FLAG_RATIO)
    return Context(tier, cov, n, ratio, flag)
