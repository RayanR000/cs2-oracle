"""Zero-shot Chronos-Bolt vs last price vs served GBM centre. One-off, capped, read-only.

Usage: python scripts/archive/chronos_zeroshot.py <data-repo>/price-archive   (needs `pip install chronos-forecasting`)
Not preregistered: exploratory, capped at 30 min wall clock. See docs/changelog/2026-12-07-chronos-zeroshot-null.md.

r_hat_chronos = median_forecast[h-1] / last_context_value - 1, applied as the centre on the
served row's own anchor (same r_actual as centre_vs_lastprice). Skill = 1 - MAE_model/MAE_naive,
relative error, paired per row, 90% CI from a date bootstrap.
"""

import sys
import time
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
import torch

T0 = time.time()
WALL = 30 * 60
S = Path(sys.argv[1])
N_ITEMS, N_DATES, CTX = 500, 25, 256
HORIZONS = (3, 7, 14, 30)
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import centre_vs_lastprice as cv  # noqa: E402
from backtest.scoring import price_tier  # noqa: E402

df = cv._load(S)
df = df[df["horizon_days"].isin(HORIZONS)]
dates_by_h = {h: sorted(df[df.horizon_days == h]["forecast_date"].unique())[-N_DATES:] for h in HORIZONS}
print({h: (len(d), str(d[0]), str(d[-1])) for h, d in dates_by_h.items()})
keep = pd.concat([df[(df.horizon_days == h) & df.forecast_date.isin(dates_by_h[h])] for h in HORIZONS])

con = duckdb.connect()
items = con.sql(f"select id, item_id as slug from '{S}/ops/items.parquet'").df()
keep = keep.merge(items, left_on="item_id", right_on="id", how="inner", suffixes=("", "_i"))
# stratified item sample across tiers
keep["tier"] = keep["base_price"].map(price_tier)
slugs = keep.drop_duplicates("slug")[["slug", "tier"]]
rng = np.random.default_rng(42)
per = max(1, N_ITEMS // slugs["tier"].nunique())
pick = pd.concat([g.sample(min(len(g), per), random_state=42) for _, g in slugs.groupby("tier")])["slug"]
keep = keep[keep["slug"].isin(set(pick))].copy()
print(
    "items", keep.slug.nunique(), "rows", len(keep), "tiers", keep.drop_duplicates("slug").tier.value_counts().to_dict()
)

# daily series from aggregator_sync (the primary source), dedup to last per day
files = [*sorted(S.glob("prices-2026-*.parquet")), S / "prices-2025.parquet", S / "prices-2025-12.parquet"]
flist = ",".join(f"'{f}'" for f in files if f.exists())
sl = ",".join("'" + s.replace("'", "''") + "'" for s in keep.slug.unique())
px = con.sql(
    f"select item_slug, day, avg(mean_price) as p from read_parquet([{flist}]) "
    f"where source='aggregator_sync' and mean_price>0 and item_slug in ({sl}) group by 1,2 order by 1,2"
).df()
px["day"] = pd.to_datetime(px["day"]).dt.date
series = {k: g.set_index("day")["p"] for k, g in px.groupby("item_slug")}
print("series", len(series), "load s", round(time.time() - T0))

from chronos import BaseChronosPipeline  # noqa: E402

dev = "mps" if torch.backends.mps.is_available() else "cpu"
pipe = BaseChronosPipeline.from_pretrained("amazon/chronos-bolt-small", device_map=dev, torch_dtype=torch.float32)

keys = keep[["slug", "forecast_date"]].drop_duplicates()
ctxs, kk = [], []
for slug, d in keys.itertuples(index=False):
    s = series.get(slug)
    if s is None:
        continue
    s = s[s.index <= d].iloc[-CTX:]
    if len(s) < 30:
        continue
    ctxs.append(torch.tensor(s.to_numpy(), dtype=torch.float32))
    kk.append((slug, d, float(s.iloc[-1])))
print("contexts", len(ctxs), "of", len(keys))
preds = {}
B = 128
for i in range(0, len(ctxs), B):
    if time.time() - T0 > WALL:
        print("WALL LIMIT hit at", i)
        break
    q, mean = pipe.predict_quantiles(ctxs[i : i + B], prediction_length=30, quantile_levels=[0.5])
    med = q[:, :, 0].numpy()
    for j, (slug, d, last) in enumerate(kk[i : i + B]):
        preds[(slug, d)] = (med[j], last)
print("inference done", round(time.time() - T0), "s")


def rh(row):
    p = preds.get((row.slug, row.forecast_date))
    return np.nan if p is None else p[0][int(row.horizon_days) - 1] / p[1] - 1.0


keep["r_chr"] = [rh(r) for r in keep.itertuples()]
keep = keep.dropna(subset=["r_chr"])


def mae(r, c):
    return float(np.mean(np.abs(r - c)))


def boot(g, col, n=1000):
    ds = g.forecast_date.unique()
    by = {d: s for d, s in g.groupby("forecast_date")}
    out = []
    for _ in range(n):
        s = pd.concat([by[d] for d in rng.choice(ds, len(ds))])
        r = s.r_actual.to_numpy()
        out.append(1 - mae(r, s[col].to_numpy()) / mae(r, 0 * r))
    return np.percentile(out, [5, 95])


print("\nh  rows dates  skill_chronos [90% CI]      skill_gbm [90% CI]")
for h in HORIZONS:
    g = keep[keep.horizon_days == h]
    if len(g) == 0:
        continue
    r = g.r_actual.to_numpy()
    n0 = mae(r, 0 * r)
    sc, sg = 1 - mae(r, g.r_chr.to_numpy()) / n0, 1 - mae(r, g.r_hat.to_numpy()) / n0
    lc, hc = boot(g, "r_chr")
    lg, hg = boot(g, "r_hat")
    print(
        f"{h:<2} {len(g):5} {g.forecast_date.nunique():3}  {sc:+.3f} [{lc:+.3f},{hc:+.3f}]   {sg:+.3f} [{lg:+.3f},{hg:+.3f}]"
    )
print("total s", round(time.time() - T0))

print("\n-- diagnostic: |centre| median / p90, and last-ctx vs 7d median")
for h in HORIZONS:
    g = keep[keep.horizon_days == h]
    print(
        h,
        "chr",
        np.round(np.percentile(np.abs(g.r_chr), [50, 90]), 4),
        "gbm",
        np.round(np.percentile(np.abs(g.r_hat), [50, 90]), 4),
        "actual",
        np.round(np.percentile(np.abs(g.r_actual), [50, 90]), 4),
    )
dev_ = []
for (slug, d), (_m, last) in list(preds.items())[:3000]:
    s = series[slug]
    s = s[s.index <= d].iloc[-7:]
    dev_.append(abs(last / s.median() - 1))
print("last vs 7d median dev p50/p90", np.round(np.percentile(dev_, [50, 90]), 4))
