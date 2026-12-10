#!/usr/bin/env python3
"""Daily Steam sell-listing snapshot -- entry point for CI and manual runs.

    # full daily run (one call, a few seconds)
    venv/bin/python scripts/run_steam_listings.py

    # verify connectivity and payload shape without writing
    venv/bin/python scripts/run_steam_listings.py --dry-run

Writes only `price-archive/steam-listings-YYYY-MM.parquet`; nothing here imports `database`.

Exit codes: 0 on success, 1 if the feed failed or looked frozen.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from collectors.steam_listings import SteamListingsError, collect

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")
logger = logging.getLogger("run_steam_listings")

DEFAULT_ARCHIVE = Path(__file__).parent.parent.parent / "price-archive"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive-dir", type=Path, default=DEFAULT_ARCHIVE)
    parser.add_argument(
        "--date",
        type=str,
        default=None,
        help="Snapshot day as YYYY-MM-DD. Defaults to the aggregator's resolved snapshot date so these "
        "rows carry the same day label as the price rows they join to.",
    )
    parser.add_argument("--dry-run", action="store_true", help="Fetch and parse, write nothing.")
    args = parser.parse_args()
    day = date.fromisoformat(args.date) if args.date else None
    try:
        summary = collect(archive_dir=args.archive_dir, snapshot_day=day, dry_run=args.dry_run)
    except SteamListingsError as exc:
        logger.error("Steam listings collection failed: %s", exc)
        print(json.dumps({"status": "failed", "steam_listing_rows": 0, "error": str(exc)}, indent=2))
        return 1
    print(json.dumps(summary, indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
