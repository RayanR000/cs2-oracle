import duckdb
import numpy as np
import pandas as pd
import torch
from chronos import BaseChronosPipeline

CTX = 256
A = 0.2
P = "/Users/rayanrane/personal-projects/cs2-analyzer/cs2-oracle-data/price-archive/prices-202[5-6]-*.parquet"
df = duckdb.sql(
    f"select item_slug,day,median(mean_price) p from '{P}' where source<>'aggregator_sync' and mean_price>0 group by 1,2"
).df()
df["day"] = pd.to_datetime(df.day)
piv = df.pivot(index="day", columns="item_slug", values="p").asfreq("D").ffill(limit=3)
last = piv.index.max()
pipe = BaseChronosPipeline.from_pretrained("amazon/chronos-bolt-small", device_map="cpu", dtype=torch.float32)
rng = np.random.default_rng(0)
out = []
for H in (3, 7, 14, 30):
    origins = pd.date_range("2025-09-15", last - pd.Timedelta(days=H), freq="7D")
    rows = []
    for o in origins:
        win = piv.loc[o - pd.Timedelta(days=CTX - 1) : o]
        fut = piv.loc[o + pd.Timedelta(days=H)]
        elig = [c for c in piv.columns if win[c].notna().sum() >= 200 and win[c].iloc[-1] >= 1 and not np.isnan(fut[c])]
        if len(elig) > 400:
            elig = list(rng.choice(elig, 400, replace=False))
        ctxs = []
        meta = []
        for it in elig:
            s = win[it].ffill().bfill()
            h = s.values
            ctxs.append(torch.tensor(h, dtype=torch.float32))
            meta.append((it, h[-1], fut[it], h))
        q, _ = pipe.predict_quantiles(ctxs, prediction_length=H, quantile_levels=[0.1, 0.9])
        for i, (it, l, y, h) in enumerate(meta):
            r = (h[H:] / h[:-H] - 1)[-180:]
            rows.append(
                (
                    H,
                    o,
                    it,
                    l,
                    y,
                    q[i, H - 1, 0].item(),
                    q[i, H - 1, 1].item(),
                    l * (1 + np.quantile(r, 0.1)),
                    l * (1 + np.quantile(r, 0.9)),
                )
            )
    out += rows
d = pd.DataFrame(out, columns=["H", "o", "it", "l", "y", "clo", "chi", "nlo", "nhi"])


def sc(lo, hi, y, l):
    return ((hi - lo) + (2 / A) * np.maximum(lo - y, 0) + (2 / A) * np.maximum(y - hi, 0)) / l


for n, (lo, hi) in {"c": ("clo", "chi"), "n": ("nlo", "nhi")}.items():
    d[n + "cov"] = (d.y >= d[lo]) & (d.y <= d[hi])
    d[n + "is"] = sc(d[lo], d[hi], d.y, d.l)
    d[n + "w"] = (d[hi] - d[lo]) / d.l
d.to_parquet("/private/tmp/claude-501/s/203571982767/scratchpad/chronos_band2.parquet")
b = np.random.default_rng(1)
for H, g in d.groupby("H"):
    pd_ = g.groupby("o")[["ccov", "ncov", "cis", "nis", "cw", "nw"]].mean()
    ratio = pd_.cis / pd_.nis
    bs = [ratio.iloc[b.integers(0, len(ratio), len(ratio))].mean() for _ in range(2000)]
    # per-period
    half = pd_.index < pd.Timestamp("2026-03-01")
    print(
        f"h={H} dates={len(pd_)} rows={len(g)} cov C/N {pd_.ccov.mean():.3f}/{pd_.ncov.mean():.3f} width C/N {pd_.cw.mean():.3f}/{pd_.nw.mean():.3f} IS ratio {ratio.mean():.3f} CI[{np.percentile(bs, 5):.3f},{np.percentile(bs, 95):.3f}] wins {int((ratio < 1).sum())}/{len(ratio)} | early {ratio[half].mean():.3f} late {ratio[~half].mean():.3f}"
    )
