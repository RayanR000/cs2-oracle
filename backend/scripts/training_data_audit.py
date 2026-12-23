"""Training-data audit: flip-flop prices in the training frame. Read-only.

Plan (frozen before this ran): docs/plans/2026-12-23-training-data-audit.md.

    venv/bin/python scripts/training_data_audit.py --archive-dir <price-archive> --out <json>
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

HORIZONS = (3, 7, 14, 30)
MAX_GAP_DAYS = 3
REVERT_WINDOW = 3
LOOKBACK_DAYS = 60
THRESHOLDS = {"2x": math.log(2), "3x": math.log(3), "log5": 5.0}
PRIMARY = "2x"


def training_frame(archive_dir: Path) -> pd.DataFrame:
    """The frame train() builds before feature engineering (subsample aside)."""
    from models.forecaster import ItemForecaster

    fc = ItemForecaster(prune_failed_groups=False)
    fc.archive_dir = archive_dir
    df = fc.fetch_price_history(days_back=1460, backfilled_only=True, universe="train")
    df = fc._filter_dead_items(df)
    df = fc._filter_by_median_price(df, 1.0)
    corrupt = fc._flag_corrupt_items(df)
    df = df[~df["item_id"].isin(corrupt)].copy()
    df["date"] = pd.to_datetime(df["date"]).dt.normalize()
    return df[["item_id", "date", "price"]].sort_values(["item_id", "date"]).reset_index(drop=True)


def flag_flips(df: pd.DataFrame, threshold: float) -> pd.Series:
    """Boolean per row: a >= threshold log step from the previous priced day (gap <= 3d)
    that comes back at least half the move within the next 3 priced days."""
    g = df.groupby("item_id", sort=False)
    lp = np.log(df["price"].where(df["price"] > 0))
    prev_lp = g["price"].shift(1).pipe(lambda s: np.log(s.where(s > 0)))
    gap = (df["date"] - g["date"].shift(1)).dt.days
    r = lp - prev_lp
    step = (r.abs() >= threshold) & (gap <= MAX_GAP_DAYS)
    reverted = pd.Series(False, index=df.index)
    lp_by_item = lp.groupby(df["item_id"], sort=False)
    for k in range(1, REVERT_WINDOW + 1):
        fwd = lp_by_item.shift(-k)
        reverted |= (fwd - prev_lp).abs() <= r.abs() / 2
    return step & reverted


def contamination(df: pd.DataFrame, flip: pd.Series) -> dict:
    """Share of item-dates whose target window (t, t+h] (or t itself) holds a flip day,
    and whose 60-day lookback [t-60, t] does. Calendar days, per item."""
    out = {}
    d = df[["item_id", "date"]].copy()
    d["flip"] = flip.to_numpy()
    flip_dates = d[d.flip].groupby("item_id")["date"].apply(lambda s: s.to_numpy(dtype="datetime64[D]"))
    n = len(d)
    hit_target = {h: np.zeros(n, dtype=bool) for h in HORIZONS}
    hit_feat = np.zeros(n, dtype=bool)
    idx_by_item = d.groupby("item_id", sort=False).indices
    dates = d["date"].to_numpy(dtype="datetime64[D]")
    for item, fd in flip_dates.items():
        ix = idx_by_item[item]
        t = dates[ix]
        fd = np.sort(fd)
        lo = np.searchsorted(fd, t, side="left")  # first flip >= t
        for h in HORIZONS:
            hi = np.searchsorted(fd, t + np.timedelta64(h, "D"), side="right")
            hit_target[h][ix] = hi > lo
        lo_f = np.searchsorted(fd, t - np.timedelta64(LOOKBACK_DAYS, "D"), side="left")
        hi_f = np.searchsorted(fd, t, side="right")
        hit_feat[ix] = hi_f > lo_f
    for h in HORIZONS:
        # Only rows that can have a target at h are training rows for h.
        last = d.groupby("item_id")["date"].transform("max").to_numpy(dtype="datetime64[D]")
        eligible = dates + np.timedelta64(h, "D") <= last
        out[f"target_h{h}"] = float(hit_target[h][eligible].mean())
        out[f"n_rows_h{h}"] = int(eligible.sum())
    out["features_60d"] = float(hit_feat.mean())
    return out


def served_effect(archive_dir: Path, flip_items: set) -> list[dict]:
    from db import ops_store
    from forecast_context import tier_of

    con = ops_store.connect(root=archive_dir / "ops", tables=["forecast_outcomes"])
    o = con.execute(
        """SELECT item_slug, horizon_days, base_price, in_interval, pct_error FROM forecast_outcomes
           WHERE forecast_date >= DATE '2026-12-01' AND in_interval IS NOT NULL"""
    ).df()
    con.close()
    o["tier"] = o["base_price"].map(tier_of)
    o["flip_item"] = o["item_slug"].isin(flip_items)
    rows = []
    for (h, tier, fi), g in o.groupby(["horizon_days", "tier", "flip_item"]):
        rows.append(
            {
                "horizon": int(h),
                "tier": tier,
                "flip_item": bool(fi),
                "n": len(g),
                "n_items": int(g["item_slug"].nunique()),
                "coverage": float(g["in_interval"].mean()),
                "median_pct_error": float(g["pct_error"].median()),
            }
        )
    return rows


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--archive-dir", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args(argv)

    df = training_frame(args.archive_dir)
    meta = pd.read_parquet(args.archive_dir / "item-metadata-bymykel.parquet")[["item_slug", "type_meta_collection_id"]]
    coll = df["item_id"].map(meta.set_index("item_slug")["type_meta_collection_id"])

    result = {
        "plan": "docs/plans/2026-12-23-training-data-audit.md",
        "frame": {"item_days": len(df), "items": int(df["item_id"].nunique())},
        "thresholds": {},
    }
    for name, thr in THRESHOLDS.items():
        flip = flag_flips(df, thr)
        fl = df[flip.to_numpy()]
        res = {
            "flip_days": int(flip.sum()),
            "flip_share_item_days": float(flip.mean()),
            "items_with_flip": int(fl["item_id"].nunique()),
            "by_year": fl["date"].dt.year.value_counts().sort_index().astype(int).to_dict(),
            "top_collections": coll[flip.to_numpy()]
            .astype(object)
            .fillna("none")
            .value_counts()
            .head(10)
            .astype(int)
            .to_dict(),
            "contamination": contamination(df, flip),
        }
        if name == PRIMARY:
            res["served_effect"] = served_effect(args.archive_dir, set(fl["item_id"]))
        result["thresholds"][name] = res

    primary = result["thresholds"][PRIMARY]["contamination"]
    worst = max(primary[f"target_h{h}"] for h in HORIZONS)
    result["verdict"] = {"worst_target_share": worst, "bar": 0.01, "material": worst >= 0.01}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2, default=str))
    print(json.dumps({k: v for k, v in result.items() if k != "thresholds"}, indent=2, default=str))
    for name, r in result["thresholds"].items():
        print(name, r["flip_days"], f"{r['flip_share_item_days']:.4%}", r["items_with_flip"], r["contamination"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
