# ruff: noqa: E402  -- imports follow OPS_DIR/torch setup
"""Exploratory: why does the PyTorch arm beat LightGBM at h=3? Pre-11-19 rows only.

1. Split each arm's interval score into width vs miss penalty, overall and by price tier.
2. Ablations: LightGBM with fine buckets (hypothesis: coarse buckets), PyTorch without the z clip.
Run from cs2-oracle/backend: PYTHONPATH=. venv/bin/python <this> OUT_DIR OPS_DIR ARMS_DIR
"""

import sys
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
from db import ops_store, parquet

parquet.OPS_DIR = Path(sys.argv[2])
from scripts import quantile_width_nn as qn
from scripts import quantile_width_read as qw

WINDOW_START = date(2026, 11, 19)
CUTS = [
    (date(2026, 9, 15), date(2026, 9, 16), date(2026, 10, 3), date(2026, 10, 4)),
    (date(2026, 9, 29), date(2026, 9, 30), date(2026, 10, 17), date(2026, 10, 18)),
    (date(2026, 10, 13), date(2026, 10, 14), date(2026, 10, 31), date(2026, 11, 1)),
]
H = 3
out = Path(sys.argv[1])
prev = Path(sys.argv[3])  # base arms frozen by quantile_width_explore_rolling.py

df = qw.prepare(qw.load_frame(ops_store.reader(("forecast_outcomes", "item_forecasts"))))
df = df[df["forecast_date"] < WINDOW_START].reset_index(drop=True)
assert df["forecast_date"].max() < WINDOW_START

BASE_LGB = dict(qw.LGB_PARAMS)
FINE_LGB = {**BASE_LGB, "min_child_samples": 50, "num_leaves": 63, "n_estimators": 600}
BASE_NN = dict(qn.NN_PARAMS)


def parts(w, lo, hi):
    a, b = w["a"].to_numpy(), w["b"].to_numpy()
    lo, hi = np.asarray(lo), np.asarray(hi)
    width = (hi - lo) / b
    pen = (2 / qw.ALPHA) * (np.maximum(lo - a, 0) + np.maximum(a - hi, 0)) / b
    hit = ((a >= lo) & (a <= hi)).astype(float)
    return width, pen, hit


summary, tiers = [], []
for i, (fe, cs, ce, ts) in enumerate(CUTS):
    cfg = qw.Config(
        fit_start=date(2026, 8, 20),
        fit_end=fe,
        fit_resolved_by=cs,
        cal_start=cs,
        cal_end=ce,
        cal_resolved_by=ts,
        window_start=ts,
        window_dates=14,
    )
    arms = {"lgbm": qw.Artifact(prev / f"cut{i}_lgbm"), "nn": qn.NNArtifact(prev / f"cut{i}_nn")}

    qw.LGB_PARAMS.clear()
    qw.LGB_PARAMS.update(FINE_LGB)
    qw.freeze(df, out / f"cut{i}_lgbm_fine", cfg)
    qw.LGB_PARAMS.clear()
    qw.LGB_PARAMS.update(BASE_LGB)
    arms["lgbm_fine"] = qw.Artifact(out / f"cut{i}_lgbm_fine")

    qn.NN_PARAMS["z_clip"] = 1e9
    qn.freeze_nn(df, out / f"cut{i}_nn_noclip", cfg)
    qn.NN_PARAMS.clear()
    qn.NN_PARAMS.update(BASE_NN)
    arms["nn_noclip"] = qn.NNArtifact(out / f"cut{i}_nn_noclip")

    w, _ = qw.window_rows(df, H, cfg)
    assert w["forecast_date"].max() < WINDOW_START
    sw, sp, sh = parts(w, w["lo"], w["hi"])
    base = (sw + sp).mean()
    for name, art in [("served", None), *arms.items()]:
        if art is None:
            width, pen, hit = sw, sp, sh
        else:
            width, pen, hit = parts(w, *art.model_interval(w, H))
        summary.append(
            {
                "cut": i,
                "arm": name,
                "coverage": 100 * hit.mean(),
                "width": width.mean(),
                "miss_penalty": pen.mean(),
                "score": (width + pen).mean(),
                "vs_served": (width + pen).mean() / base,
            }
        )
        for t in (1, 2, 3, 4, 5):
            m = (w["tier"] == t).to_numpy()
            if m.sum():
                tiers.append(
                    {
                        "cut": i,
                        "arm": name,
                        "tier": t,
                        "n": int(m.sum()),
                        "coverage": 100 * hit[m].mean(),
                        "width": width[m].mean(),
                        "score": (width[m] + pen[m]).mean(),
                    }
                )

pd.set_option("display.width", 250)
S = pd.DataFrame(summary)
print(S.round(4).to_string(index=False))
print("\nmean over cuts")
print(S.groupby("arm")[["coverage", "width", "miss_penalty", "score", "vs_served"]].mean().round(4).to_string())
T = pd.DataFrame(tiers)
print("\nby tier, mean over cuts")
print(T.pivot_table(index="tier", columns="arm", values=["score", "width", "coverage"]).round(4).to_string())
print(T.groupby("tier")["n"].mean().round(0).to_string())
