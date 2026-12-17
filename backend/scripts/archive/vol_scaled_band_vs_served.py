import glob
import sys

sys.path.insert(0, ".")
import duckdb
import numpy as np
import pandas as pd
from backtest.scoring import price_tier

S = "/private/tmp/claude-501/s/203571982767/scratchpad/"
A = 0.2
o = duckdb.sql(
    f"select item_slug,forecast_date,horizon_days H,target_date,coalesce(base_price,current_price) base,predicted_price_low slo,predicted_price_high shi,actual_price y from '{S}ops/forecast_outcomes/2026-*.parquet' where actual_price is not null and coalesce(base_price,current_price)>=1 and item_slug is not null"
).df()
o["forecast_date"] = pd.to_datetime(o.forecast_date)
o["target_date"] = pd.to_datetime(o.target_date)
files = [
    f
    for f in glob.glob(
        "/Users/rayanrane/personal-projects/cs2-analyzer/cs2-oracle-data/price-archive/prices-202[56]-*.parquet"
    )
    if not any(f.endswith(f"2026-{m}.parquet") for m in ("09", "10", "11", "12"))
] + glob.glob(S + "prices/*.parquet")
fl = "['" + "','".join(files) + "']"
df = duckdb.sql(
    f"select item_slug,day,median(mean_price) p from read_parquet({fl}) where source<>'aggregator_sync' and mean_price>0 group by 1,2"
).df()
df["day"] = pd.to_datetime(df.day)
piv = df.pivot(index="day", columns="item_slug", values="p").asfreq("D").ffill(limit=3)
lr = np.log(piv).diff()
# EWMA vol, fast (0.94) and slow (0.985)
vf = np.sqrt((lr**2).ewm(alpha=0.06, min_periods=20, ignore_na=True).mean())
vs = np.sqrt((lr**2).ewm(alpha=0.015, min_periods=40, ignore_na=True).mean())


def lookup(v, items, days):
    idx = piv.index.get_indexer(days)
    col = piv.columns.get_indexer(items)
    ok = (idx >= 0) & (col >= 0)
    out = np.full(len(items), np.nan)
    out[ok] = v.values[idx[ok], col[ok]]
    return out


fds = sorted(o.forecast_date.unique())
fds = [d for d in fds if (d - pd.Timestamp("2026-08-03")).days % 2 == 0]
rng = np.random.default_rng(0)
smp = (
    o[o.forecast_date.isin(fds)]
    .groupby(["forecast_date", "H"], group_keys=False)
    .apply(lambda g: g.sample(min(len(g), 600), random_state=0))
    .copy()
)
smp["sf"] = lookup(vf, smp.item_slug.values, smp.forecast_date.values)
smp["ss"] = lookup(vs, smp.item_slug.values, smp.forecast_date.values)
smp["sig"] = np.sqrt(smp.sf * smp.ss)  # geometric blend of fast/slow
smp = smp[smp.sig.notna() & (smp.sig > 0)].copy()
smp["sig"] = smp.sig.clip(lower=0.003)
smp["z"] = (smp.y / smp.base - 1) / (smp.sig * np.sqrt(smp.H))
res = []
for (fd, H), g in smp.groupby(["forecast_date", "H"]):
    if fd < pd.Timestamp("2026-09-07"):
        continue
    pool = smp[(smp.H == H) & (smp.target_date <= fd) & (smp.forecast_date > fd - pd.Timedelta(days=28))]
    if len(pool) < 2000:
        continue
    qlo, qhi = pool.z.quantile(0.1), pool.z.quantile(0.9)
    g = g.copy()
    w = g.sig * np.sqrt(H)
    g["vlo"] = g.base * (1 + qlo * w)
    g["vhi"] = g.base * (1 + qhi * w)
    res.append(g)
d = pd.concat(res)


def isc(lo, hi, y, l):
    return ((hi - lo) + (2 / A) * np.maximum(lo - y, 0) + (2 / A) * np.maximum(y - hi, 0)) / l


d["scov"] = (d.y >= d.slo) & (d.y <= d.shi)
d["vcov"] = (d.y >= d.vlo) & (d.y <= d.vhi)
d["sis"] = isc(d.slo, d.shi, d.y, d.base)
d["vis"] = isc(d.vlo, d.vhi, d.y, d.base)
d["tier"] = d.base.map(price_tier)
d["per"] = np.where(d.forecast_date < "2026-12-06", "pre-12-06", "12-06+")
d.to_parquet(S + "volband.parquet")
b = np.random.default_rng(1)
print("rows", len(d))
for H, g in d.groupby("H"):
    p = g.groupby("forecast_date")[["scov", "vcov", "sis", "vis"]].mean()
    rt = p.vis / p.sis
    bs = [rt.iloc[b.integers(0, len(rt), len(rt))].mean() for _ in range(2000)]
    print(
        f"h={H} dates={len(p)} cov served/vol {p.scov.mean():.3f}/{p.vcov.mean():.3f} IS ratio V/S {rt.mean():.3f} CI[{np.percentile(bs, 5):.3f},{np.percentile(bs, 95):.3f}] wins {int((rt < 1).sum())}/{len(rt)}"
    )
print("\ncoverage by period/tier  (served | vol)")
for H, g in d[d.H.isin([3, 7])].groupby("H"):
    print("h", H)
    print(
        pd.concat(
            [
                g.groupby(["per", "tier"]).scov.mean().unstack().round(3),
                g.groupby(["per", "tier"]).vcov.mean().unstack().round(3),
            ],
            keys=["served", "vol"],
        ).to_string()
    )
print("\nIS ratio V/S by period")
print(
    d.groupby(["H", "per"])
    .apply(lambda g: (g.groupby("forecast_date").vis.mean() / g.groupby("forecast_date").sis.mean()).mean())
    .unstack()
    .round(3)
)
