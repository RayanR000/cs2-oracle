# ruff: noqa: E402  -- imports follow OPS_DIR/torch setup
"""Exploratory hybrids of the frozen-per-cut LightGBM and PyTorch arms. Pre-11-19 rows only.

Every choice (blend scale k, routing per tier, per-tier k) is made on each cut's calibration rows;
the test rows are only scored.
Run from cs2-oracle/backend: PYTHONPATH=. venv/bin/python <this> ARMS_DIR OPS_DIR
"""

import sys
from datetime import date
from pathlib import Path

import torch

torch.set_num_threads(1)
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
arms_dir = Path(sys.argv[1])
df = qw.prepare(qw.load_frame(ops_store.reader(("forecast_outcomes", "item_forecasts"))))
df = df[df["forecast_date"] < WINDOW_START].reset_index(drop=True)
assert df["forecast_date"].max() < WINDOW_START


def tier_group(d):  # tiers 4 and 5 are too small alone
    return np.minimum(d["tier"].to_numpy(), 4)


def fit_k(z, zl, zh, groups=None):
    mid, half = (zl + zh) / 2, np.maximum((zh - zl) / 2, 1e-3)
    s = np.abs(z - mid) / half
    if groups is None:
        return float(np.quantile(s, qw.TARGET))
    return {g: float(np.quantile(s[groups == g], qw.TARGET)) for g in np.unique(groups)}


def interval(d, zl, zh, k):
    if isinstance(k, dict):
        k = np.array([k.get(g, np.median(list(k.values()))) for g in tier_group(d)])
    mid, half = (zl + zh) / 2, np.maximum((zh - zl) / 2, 1e-3) * k
    b, hw = d["b"].to_numpy(), d["hw"].to_numpy()
    return b * (1 + (mid - half) * hw), b * (1 + (mid + half) * hw)


def score(d, lo, hi):
    a = d["a"].to_numpy()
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
    lg, nn = qw.Artifact(arms_dir / f"cut{i}_lgbm"), qn.NNArtifact(arms_dir / f"cut{i}_nn")
    _, cal = qw.freeze_panels(df, cfg)
    for h in (3, 7):
        c = cal[cal["h"] == h].reset_index(drop=True)
        w, _ = qw.window_rows(df, h, cfg)
        assert w["forecast_date"].max() < WINDOW_START
        zc, gc = c["z"].to_numpy(), tier_group(c)
        band = {}  # name -> (cal zl, zh, test zl, zh)
        for name, art in (("lgbm", lg), ("nn", nn)):
            band[name] = (*art.model_band(c, h), *art.model_band(w, h))
        L, N = band["lgbm"], band["nn"]
        band["blend"] = tuple((a + b) / 2 for a, b in zip(L, N))

        res = {"served": score(w, w["lo"].to_numpy(), w["hi"].to_numpy())}
        for name, (czl, czh, tzl, tzh) in band.items():
            res[name] = score(w, *interval(w, tzl, tzh, fit_k(zc, czl, czh)))
            res[name + "+tier_k"] = score(w, *interval(w, tzl, tzh, fit_k(zc, czl, czh, gc)))
        # routing: per tier group, the arm with the lower calibration score
        kl, kn = fit_k(zc, *L[:2]), fit_k(zc, *N[:2])
        cal_l = qw._score(c, *interval(c, *L[:2], kl))
        cal_n = qw._score(c, *interval(c, *N[:2], kn))
        pick = {g: "nn" if cal_n[gc == g].mean() < cal_l[gc == g].mean() else "lgbm" for g in np.unique(gc)}
        lo_l, hi_l = interval(w, *L[2:], kl)
        lo_n, hi_n = interval(w, *N[2:], kn)
        use_n = np.array([pick.get(g, "nn") == "nn" for g in tier_group(w)])
        res["routed"] = score(w, np.where(use_n, lo_n, lo_l), np.where(use_n, hi_n, hi_l))
        base = res["served"][0]
        for name, (s, cov) in res.items():
            rows.append({"cut": i, "h": h, "arm": name, "vs_served": s / base, "coverage": cov})
        print(f"cut{i} h={h} routing on cal: {pick}", flush=True)

R = pd.DataFrame(rows)
P = R.pivot_table(index=["h", "arm"], columns="cut", values="vs_served")
P["mean"] = P.mean(axis=1)
C = R.groupby(["h", "arm"])["coverage"].mean().rename("mean_cov")
pd.set_option("display.width", 200)
print(P.join(C).round(3).sort_index(level=[0]).to_string())
