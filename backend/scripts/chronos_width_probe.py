"""Offline probe: does a zero-shot Chronos-Bolt band beat the served-style climatology band?

Read-only. Reads the Steam (source IS NULL) series from the local archive copy, scores
Chronos quantile widths against a replica of the served climatology scale (per-item h-day
return std, shrunk to the price-tier pool with K=320, 1460-day window), at h=7/14 over 2025
weekly origins. Result and caveats: docs/changelog/2026-12-20-chronos-width-probe.md.
Not the served pipeline: symmetric bands, no signed conformal, no feedback factors.
Run: venv/bin/python scripts/chronos_width_probe.py  (needs the `chronos` package; ~2 min)
"""

import os

import duckdb
import numpy as np
import pandas as pd
import torch
from chronos import BaseChronosPipeline

P = os.environ.get("PRICE_ARCHIVE", "../../cs2-oracle-data/price-archive") + "/"
files = [f"{P}prices-{y}.parquet" for y in range(2021, 2026)]
df = (
    duckdb.connect()
    .sql(
        f"select item_slug,day,median(mean_price) p from read_parquet({files!r}) where mean_price>0 and source is null group by 1,2"
    )
    .df()
)
df["day"] = pd.to_datetime(df["day"])
days = pd.date_range("2021-01-01", "2025-12-31")
T = len(days)
W = df.pivot(index="day", columns="item_slug", values="p").reindex(days)
W = W.loc[:, W.notna().mean() >= 0.9].interpolate(limit=5).ffill(limit=5).bfill(limit=5)
W = W.loc[:, W.notna().all()]
W = W.loc[:, np.abs(np.diff(np.log(W.values), axis=0)).max(axis=0) < 1.0]
print("items", W.shape, flush=True)
V = W.values
L = np.log(V)
pipe = BaseChronosPipeline.from_pretrained("amazon/chronos-bolt-small", device_map="cpu")
H = [7, 14]
CTX = 120
K = 320.0
WIN = 1460
start = int((pd.Timestamp("2025-03-01") - days[0]).days)
origins = list(range(start, T - max(H) - 1, 7))
print("origins", len(origins), flush=True)
rows = []
for o in origins:
    q, _ = pipe.predict_quantiles(
        torch.tensor(V[o - CTX + 1 : o + 1].T, dtype=torch.float32),
        prediction_length=max(H),
        quantile_levels=[0.1, 0.5, 0.9],
    )
    q = q.numpy()
    med = np.median(V[max(0, o - WIN) : o + 1], axis=0)
    tier = np.select([med >= 1000, med >= 100, med >= 20, med >= 5, med >= 1], [5, 4, 3, 2, 1], default=0)
    for h in H:
        lo_i = max(0, o - WIN)
        D = L[lo_i + h : o + 1] - L[lo_i : o + 1 - h]
        n = D.shape[0]
        raw = D.std(axis=0)
        pool = np.array([D[:, tier == t].std() if (tier == t).sum() > 1 else D.std() for t in range(6)])
        w = n / (n + K)
        csig = w * raw + (1 - w) * pool[tier]
        last = V[o]
        lo = np.log(np.maximum(q[:, h - 1, 0], 1e-6) / last)
        md = np.log(np.maximum(q[:, h - 1, 1], 1e-6) / last)
        hi = np.log(np.maximum(q[:, h - 1, 2], 1e-6) / last)
        y = L[o + h] - L[o]
        tv = np.std(np.diff(L[o - 60 : o + 1], axis=0), axis=0) * np.sqrt(h)
        fv = np.std(np.diff(L[o : o + h + 1], axis=0), axis=0) * np.sqrt(h)
        rows.append(
            pd.DataFrame(dict(o=o, h=h, y=y, lo=lo, md=md, hi=hi, csig=csig, tv=tv, fv=fv, rev=-(L[o] - L[o - h])))
        )
R = pd.concat(rows).replace([np.inf, -np.inf], np.nan).dropna()
R.to_pickle(os.environ.get("PROBE_OUT", "/tmp/chronos_probe_R.pkl"))


def isc(y, l, u, a=0.2):
    return (u - l) + (2 / a) * np.maximum(l - y, 0) + (2 / a) * np.maximum(y - u, 0)


mid = np.median(origins)


def cw(x):
    return np.maximum((x.hi - x.lo) / 2, 1e-6)


for h in H:
    d = R[R.h == h]
    cal = d[d.o < mid]
    ev = d[d.o >= mid + h]
    W_ = {"served-style clim (4yr)": lambda x: x.csig, "chronos": cw, "blend": lambda x: np.sqrt(cw(x) * x.csig)}
    print(f"\n===== h={h}  cal n={len(cal)} eval n={len(ev)} =====")
    print("A) level-matched to 80% on eval:")
    base = None
    for nm, f in W_.items():
        w = f(ev)
        k = np.quantile(np.abs(ev.y) / w, 0.8)
        s = isc(ev.y, -k * w, k * w).mean()
        base = s if base is None else base
        print(f"   {nm:26s} medwidth={(2 * k * w).median():.3f} score={s:.4f} ({s / base - 1:+.1%})")
    print("B) realistic: calibrate on cal half, score on eval; coverage by forward-volatility regime (fv/tv terciles):")
    ev = ev.assign(ratio=ev.fv / np.maximum(ev.tv, 1e-6))
    ev["reg"] = pd.qcut(ev.ratio, 3, labels=["calming", "normal", "vol-spike"])
    base = None
    for nm, f in W_.items():
        k = np.quantile(np.abs(cal.y) / f(cal), 0.8)
        w = f(ev)
        l, u = -k * w, k * w
        cov = (ev.y >= l) & (ev.y <= u)
        s = isc(ev.y, l, u).mean()
        base = s if base is None else base
        by = cov.groupby(ev.reg, observed=True).mean()
        print(
            f"   {nm:26s} cov={cov.mean():.3f} score={s:.4f} ({s / base - 1:+.1%}) | cov calming={by['calming']:.2f} normal={by['normal']:.2f} spike={by['vol-spike']:.2f}"
        )
    wins = 0
    tot = 0
    for _o, g in ev.groupby("o"):
        r = {}
        for nm in ("served-style clim (4yr)", "chronos"):
            w = W_[nm](g)
            k = np.quantile(np.abs(g.y) / w, 0.8)
            r[nm] = isc(g.y, -k * w, k * w).mean()
        wins += r["chronos"] < r["served-style clim (4yr)"]
        tot += 1
    print(f"   chronos beats clim in {wins}/{tot} origins (level-matched per origin)")
