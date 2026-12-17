import sys

sys.path.insert(0, ".")
import duckdb
import numpy as np
import pandas as pd
import torch
from backtest.scoring import price_tier
from chronos import BaseChronosPipeline

S = "/private/tmp/claude-501/s/203571982767/scratchpad/"
A = 0.2
CTX = 256
o = duckdb.sql(
    f"select item_slug,forecast_date,horizon_days H,coalesce(base_price,current_price) base,predicted_price_low slo,predicted_price_high shi,actual_price y from '{S}ops/forecast_outcomes/2026-*.parquet' where actual_price is not null and coalesce(base_price,current_price)>=1 and item_slug is not null"
).df()
o["forecast_date"] = pd.to_datetime(o.forecast_date)


def isc(lo, hi, y, l):
    return ((hi - lo) + (2 / A) * np.maximum(lo - y, 0) + (2 / A) * np.maximum(y - hi, 0)) / l


o["scov"] = (o.y >= o.slo) & (o.y <= o.shi)
o["sis"] = isc(o.slo, o.shi, o.y, o.base)
o["tier"] = o.base.map(price_tier)
# 1) served coverage baseline by tier / period (pre-#185 band)
o["per"] = np.where(o.forecast_date < "2026-12-06", "pre-12-06", "12-06+")
print(o.groupby(["H", "per", "tier"]).scov.mean().unstack("tier").round(3).to_string())
# 2) chronos on same rows (weekly forecast dates, sample)
P1 = "/Users/rayanrane/personal-projects/cs2-analyzer/cs2-oracle-data/price-archive/prices-202[56]-*.parquet"
files = [
    f for f in __import__("glob").glob(P1) if not any(f.endswith(f"2026-{m}.parquet") for m in ("09", "10", "11", "12"))
] + __import__("glob").glob(S + "prices/*.parquet")
fl = "['" + "','".join(files) + "']"
df = duckdb.sql(
    f"select item_slug,day,median(mean_price) p from read_parquet({fl}) where source<>'aggregator_sync' and mean_price>0 group by 1,2"
).df()
df["day"] = pd.to_datetime(df.day)
piv = df.pivot(index="day", columns="item_slug", values="p").asfreq("D").ffill(limit=3)
print(piv.index.max())
pipe = BaseChronosPipeline.from_pretrained("amazon/chronos-bolt-small", device_map="cpu", dtype=torch.float32)
rng = np.random.default_rng(0)
fds = sorted(o.forecast_date.unique())
fds = [d for d in fds if (d - pd.Timestamp("2026-08-03")).days % 7 == 0 and d in piv.index]
rows = []
for fd in fds:
    sub = o[o.forecast_date == fd]
    for H, g in sub.groupby("H"):
        g = g[g.item_slug.isin(piv.columns)]
        if len(g) > 300:
            g = g.sample(300, random_state=0)
        win = piv.loc[fd - pd.Timedelta(days=CTX - 1) : fd]
        keep = []
        ctx = []
        for r in g.itertuples():
            s = win[r.item_slug]
            if s.notna().sum() < 200:
                continue
            ctx.append(torch.tensor(s.ffill().bfill().values, dtype=torch.float32))
            keep.append(r)
        if not ctx:
            continue
        q, _ = pipe.predict_quantiles(ctx, prediction_length=int(H), quantile_levels=[0.1, 0.9])
        for i, r in enumerate(keep):
            l = win[r.item_slug].ffill().iloc[-1]
            sc = r.base / l  # rescale to served base
            rows.append(
                (
                    r.item_slug,
                    fd,
                    H,
                    r.base,
                    r.y,
                    r.slo,
                    r.shi,
                    q[i, H - 1, 0].item() * sc,
                    q[i, H - 1, 1].item() * sc,
                    r.tier,
                )
            )
d = pd.DataFrame(rows, columns=["it", "fd", "H", "base", "y", "slo", "shi", "clo", "chi", "tier"])
d["scov"] = (d.y >= d.slo) & (d.y <= d.shi)
d["ccov"] = (d.y >= d.clo) & (d.y <= d.chi)
d["sis"] = isc(d.slo, d.shi, d.y, d.base)
d["cis"] = isc(d.clo, d.chi, d.y, d.base)
d.to_parquet(S + "chronos_vs_served.parquet")
b = np.random.default_rng(1)
print("\nCHRONOS vs SERVED (same rows)")
for H, g in d.groupby("H"):
    p = g.groupby("fd")[["scov", "ccov", "sis", "cis"]].mean()
    rt = p.cis / p.sis
    bs = [rt.iloc[b.integers(0, len(rt), len(rt))].mean() for _ in range(2000)]
    late = p.index >= pd.Timestamp("2026-11-01")
    print(
        f"h={H} dates={len(p)} rows={len(g)} cov served/chronos {p.scov.mean():.3f}/{p.ccov.mean():.3f} IS ratio C/S {rt.mean():.3f} CI[{np.percentile(bs, 5):.3f},{np.percentile(bs, 95):.3f}] wins {int((rt < 1).sum())}/{len(rt)} | Aug-Oct {rt[~late].mean():.3f} Nov+ {rt[late].mean():.3f}"
    )
