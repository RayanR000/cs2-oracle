#!/usr/bin/env python3
"""Score the catalyst tags against historical collection jumps. Read-only.

Design: `docs/specs/2026-12-23-catalyst-calendar-design.md` (Validation). The bar is fixed there,
before any run: recall >= 25% and p95 daily tagged share <= 5%. Run it once; the untagged list
is for the report and must never be used to tune the group rules.

    venv/bin/python scripts/catalyst_validate.py --archive-dir <price-archive> --json-out out.json

Exit 0 if the bar passes, 1 if not, 2 on error.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent.parent))

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")
logger = logging.getLogger("catalyst_validate")

JUMP = float(np.log(1.3))
FOLLOW = float(np.log(1.1))
MIN_ITEMS = 3
RECALL_LOOKBACK_DAYS = 3
FOLLOW_DAYS = 7
CAUGHT_SHARE = 0.5
BAR_RECALL = 0.25
BAR_SHARE_P95 = 0.05
START, END = date(2016, 1, 1), date(2026, 12, 21)


def collection_resid(
    prices: pd.DataFrame, members: dict[str, list[str]], market: pd.Series | None = None
) -> pd.DataFrame:
    """Per (collection, day): median one-day log return of its items minus the market median.

    *prices*: item_slug, day, px. A return needs the previous calendar day's price. *market*
    (day -> median return over all items) defaults to the median over *prices*.
    Returns target_id, day, resid, n_items, is_jump, for collection-days with >= 3 items.
    """
    p = prices[prices.px > 0].sort_values(["item_slug", "day"]).copy()
    p["day"] = pd.to_datetime(p.day)
    prev_day = p.groupby("item_slug").day.shift(1)
    prev_px = p.groupby("item_slug").px.shift(1)
    consecutive = (p.day - prev_day).dt.days == 1
    p["ret"] = np.where(consecutive, np.log(p.px / prev_px), np.nan)
    p = p.dropna(subset=["ret"])
    if market is None:
        market = p.groupby("day").ret.median()
    market.index = pd.to_datetime(market.index)
    p["resid"] = p.ret - p.day.map(market)
    mem = pd.DataFrame([(t, s) for t, ss in members.items() for s in ss], columns=["target_id", "item_slug"])
    j = p.merge(mem, on="item_slug")
    g = j.groupby(["target_id", "day"]).agg(resid=("resid", "median"), n_items=("resid", "size")).reset_index()
    g = g[g.n_items >= MIN_ITEMS].copy()
    g["is_jump"] = g.resid.abs() >= JUMP
    g["day"] = g.day.dt.date
    return g.sort_values(["target_id", "day"]).reset_index(drop=True)


def _tagged_pairs(tags: pd.DataFrame, members: dict[str, list[str]], start: date, end: date) -> set[tuple[str, date]]:
    """(collection, day) pairs where >= half of the collection's items carry a tag effective that day."""
    t = tags[(tags.effective_day >= start) & (tags.effective_day <= end)]
    tagged = t.groupby("effective_day").item_slug.agg(set).to_dict()
    out = set()
    for day, items in tagged.items():
        for cid, mem in members.items():
            if mem and len(items.intersection(mem)) >= CAUGHT_SHARE * len(mem):
                out.add((cid, day))
    return out


def score(
    resid: pd.DataFrame,
    tags: pd.DataFrame,
    members: dict[str, list[str]],
    start: date,
    end: date,
    priced: pd.Series | None = None,
) -> dict:
    """Recall, precision and breadth of *tags* against *resid* (from `collection_resid`).

    *priced* (day -> number of items with a price) is the breadth denominator; it defaults to
    the union of the collections' members, which is what the unit tests use.
    """
    r = resid[(resid.day >= start) & (resid.day <= end)]
    last_day = r.day.max() if len(r) else start
    end = min(end, last_day)
    pairs = _tagged_pairs(tags, members, start, end)

    jumps = r[r.is_jump]
    caught, untagged = 0, []
    for row in jumps.itertuples():
        window = {(row.target_id, row.day - timedelta(days=k)) for k in range(RECALL_LOOKBACK_DAYS + 1)}
        if window & pairs:
            caught += 1
        else:
            untagged.append({"target_id": row.target_id, "day": str(row.day), "resid": float(row.resid)})
    untagged.sort(key=lambda u: -abs(u["resid"]))

    big = {(row.target_id, row.day) for row in r.itertuples() if abs(row.resid) >= FOLLOW}
    followed = sum(1 for cid, d in pairs if any((cid, d + timedelta(days=k)) in big for k in range(FOLLOW_DAYS + 1)))

    t = tags[(tags.effective_day >= start) & (tags.effective_day <= end)]
    per_day = t.groupby("effective_day").item_slug.nunique()
    if priced is None:
        universe = {s for ss in members.values() for s in ss}
        n_univ = max(1, len(universe | set(t.item_slug)))
        shares = per_day / n_univ
    else:
        shares = (per_day / per_day.index.map(lambda d: priced.get(d, np.nan))).dropna()
    shares = shares.astype(float)

    recall = caught / len(jumps) if len(jumps) else 0.0
    share_p95 = float(shares.quantile(0.95)) if len(shares) else 0.0
    return {
        "recall": recall,
        "n_jumps": len(jumps),
        "precision": followed / len(pairs) if pairs else 0.0,
        "n_tagged_pairs": len(pairs),
        "share_median": float(shares.median()) if len(shares) else 0.0,
        "share_p95": share_p95,
        "share_max": float(shares.max()) if len(shares) else 0.0,
        "passes": bool(recall >= BAR_RECALL and share_p95 <= BAR_SHARE_P95),
        "untagged": untagged,
    }


def _members_from_bymykel(collections: list[dict], item_slugs: list[str]) -> dict[str, list[str]]:
    from collectors.catalyst_calendar import build_targets, load_rules, resolve_items, slug_index

    idx = slug_index(item_slugs)
    targets = build_targets(collections, [], load_rules())
    return {t.target_id: m for t in targets if (m := resolve_items(t, idx))}


def main(argv=None) -> int:
    import duckdb
    from db.archive import prices_relation
    from models.item_parser import archive_universe_sql_filter

    from scripts.ingest_steam_news import CACHE_DIR, fetch_crates

    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--archive-dir", type=Path, required=True)
    ap.add_argument("--json-out", type=Path, required=True)
    ap.add_argument("--offline", action="store_true", help="use cached ByMykel dumps")
    args = ap.parse_args(argv)

    tags = pd.read_parquet(args.archive_dir / "catalyst-tags.parquet")
    tags["effective_day"] = pd.to_datetime(tags.effective_day).dt.date
    dumps = fetch_crates(CACHE_DIR, offline=args.offline)

    con = duckdb.connect()
    rel = prices_relation(con, archive_dir=args.archive_dir, columns=["item_slug", "day", "source", "mean_price"])
    uni = archive_universe_sql_filter()
    con.sql(
        f"""CREATE TEMP TABLE px AS SELECT item_slug, CAST(day AS DATE) AS day, median(mean_price) AS px
        FROM {rel} WHERE {uni} AND mean_price > 0 AND day BETWEEN DATE '{START}' AND DATE '{END}'
        GROUP BY 1, 2"""
    )
    slugs = [r[0] for r in con.sql("SELECT DISTINCT item_slug FROM px").fetchall()]
    members = _members_from_bymykel(dumps["collections"], slugs)
    logger.info(f"{len(members)} collections with priced items; {len(slugs):,} priced items")
    market = (
        con.sql(
            """SELECT day, median(ln(px / prev)) AS m FROM (
                 SELECT day, px, lag(px) OVER (PARTITION BY item_slug ORDER BY day) AS prev,
                        lag(day) OVER (PARTITION BY item_slug ORDER BY day) AS pday FROM px)
               WHERE prev > 0 AND day - pday = 1 GROUP BY 1"""
        )
        .df()
        .set_index("day")
        .m
    )
    priced = con.sql("SELECT day, count(*) AS n FROM px GROUP BY 1").df().set_index("day").n
    priced.index = pd.to_datetime(priced.index).date
    wanted = sorted({s for ss in members.values() for s in ss})
    con.register("wanted", pd.DataFrame({"item_slug": wanted}))
    prices = con.sql("SELECT px.* FROM px JOIN wanted USING (item_slug)").df()

    resid = collection_resid(prices, members, market)
    result = score(resid, tags, members, START, END, priced=priced)
    result["untagged_top20"] = result.pop("untagged")[:20]
    result["bar"] = {"recall": BAR_RECALL, "share_p95": BAR_SHARE_P95}
    args.json_out.write_text(json.dumps(result, indent=2, default=str))
    print(json.dumps({k: v for k, v in result.items() if k != "untagged_top20"}, default=str))
    return 0 if result["passes"] else 1


if __name__ == "__main__":
    sys.exit(main())
