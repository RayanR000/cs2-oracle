#!/usr/bin/env python3
"""Export the forecast record and its accuracy as JSON for the public site.

docs/specs/2026-12-16-public-site-design.md. Reads the ops partitions; writes, into --out:

  meta.json       {"forecast_date", "generated_at", "n_items"}
  items.json      [{"id", "name", "tier", "current_price"}]   (search index)
  item/<id>.json  the item, its "ranges" {"<h>": {"low", "high"}} and "forecast_date"
  accuracy.json   dollar-basis hit rate by horizon and tier over the last 30 scored dates, plus a weekly series

Only served items at or above $1. Ranges carry low and high only: no mid, no direction (a range forecaster,
docs/changelog/2026-08-15-cs2-oracle-is-a-range-forecaster.md). The output is swapped in whole, so a failed
export leaves the previous files in place.

    venv/bin/python -m scripts.export_site --out ../site/public/data
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
from collections.abc import Callable
from datetime import UTC, date, datetime
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).parent.parent))

from backtest.scoring import excluded_forecast_date, price_tier
from models import serve_universe

TIERS = (1, 2, 3, 4, 5)
HORIZONS = (3, 7, 14, 30)


def _day(v) -> date:
    return pd.Timestamp(v).date()


def build_items(read: Callable[[str], list]) -> tuple[date | None, list[dict]]:
    """(latest forecast_date, served items >= $1 with their ranges), sorted by name."""
    latest = read("SELECT MAX(forecast_date) AS d FROM item_forecasts")
    if not latest or latest[0].d is None:
        return None, []
    fd = _day(latest[0].d)
    served = {iid for iid, _ in serve_universe.served_items(fd, read).values()}
    rows = read(
        "SELECT f.item_id, i.name, f.horizon_days, f.price_low, f.price_high, f.current_price "
        "FROM item_forecasts f JOIN items i ON i.id = f.item_id "
        f"WHERE f.forecast_date = '{fd.isoformat()}' AND f.current_price >= 1"
    )
    items: dict[int, dict] = {}
    for r in rows:
        iid = int(r.item_id)
        if iid not in served:
            continue
        it = items.setdefault(
            iid,
            {
                "id": iid,
                "name": r.name,
                "tier": price_tier(float(r.current_price)),
                "current_price": float(r.current_price),
                "ranges": {},
            },
        )
        it["ranges"][str(int(r.horizon_days))] = {"low": float(r.price_low), "high": float(r.price_high)}
    return fd, sorted(items.values(), key=lambda x: x["name"])


def build_accuracy(read: Callable[[str], list], window_dates: int = 30, min_rows: int = 200) -> dict:
    """Dollar-basis hit rate (low <= actual <= high) on scored rows >= $1 from established items."""
    rows = read(
        "SELECT o.forecast_date, o.horizon_days, o.current_price, o.predicted_price_low, "
        "o.predicted_price_high, o.actual_price "
        f"FROM forecast_outcomes o JOIN items i ON i.id = o.item_id AND {serve_universe.established_sql('i')} "
        "WHERE o.actual_price IS NOT NULL AND o.current_price >= 1 "
        "AND o.predicted_price_low IS NOT NULL AND o.predicted_price_high IS NOT NULL"
    )
    df = pd.DataFrame(rows, columns=["fd", "h", "px", "lo", "hi", "y"])
    by_tier: dict[str, dict[str, float | None]] = {str(h): {str(k): None for k in TIERS} for h in HORIZONS}
    weekly: list[dict] = []
    windows: dict[str, dict[str, str] | None] = {str(h): None for h in HORIZONS}
    if not df.empty:
        df["fd"] = [_day(v) for v in df["fd"]]
        df = df[[excluded_forecast_date(v) is None for v in df["fd"]]].copy()
        df["tier"] = [price_tier(float(p)) for p in df["px"]]
        df["hit"] = (df["y"] >= df["lo"]) & (df["y"] <= df["hi"])
        for h, g in df.groupby("h"):
            if str(int(h)) not in by_tier:
                continue
            recent = sorted(g["fd"].unique())[-window_dates:]
            w = g[g["fd"].isin(recent)]
            windows[str(int(h))] = {"start": recent[0].isoformat(), "end": recent[-1].isoformat()}
            for k, c in w.groupby("tier"):
                if str(int(k)) in by_tier[str(int(h))] and len(c) >= min_rows:
                    by_tier[str(int(h))][str(int(k))] = round(float(c["hit"].mean()), 4)
        df["week"] = [(pd.Timestamp(v) - pd.Timedelta(days=pd.Timestamp(v).weekday())).date() for v in df["fd"]]
        for (wk, h), c in df.groupby(["week", "h"]):
            if len(c) >= min_rows:
                weekly.append({"week": wk.isoformat(), "horizon": int(h), "hit_rate": round(float(c["hit"].mean()), 4)})
        weekly.sort(key=lambda x: (x["week"], x["horizon"]))
    return {"window_dates": window_dates, "windows": windows, "by_tier": by_tier, "weekly": weekly}


def write_site_data(out_dir: Path, read: Callable[[str], list]) -> dict[str, int]:
    """Write every file into a temp dir, then swap it over *out_dir*. Raises when there is nothing to show."""
    fd, items = build_items(read)
    if fd is None or not items:
        raise RuntimeError("no forecasts")
    acc = build_accuracy(read)
    out_dir = Path(out_dir)
    out_dir.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=".site-data-", dir=out_dir.parent))
    try:
        (tmp / "item").mkdir()
        meta = {
            "forecast_date": fd.isoformat(),
            "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "n_items": len(items),
        }
        (tmp / "meta.json").write_text(json.dumps(meta))
        index = [{k: it[k] for k in ("id", "name", "tier", "current_price")} for it in items]
        (tmp / "items.json").write_text(json.dumps(index, ensure_ascii=False))
        for it in items:
            (tmp / "item" / f"{it['id']}.json").write_text(
                json.dumps({**it, "forecast_date": fd.isoformat()}, ensure_ascii=False)
            )
        (tmp / "accuracy.json").write_text(json.dumps(acc))
        if out_dir.exists():
            shutil.rmtree(out_dir)
        os.replace(tmp, out_dir)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    cells = sum(v is not None for row in acc["by_tier"].values() for v in row.values())
    return {"items": len(items), "accuracy_cells": cells}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", required=True, type=Path)
    args = ap.parse_args(argv)
    from db import ops_store

    read = ops_store.reader(("item_forecasts", "forecast_outcomes", "items"))
    try:
        counts = write_site_data(args.out, read)
    except RuntimeError as e:
        print(f"export_site: {e}; previous output left in place", file=sys.stderr)
        return 1
    print(f"export_site: {counts}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
