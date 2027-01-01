#!/usr/bin/env python
"""Pick the mode of a scheduled Price Forecast run: ``full`` or ``predict-only``.

The weekly retrain is due from Monday 00:00 UTC. The first run that finds no model
trained since then retrains, whichever day it starts: keying on "today is Monday"
skipped the week whenever Monday evening's chain slipped past midnight (12-21, 12-28).
Stdlib only.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

MODEL_DIR = Path(__file__).resolve().parents[1] / "models" / "saved_models"


def run_mode(model_dir: Path, now: datetime) -> str:
    """``full`` unless the restored artifact has boosters and was trained this week."""
    if not any(model_dir.glob("*.txt")):
        return "full"
    try:
        meta = json.loads((model_dir / "meta.json").read_text())
        trained = datetime.fromisoformat(meta["trained_at"])
    except (OSError, ValueError, KeyError, TypeError):
        return "full"
    if trained.tzinfo is None:
        trained = trained.replace(tzinfo=UTC)
    week_start = (now - timedelta(days=now.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
    return "predict-only" if trained >= week_start else "full"


if __name__ == "__main__":
    print(run_mode(MODEL_DIR, datetime.now(UTC)))
