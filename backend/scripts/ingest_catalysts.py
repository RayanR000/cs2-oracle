#!/usr/bin/env python3
"""Catalyst calendar: Valve CS2 announcements -> per-item tags. Backfill and nightly entry point.

Design: `docs/specs/2026-12-23-catalyst-calendar-design.md`. Reuses the news and ByMykel
fetchers in `scripts/ingest_steam_news.py`, and rebuilds both files from the full feed each
run (about 1,700 posts; a few seconds), so a backfill and a nightly run are the same command.

    venv/bin/python scripts/ingest_catalysts.py --archive-dir ../price-archive
    venv/bin/python scripts/ingest_catalysts.py --archive-dir ../price-archive --offline --dry-run

Writes `catalyst-events.parquet` and `catalyst-tags.parquet` into the archive dir. Prints a JSON
line of row counts. Exit 1 if it would write zero tags (the zero-row guard).
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from collectors.catalyst_calendar import build_frames, load_overrides, load_rules

from scripts.ingest_steam_news import CACHE_DIR, fetch_crates, fetch_news

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")
logger = logging.getLogger("ingest_catalysts")

DEFAULT_ARCHIVE = Path(__file__).parent.parent.parent / "price-archive"
EVENTS_FILE = "catalyst-events.parquet"
TAGS_FILE = "catalyst-tags.parquet"


def universe_slugs(archive_dir: Path) -> list[str]:
    """Every item slug the archive prices, under the universe filter (backend invariants 1-2)."""
    import duckdb
    from db.archive import prices_relation
    from models.item_parser import archive_universe_sql_filter

    con = duckdb.connect()
    rel = prices_relation(con, archive_dir=archive_dir, columns=["item_slug", "source"])
    rows = con.sql(f"SELECT DISTINCT item_slug FROM {rel} WHERE {archive_universe_sql_filter()}").fetchall()
    return sorted(r[0] for r in rows if r[0])


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--archive-dir", type=Path, default=DEFAULT_ARCHIVE)
    ap.add_argument("--offline", action="store_true", help="use the cached news and ByMykel dumps")
    ap.add_argument("--dry-run", action="store_true", help="build and report, write nothing")
    args = ap.parse_args(argv)

    news = fetch_news(CACHE_DIR, offline=args.offline)
    dumps = fetch_crates(CACHE_DIR, offline=args.offline)
    fetched_at = datetime.now(UTC)
    slugs = universe_slugs(args.archive_dir)
    events, tags = build_frames(
        news, dumps["collections"], dumps["crates"], slugs, load_rules(), load_overrides(), fetched_at
    )
    counts = {
        "posts": sum(1 for n in news if n.get("feed_type") == 1),
        "events": len(events),
        "tags": len(tags),
        "items_tagged": int(tags.item_slug.nunique()) if len(tags) else 0,
    }
    if counts["tags"] == 0:
        logger.error("zero tags: the news feed, ByMykel or the archive slug list came back empty")
        print(json.dumps(counts))
        return 1
    if not args.dry_run:
        args.archive_dir.mkdir(parents=True, exist_ok=True)
        events.to_parquet(args.archive_dir / EVENTS_FILE, index=False)
        tags.to_parquet(args.archive_dir / TAGS_FILE, index=False)
        logger.info(f"wrote {EVENTS_FILE} and {TAGS_FILE} -> {args.archive_dir}")
    print(json.dumps(counts))
    return 0


if __name__ == "__main__":
    sys.exit(main())
