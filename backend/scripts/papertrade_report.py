#!/usr/bin/env python3
"""Print the paper-trading scoreboard and the real-money gate.

    venv/bin/python scripts/papertrade_report.py --out-dir ../price-archive/ops
    venv/bin/python scripts/papertrade_report.py --out-dir SCRATCH            # replay (exploratory)
    venv/bin/python scripts/papertrade_report.py --out-dir ... --forward-only # only dates after freeze

Read-only. Replay output is exploratory; the gate is meaningful only with --forward-only on the
CI ledger. The count of strategies tried is printed beside every verdict.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).parent.parent))

from papertrade.report import forward_since, gate, scoreboard


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--forward-only", action="store_true")
    args = parser.parse_args()
    since = forward_since(args.out_dir) if args.forward_only else None
    sb = scoreboard(args.out_dir, since)
    if sb.empty:
        print("no paper-trading ledger found", file=sys.stderr)
        return 1
    pd.set_option("display.width", 200)
    pd.set_option("display.float_format", lambda v: f"{v:+.4f}")
    print(sb.drop(columns=["config_void"]).to_string(index=False))
    print()
    print(gate(sb).to_string(index=False))
    print(f"\nstrategies tried: {len(sb)} (controls included); window: {'forward only' if since else 'all dates'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
