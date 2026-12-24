#!/usr/bin/env python3
"""Rate every served item against the market for the next 7 days, and log it before the outcome exists.

A rating is a rank within the day, not a price call: "strong" means expected to beat the median item,
and a strong item can still fall. Rules: `docs/research/2026-12-23-skin-ratings-preregistration.md`.
The log is private and nothing serves it. It never touches the forecasts or their ranges.

The label starts a day late (day d+1 to d+8): a buyer acts on a rating after it is published, and part
of the same-day move is venue noise nobody can trade.

First write wins. A stored day is never rewritten and an old day is never filled in, so every row
predates its outcome.

    venv/bin/python scripts/item_ratings.py --archive-dir ../archive/price-archive
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent.parent))

from db import ops_store
from db.archive import prices_relation

# The feature builder of the learned-band read: point-in-time and frozen, which is what this needs too.
from scripts.learned_band_h3_read import BID, LIVE, MIN_LIVE, build

logger = logging.getLogger("item_ratings")

VERSION = "ratings-v1"
H = 7
ENTRY_LAG = 1
PANEL_START = pd.Timestamp("2026-08-13")
QUOTES_START = pd.Timestamp("2026-07-09")
LABEL_CLIP = 0.7
MIN_TRAIN_DATES, MIN_RATED = 30, 300
MAX_AGE_DAYS = 1
# Lower edge of each label's within-day rank, strongest first.
LABELS = (("strong", 0.9), ("above", 0.7), ("average", 0.3), ("below", 0.1), ("weak", 0.0))
N_TREES = 250
LGB_PARAMS = dict(
    objective="regression_l1",
    learning_rate=0.03,
    num_leaves=15,
    min_child_samples=300,
    feature_fraction=0.5,
    bagging_fraction=0.7,
    bagging_freq=1,
    lambda_l2=10,
    num_threads=4,
    deterministic=True,
    force_row_wise=True,
    seed=0,
    verbose=-1,
)
COLUMNS = [
    "forecast_date", "item_slug", "horizon_days", "score", "rank_pct", "rating", "current_price",
    "base_served_centre", "base_gap", "base_reversal", "train_rows", "train_last_date", "version", "created_at",
]  # fmt: skip


def _days(n: int) -> pd.Timedelta:
    return pd.Timedelta(int(n), "D")


class NotRated(RuntimeError):
    """The inputs cannot support an honest rating for the day."""


# --- data --------------------------------------------------------------------------------------


def load(archive_dir: Path, until: pd.Timestamp | None = None) -> dict[str, pd.DataFrame]:
    """served, quotes, supply and sales up to and including *until* (default: the newest forecast date)."""
    read = ops_store.reader(("item_forecasts",), root=Path(archive_dir) / "ops")
    rows = read(
        "SELECT item_slug, forecast_date AS d, current_price AS base, price_mid AS mid, price_low AS lo, "
        f"price_high AS hi FROM item_forecasts WHERE horizon_days = {H} AND current_price >= 1 AND price_mid > 0 "
        f"AND item_slug IS NOT NULL AND forecast_date >= DATE '{PANEL_START.date()}'"
    )
    served = pd.DataFrame(rows, columns=["item_slug", "d", "base", "mid", "lo", "hi"])
    con = duckdb.connect()
    con.register("slugs", served[["item_slug"]].drop_duplicates())
    names = ", ".join(f"'aggregator_{s}'" for s in (*LIVE, BID))
    rel = prices_relation(con, archive_dir, ["item_slug", "day", "source", "mean_price"], f"source IN ({names})")
    quotes = con.sql(
        "SELECT item_slug, day AS d, replace(source, 'aggregator_', '') AS s, median(mean_price) AS p FROM "
        f"{rel} JOIN slugs USING (item_slug) WHERE mean_price > 0 AND day >= DATE '{QUOTES_START.date()}' GROUP BY 1, 2, 3"
    ).df()

    def monthly(kind: str) -> str:
        return f"read_parquet('{Path(archive_dir) / f'{kind}-20[0-9][0-9]-[0-9][0-9].parquet'}', union_by_name = true)"

    supply = con.sql(
        "SELECT item_slug, snapshot_day AS d, source AS s, min_ask, p25_ask, median_ask, listing_count AS n, "
        f"depth_5pct AS d5, age_median_days AS age, inflow_24h AS inflow FROM {monthly('supply')} JOIN slugs USING (item_slug)"
    ).df()
    sales = con.sql(
        "SELECT item_slug, day AS d, sales_24h, sales_7d, sales_30d, sales_90d, median_30d "
        f"FROM {monthly('volume')} JOIN slugs USING (item_slug)"
    ).df()
    data = {"served": served, "quotes": quotes, "supply": supply, "sales": sales}
    for f in data.values():
        f["d"] = pd.to_datetime(f["d"]).astype("datetime64[ns]")
    return cut(data, served["d"].max() if until is None else until)


def cut(data: dict[str, pd.DataFrame], until: pd.Timestamp) -> dict[str, pd.DataFrame]:
    return {k: f[f["d"] <= until].reset_index(drop=True) for k, f in data.items()}


def live_price(quotes: pd.DataFrame) -> pd.DataFrame:
    """day x item: log median of the live venues, NaN under MIN_LIVE of them."""
    q = quotes[quotes["s"].isin(LIVE)]
    g = q.groupby(["d", "item_slug"])["p"]
    med = np.log(g.median()[g.size() >= MIN_LIVE]).unstack()
    return med.reindex(pd.date_range(q["d"].min(), q["d"].max(), freq="D"))


def late_move(live: pd.DataFrame, rows: pd.DataFrame) -> np.ndarray:
    """Log move from d+ENTRY_LAG to d+ENTRY_LAG+H for each (d, item_slug) of *rows*."""
    move = live.shift(-(ENTRY_LAG + H)) - live.shift(-ENTRY_LAG)  # the index has every day
    i, j = move.index.get_indexer(rows["d"]), move.columns.get_indexer(rows["item_slug"])
    return np.where((i >= 0) & (j >= 0), move.to_numpy()[i, j], np.nan)


def panel(data: dict[str, pd.DataFrame]) -> tuple[pd.DataFrame, list[str]]:
    """Feature rows for every served (item, day), with the late move relative to that day's median item."""
    served = data["served"].assign(act=lambda f: f["base"])  # `build` wants an outcome; its labels are dropped
    x, features = build(served, data["quotes"], data["supply"], data["sales"])
    x = x.drop(columns=["y", "y_live", "act"])
    move = pd.Series(late_move(live_price(data["quotes"]), x), index=x.index)
    x["label"] = (move - move.groupby(x["d"]).transform("median")).clip(-LABEL_CLIP, LABEL_CLIP)
    return x, features


# --- rating ------------------------------------------------------------------------------------


def label_of(rank_pct: float) -> str:
    return next(name for name, edge in LABELS if rank_pct > edge or edge == 0.0)


def rate(x: pd.DataFrame, features: list[str], asof: pd.Timestamp) -> pd.DataFrame:
    """Ratings for *asof* from a fit on moves that had finished by then. Items without a live price are left out."""
    import lightgbm as lgb

    train = x[(x["d"] + _days(ENTRY_LAG + H) <= asof) & x["label"].notna()]
    today = x[(x["d"] == asof) & x["wedge"].notna()]
    if train["d"].nunique() < MIN_TRAIN_DATES:
        raise NotRated(f"{train['d'].nunique()} training dates, need {MIN_TRAIN_DATES}")
    if len(today) < MIN_RATED:
        raise NotRated(f"{len(today)} items have a live price on {asof.date()}, need {MIN_RATED}")
    model = lgb.train(LGB_PARAMS, lgb.Dataset(train[features], train["label"]), N_TREES)
    score = pd.Series(model.predict(today[features]), index=today.index)
    pct = score.rank(pct=True, method="first")
    return pd.DataFrame(
        {
            "forecast_date": asof,
            "item_slug": today["item_slug"],
            "horizon_days": H,
            "score": score,
            "rank_pct": pct,
            "rating": pct.map(label_of),
            "current_price": today["base"],
            # Rivals the read ranks on, frozen with the rating.
            "base_served_centre": np.log(today["mid"] / today["base"]),
            "base_gap": today["gap"],
            "base_reversal": -today["ret7"],
            "train_rows": len(train),
            "train_last_date": train["d"].max(),
        }
    ).reset_index(drop=True)


# --- log ---------------------------------------------------------------------------------------


def log_path(archive_dir: Path, day: pd.Timestamp) -> Path:
    return Path(archive_dir) / "ops" / "item_ratings" / f"{day:%Y-%m}.parquet"


def read_log(archive_dir: Path) -> pd.DataFrame:
    files = sorted((Path(archive_dir) / "ops" / "item_ratings").glob("????-??.parquet"))
    return pd.concat([pd.read_parquet(f) for f in files], ignore_index=True) if files else pd.DataFrame(columns=COLUMNS)


def append(archive_dir: Path, ratings: pd.DataFrame, now: datetime) -> int:
    """Add one day to its month. A day already stored is left alone and returns 0."""
    day = pd.Timestamp(ratings["forecast_date"].iloc[0])
    path = log_path(archive_dir, day)
    old = pd.read_parquet(path) if path.exists() else None
    if old is not None and (pd.to_datetime(old["forecast_date"]) == day).any():
        return 0
    new = ratings.assign(version=VERSION, created_at=pd.Timestamp(now).tz_localize(None))[COLUMNS]
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    (new if old is None else pd.concat([old, new], ignore_index=True)).to_parquet(tmp, index=False)
    os.replace(tmp, path)
    return len(new)


def run(archive_dir: Path, now: datetime | None = None) -> tuple[pd.Timestamp, int]:
    """Rate and store the newest forecast date; (day, rows written)."""
    now = now or datetime.now(UTC)
    data = load(archive_dir)
    asof = data["served"]["d"].max()
    age = (pd.Timestamp(now.date()) - asof).days
    if not 0 <= age <= MAX_AGE_DAYS:
        raise NotRated(
            f"newest forecast date {asof.date()} is {age} days from {now.date()}; old days are never filled in"
        )
    for name in ("quotes", "supply"):
        if data[name]["d"].max() != asof:
            raise NotRated(f"{name} stop at {data[name]['d'].max().date()}, not {asof.date()}")
    x, features = panel(data)
    return asof, append(archive_dir, rate(x, features, asof), now)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--archive-dir", type=Path, default=Path(__file__).parent.parent.parent / "price-archive")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    try:
        day, n = run(args.archive_dir)
    except NotRated as e:
        logger.error(f"no ratings logged: {e}")
        return 1
    logger.info(f"{day.date()}: {n} ratings logged" if n else f"{day.date()}: already logged, left as is")
    return 0


if __name__ == "__main__":
    sys.exit(main())
