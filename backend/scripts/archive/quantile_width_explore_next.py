# ruff: noqa: E402, B023  -- imports follow OPS_DIR/torch setup; bands() is called inside its own loop iteration
"""Exploratory: PyTorch seed ensemble and CatBoost (joint vs separate quantiles). Pre-11-19 rows only.

Same three cuts, fit/cal rows (qw.freeze_panels), target z and band construction as the frozen arms.
k_h is fit on each cut's calibration rows; test rows are only scored.
Run from cs2-oracle/backend: OMP_NUM_THREADS=1 PYTHONPATH=. venv/bin/python -u <this> ARMS_DIR OPS_DIR
"""

import sys

import torch

torch.set_num_threads(1)
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
from catboost import CatBoostRegressor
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
N_SEEDS = 5
CB = dict(iterations=600, depth=6, learning_rate=0.05, random_seed=qw.SEED, verbose=0, thread_count=4)
arms_dir = Path(sys.argv[1])

df = qw.prepare(qw.load_frame(ops_store.reader(("forecast_outcomes", "item_forecasts"))))
df = df[df["forecast_date"] < WINDOW_START].reset_index(drop=True)
assert df["forecast_date"].max() < WINDOW_START


def fix(zl, zh):
    zl, zh = np.asarray(zl, float), np.asarray(zh, float)
    return np.minimum(zl, zh - 1e-3), np.maximum(zh, zl + 1e-3)


def fit_k(z, zl, zh):
    mid, half = (zl + zh) / 2, np.maximum((zh - zl) / 2, 1e-3)
    return float(np.quantile(np.abs(z - mid) / half, qw.TARGET))


def scored(d, zl, zh, k):
    mid, half = (zl + zh) / 2, np.maximum((zh - zl) / 2, 1e-3) * k
    b, hw, a = d["b"].to_numpy(), d["hw"].to_numpy(), d["a"].to_numpy()
    lo, hi = b * (1 + (mid - half) * hw), b * (1 + (mid + half) * hw)
    return float(qw._score(d, lo, hi).mean()), 100 * float(((a >= lo) & (a <= hi)).mean())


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
        window_dates=14,
    )
    train, cal = qw.freeze_panels(df, cfg)
    X, mean, std = qn.design(train)
    z = train["z"].to_numpy()

    nets = [qn.fit_net(X, z, seed=qn.NN_SEED + j) for j in range(N_SEEDS)]
    print(f"cut{i}: {N_SEEDS} nets fit", flush=True)
    cb_joint = CatBoostRegressor(loss_function="MultiQuantile:alpha=0.1,0.9", **CB).fit(train[qw.FEATURES], z)
    cb_sep = {
        q: CatBoostRegressor(loss_function=f"Quantile:alpha={q}", **CB).fit(train[qw.FEATURES], z) for q in qw.QUANTILES
    }
    print(f"cut{i}: catboost fit", flush=True)
    lg, nn = qw.Artifact(arms_dir / f"cut{i}_lgbm"), qn.NNArtifact(arms_dir / f"cut{i}_nn")

    def bands(d, h):
        Xd = qn.design(d, mean, std)[0]
        per_seed = [qn._predict(n, Xd) for n in nets]
        pj = cb_joint.predict(d[qw.FEATURES])
        return {
            "lgbm": fix(*lg.model_band(d, h)),
            "nn": fix(*nn.model_band(d, h)),
            "nn_1seed_check": fix(*per_seed[0]),
            f"nn_{N_SEEDS}seed": fix(np.mean([p[0] for p in per_seed], 0), np.mean([p[1] for p in per_seed], 0)),
            "catboost_joint": fix(pj[:, 0], pj[:, 1]),
            "catboost_separate": fix(cb_sep[0.10].predict(d[qw.FEATURES]), cb_sep[0.90].predict(d[qw.FEATURES])),
        }

    for h in (3, 7):
        c = cal[cal["h"] == h].reset_index(drop=True)
        w, _ = qw.window_rows(df, h, cfg)
        assert w["forecast_date"].max() < WINDOW_START
        bc, bw = bands(c, h), bands(w, h)
        a = w["a"].to_numpy()
        base = float(qw._score(w, w["lo"], w["hi"]).mean())
        for name in bc:
            s, cov = scored(w, *bw[name], fit_k(c["z"].to_numpy(), *bc[name]))
            rows.append({"cut": i, "h": h, "arm": name, "vs_served": s / base, "coverage": cov})

R = pd.DataFrame(rows)
P = R.pivot_table(index=["h", "arm"], columns="cut", values="vs_served")
P["mean"] = P.mean(axis=1)
pd.set_option("display.width", 200)
print(P.join(R.groupby(["h", "arm"])["coverage"].mean().rename("mean_cov")).round(3).to_string())
