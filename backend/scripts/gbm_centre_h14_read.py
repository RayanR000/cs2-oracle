#!/usr/bin/env python3
"""Does the served GBM centre beat the last-price centre at h=14, on dates nobody has seen?

Instrument for `docs/research/2026-12-09-gbm-centre-h14-preregistration.md`. The window, the bars
and the void conditions are fixed there; this script only computes the numbers they are applied to.

On the FIRST WINDOW_DATES scoreable h=14 forecast dates >= WINDOW_START (served cohort >= $1,
documented date exclusions applied):

  r_hat  mid / current_price - 1   (the model's return on its OWN quote, as centre_vs_lastprice)
  r      actual / base - 1
  skill  1 - mean|r - r_hat| / mean|r|, paired per row

Statistics are the lag-centre read's, reused rather than copied: moving-block bootstrap over forecast
dates (block = 14), halves (dates 1-10 / 11-20), and a placebo that permutes r_hat across items
within each date. The centre is served unshrunk, so lambda is 1 by construction, not a fit.

REFUSAL GUARD. Fewer than WINDOW_DATES scoreable window dates: the script prints the count and
computes nothing else. One run is the protocol; the prereg enforces it, the script cannot.

The read never writes.

    venv/bin/python -m scripts.gbm_centre_h14_read
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent.parent))

from backtest.scoring import excluded_forecast_date

from scripts import lag_centre_read as lcr

HORIZON = 14
WINDOW_START = date(2026, 11, 26)  # first h=14 forecast date with no resolved outcome on 2026-12-09
WINDOW_DATES = 20
MIN_ROW_PRICE = 1.0

BAR_SKILL = 0.005
N_BOOT = 2000
N_PLACEBO = 200
CI = 0.90
SEED = 20261209
PLACEBO_MEAN_MAX = 0.005
MIN_TILTED_SHARE = 0.05


def load_panel(read: Callable[[str], list], *, window_start: date = WINDOW_START) -> pd.DataFrame:
    """Scoreable served h=14 rows: date, slug, r, f (= r_hat), model_version. Not yet windowed."""
    rows = read(
        "SELECT forecast_date, item_id, base_price, actual_price, current_price, "
        "predicted_price_mid, model_version FROM forecast_outcomes "
        f"WHERE horizon_days = {HORIZON} AND actual_price IS NOT NULL AND actual_price > 0 "
        f"AND predicted_price_mid IS NOT NULL AND base_price >= {MIN_ROW_PRICE}"
    )
    recs = []
    for r in rows:
        d = lcr._as_date(r.forecast_date)
        if d is None or d < window_start or excluded_forecast_date(d) is not None:
            continue
        base = float(r.base_price)
        q = float(r.current_price) if r.current_price and float(r.current_price) > 0 else base
        recs.append(
            (d, r.item_id, float(r.actual_price) / base - 1.0, float(r.predicted_price_mid) / q - 1.0, r.model_version)
        )
    return pd.DataFrame(recs, columns=["date", "slug", "r", "f", "model_version"])


def verdict(skill, lo, halves, plc, tilted, n_models) -> str:
    if n_models != 1:
        return "VOID (model changed in window)"
    if tilted < MIN_TILTED_SHARE:
        return "VOID (centre flat)"
    if float(np.mean(plc)) > PLACEBO_MEAN_MAX:
        return "VOID (placebo)"
    if skill >= BAR_SKILL and lo > 0 and all(h > 0 for h in halves) and skill > np.quantile(plc, 0.95):
        return "PASS"
    return "REFUTED"


def read(reader: Callable[[str], list], *, min_dates: int = WINDOW_DATES, seed: int = SEED) -> dict:
    """*min_dates* exists for the synthetic tests; the CLI never exposes it."""
    panel = load_panel(reader)
    n_dates = panel["date"].nunique() if len(panel) else 0
    if n_dates < min_dates:
        return {"refused": True, "dates": int(n_dates), "need": min_dates}
    panel = lcr.first_dates(panel, min_dates)
    rng = np.random.default_rng(seed)
    dates, agg = lcr._per_date(panel, 1.0)
    half = len(dates) // 2
    skill = lcr._skill(agg)
    lo, hi = lcr.interval(lcr.block_bootstrap(agg, HORIZON, N_BOOT, rng), CI)
    halves = (lcr._skill(agg[:half]), lcr._skill(agg[half:]))
    plc = lcr.placebo(panel, 1.0, N_PLACEBO, rng)
    tilted = float((panel["f"].abs() > 1e-9).mean())
    n_models = int(panel["model_version"].nunique())
    return {
        "refused": False,
        "dates": len(dates),
        "first": str(dates[0]),
        "last": str(dates[-1]),
        "rows": len(panel),
        "skill": skill,
        "ci": (lo, hi),
        "halves": halves,
        "placebo_mean": float(np.mean(plc)),
        "placebo_p95": float(np.quantile(plc, 0.95)),
        "tilted": tilted,
        "models": n_models,
        "verdict": verdict(skill, lo, halves, plc, tilted, n_models),
    }


def render(res: dict) -> str:
    if res["refused"]:
        return f"h={HORIZON}: REFUSED. {res['dates']} scoreable window dates, need {res['need']}. Nothing computed."
    return "\n".join(
        [
            f"h={HORIZON}: {res['dates']} dates ({res['first']}..{res['last']}), {res['rows']:,} rows, "
            f"{res['models']} model version(s), centre tilted on {res['tilted']:.1%}",
            f"skill = {res['skill']:+.4f}  {int(CI * 100)}% CI [{res['ci'][0]:+.4f}, {res['ci'][1]:+.4f}]",
            f"halves = {res['halves'][0]:+.4f} / {res['halves'][1]:+.4f}",
            f"placebo mean {res['placebo_mean']:+.4f}, p95 {res['placebo_p95']:+.4f}",
            f"verdict: {res['verdict']}",
        ]
    )


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--archive-dir", type=Path, default=None, help="price-archive dir (default: db.parquet's)")
    args = ap.parse_args(argv)
    from db import ops_store
    from db.parquet import OPS_DIR

    ops_root = (args.archive_dir or OPS_DIR.parent) / "ops"
    res = read(ops_store.reader(("forecast_outcomes",), root=ops_root))
    print(render(res))
    return 2 if res["refused"] else 0


if __name__ == "__main__":
    sys.exit(main())
