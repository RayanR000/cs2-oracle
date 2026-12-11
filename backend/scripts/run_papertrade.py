#!/usr/bin/env python3
"""Nightly paper-trading step -- entry point for CI and manual runs.

    venv/bin/python scripts/run_papertrade.py --archive-dir ../archive/price-archive

Advances every strategy account through the day (catching up any missed days) and writes
`<archive-dir>/ops/paper_trading/*.parquet`. A day already stored is skipped, so a rerun is safe.

Exit codes: 0 on success, 1 on failure or when every row count is zero.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from papertrade.runner import collect

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")
logger = logging.getLogger("run_papertrade")

DEFAULT_ARCHIVE = Path(__file__).parent.parent.parent / "price-archive"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive-dir", type=Path, default=DEFAULT_ARCHIVE)
    parser.add_argument("--date", type=str, default=None, help="YYYY-MM-DD (default: today)")
    args = parser.parse_args()
    day = date.fromisoformat(args.date) if args.date else None
    try:
        counts = collect(args.archive_dir, day)
    except Exception:
        logger.exception("paper trading failed")
        return 1
    print(json.dumps(counts))
    if not any(counts.values()):
        logger.error("every paper-trading row count is zero")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
