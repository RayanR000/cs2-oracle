#!/usr/bin/env python3
"""Replay the paper-trading accounts over history into a scratch directory.

    venv/bin/python scripts/papertrade_replay.py --archive-dir DIR --out-dir SCRATCH \\
        --start 2026-03-02 --end 2026-12-08

Replay results are exploratory (a strategy was chosen after seeing this history); only forward
trades after a strategy's freeze date count toward the real-money gate. Never point --out-dir at
the data repo. The two forecast-based strategies only trade on days that have stored forecasts.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from papertrade.runner import replay

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive-dir", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--start", type=date.fromisoformat, required=True)
    parser.add_argument("--end", type=date.fromisoformat, required=True)
    args = parser.parse_args()
    if (args.archive_dir / "ops").resolve() == args.out_dir.resolve():
        print("refusing to replay into the archive's own ops directory", file=sys.stderr)
        return 1
    print(json.dumps(replay(args.archive_dir, args.out_dir, args.start, args.end)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
