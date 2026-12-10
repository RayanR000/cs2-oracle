# ruff: noqa: E402  -- imports follow OPS_DIR/torch setup
"""Exploratory rolling-origin backtest: PyTorch vs LightGBM quantile-width arms, clean era only.

Never touches the confirmatory window: every row with forecast_date >= 2026-11-19 is dropped
right after loading, before anything is fit or scored.
Run from cs2-oracle/backend:  PYTHONPATH=. venv/bin/python <this file> OUT_DIR
"""

import sys
from datetime import date
from pathlib import Path

import pandas as pd
from db import ops_store, parquet

parquet.OPS_DIR = Path(sys.argv[2])
from scripts import quantile_width_nn as qn
from scripts import quantile_width_read as qw

WINDOW_START = date(2026, 11, 19)
CUTS = [  # fit_end, cal_start, cal_end, test_start  (18-day calibration, as in the real freeze)
    (date(2026, 9, 15), date(2026, 9, 16), date(2026, 10, 3), date(2026, 10, 4)),
    (date(2026, 9, 29), date(2026, 9, 30), date(2026, 10, 17), date(2026, 10, 18)),
    (date(2026, 10, 13), date(2026, 10, 14), date(2026, 10, 31), date(2026, 11, 1)),
]
TEST_DATES = 14

out = Path(sys.argv[1])
read = ops_store.reader(("forecast_outcomes", "item_forecasts"))
df = qw.prepare(qw.load_frame(read))
df = df[df["forecast_date"] < WINDOW_START].reset_index(drop=True)
assert df["forecast_date"].max() < WINDOW_START
print(f"panel: {len(df):,} rows, forecast dates {df['forecast_date'].min()}..{df['forecast_date'].max()}")

rows = []
for i, (fe, cs, ce, ts) in enumerate(CUTS):
    cfg = qw.Config(
        fit_start=date(2026, 8, 20),
        fit_end=fe,
        fit_resolved_by=cs,
        cal_start=cs,
        cal_end=ce,
        cal_resolved_by=ts,
        window_start=ts,
        window_dates=TEST_DATES,
    )
    sub = df
    lg_dir, nn_dir = out / f"cut{i}_lgbm", out / f"cut{i}_nn"
    lg = qw.freeze(sub, lg_dir, cfg)
    nn = qn.freeze_nn(sub, nn_dir, cfg)
    lga, nna = qw.Artifact(lg_dir), qn.NNArtifact(nn_dir)
    for h in (3, 7, 14):
        w, _ = qw.window_rows(sub, h, cfg)
        last = max(w["forecast_date"]) if len(w) else None
        assert last is None or last < WINDOW_START
        r_lg = qw.read_horizon(sub, lga, h, cfg)
        r_nn = qw.read_horizon(sub, nna, h, cfg, rival=lga)
        if r_nn["refused"]:
            print(f"cut{i} h={h}: refused ({r_nn['dates']} dates)")
            continue
        rows.append(
            {
                "cut": i,
                "fit_end": fe,
                "test": f"{ts}..{last}",
                "h": h,
                "fit_rows": lg["fit_rows"],
                "lgbm_vs_served": r_lg["ratio_served"],
                "nn_vs_served": r_nn["ratio_served"],
                "nn_vs_lgbm": r_nn["ratio_rival"],
                "nn_vs_lgbm_ci": tuple(round(x, 3) for x in r_nn["ci"]["ratio_rival"]),
                "cov_lgbm": r_lg["coverage"],
                "cov_nn": r_nn["coverage"],
                "cov_served": r_nn["cov_served"],
                "lgbm_verdict": r_lg["verdict"],
                "nn_verdict": r_nn["verdict"],
                "nn_challenger": r_nn.get("verdict_vs_rival"),
            }
        )
        print(rows[-1], flush=True)

pd.set_option("display.width", 250)
print(pd.DataFrame(rows).round(3).to_string(index=False))
