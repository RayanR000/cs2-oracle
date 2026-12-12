"""Fine-tuned Chronos-Bolt-small vs zero-shot vs last price vs served GBM centre. One-off, capped.

Usage: python scripts/archive/chronos_finetune.py <data-repo>/price-archive   (chronos-forecasting, torch MPS)
Not preregistered: exploratory, capped at 30 min wall clock. Follow-up to chronos_zeroshot.py
(docs/changelog/2026-12-07-chronos-zeroshot-null.md); same item sample, same panel, same scoring.

Split (no test row is ever used to choose anything):
  test   = the same last-25-scoreable-dates rows per horizon as the zero-shot run.
  cutoff = the earliest test forecast date over horizons. Training windows have their whole 30-step
           target at or before cutoff - VAL_DAYS - 1; validation windows have context END on or after
           cutoff - VAL_DAYS and target end before cutoff. Test contexts end at or after cutoff.
Epoch choice: the validation relative-MAE skill vs last price at h=7 (best epoch kept; epoch 0 is the
zero-shot weights, so "no fine-tune" is a candidate). Test is read once, at the end.
"""

import copy
import sys
import time
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
import torch

T0 = time.time()
WALL = 30 * 60
TRAIN_BUDGET = 14 * 60
S = Path(sys.argv[1])
N_ITEMS, N_DATES, CTX, PRED = 500, 25, 256, 30
HORIZONS = (3, 7, 14, 30)
VAL_DAYS = 16
STRIDE = 2
BATCH = 64
LR = 1e-5
MAX_EPOCHS = 4
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import centre_vs_lastprice as cv  # noqa: E402
from backtest.scoring import price_tier  # noqa: E402

torch.manual_seed(0)
rng = np.random.default_rng(42)

df = cv._load(S)
df = df[df["horizon_days"].isin(HORIZONS)]
dates_by_h = {h: sorted(df[df.horizon_days == h]["forecast_date"].unique())[-N_DATES:] for h in HORIZONS}
print({h: (len(d), str(d[0]), str(d[-1])) for h, d in dates_by_h.items()})
keep = pd.concat([df[(df.horizon_days == h) & df.forecast_date.isin(dates_by_h[h])] for h in HORIZONS])
cutoff = min(d[0] for d in dates_by_h.values())
print("cutoff (earliest test forecast date)", cutoff)

con = duckdb.connect()
items = con.sql(f"select id, item_id as slug from '{S}/ops/items.parquet'").df()
keep = keep.merge(items, left_on="item_id", right_on="id", how="inner", suffixes=("", "_i"))
keep["tier"] = keep["base_price"].map(price_tier)
slugs = keep.drop_duplicates("slug")[["slug", "tier"]]
per = max(1, N_ITEMS // slugs["tier"].nunique())
pick = pd.concat([g.sample(min(len(g), per), random_state=42) for _, g in slugs.groupby("tier")])["slug"]
keep = keep[keep["slug"].isin(set(pick))].copy()
print("items", keep.slug.nunique(), "rows", len(keep))

from db.archive import prices_relation  # noqa: E402
from models.item_parser import archive_universe_sql_filter  # noqa: E402

# Daily series = median across the 7 spot sources (aggregator_sync alone is exactly flat on 87% of
# consecutive days; this median on 38%, closer to the served base). Through the archive reader and
# the universe filter, per the archive-reads / item-universe rules.
SPOT = ",".join(
    f"'aggregator_{x}'" for x in ("csgotrader", "buff163", "csfloat", "csmoney", "youpin", "skinport", "sync")
)
rel = prices_relation(con, S, columns=["item_slug", "day", "source", "mean_price"])
sl = ",".join("'" + s.replace("'", "''") + "'" for s in keep.slug.unique())
px = con.sql(
    f"select item_slug, day, median(mean_price) as p from {rel} where source in ({SPOT}) and mean_price>0 "
    f"and day >= DATE '2026-01-01' and item_slug in ({sl}) and {archive_universe_sql_filter()} group by 1,2 order by 1,2"
).df()
px["day"] = pd.to_datetime(px["day"]).dt.date
series = {k: (g["day"].to_numpy(), g["p"].to_numpy(dtype=np.float32)) for k, g in px.groupby("item_slug")}
print("series", len(series), "load s", round(time.time() - T0))

from chronos import BaseChronosPipeline  # noqa: E402

dev = "mps" if torch.backends.mps.is_available() else "cpu"
pipe = BaseChronosPipeline.from_pretrained("amazon/chronos-bolt-small", device_map=dev, torch_dtype=torch.float32)
model = pipe.model
val_start = cutoff - pd.Timedelta(days=VAL_DAYS).to_pytimedelta()
train_end = val_start - pd.Timedelta(days=1).to_pytimedelta()


def ctx_of(vals, t):
    c = vals[max(0, t - CTX + 1) : t + 1]
    return c


# --- windows: (slug, t) = index of the last context observation; target = next PRED observations ---
train_w, val_w = [], []
for slug, (days, vals) in series.items():
    n = len(vals)
    for t in range(29, n - PRED, STRIDE):  # >= 30 context points, full 30-step target
        if days[t + PRED] <= train_end:
            train_w.append((slug, t))
    for t in range(29, n - 7):  # val: h=7 only
        if days[t] >= val_start and days[t + 7] < cutoff:
            val_w.append((slug, t))
print("train windows", len(train_w), "val windows", len(val_w))


def batch_tensors(wins, with_target=True):
    ctx = torch.full((len(wins), CTX), float("nan"))
    tgt = torch.full((len(wins), PRED), float("nan"))
    for i, (slug, t) in enumerate(wins):
        vals = series[slug][1]
        c = torch.from_numpy(ctx_of(vals, t))
        ctx[i, CTX - len(c) :] = c
        if with_target:
            tgt[i] = torch.from_numpy(vals[t + 1 : t + 1 + PRED])
    return ctx, tgt


def predict_median(ctxs, B=128):
    model.eval()
    out = []
    with torch.no_grad():
        for i in range(0, len(ctxs), B):
            q, _ = pipe.predict_quantiles(ctxs[i : i + B], prediction_length=PRED, quantile_levels=[0.5])
            out.append(q[:, :, 0].numpy())
    return np.concatenate(out) if out else np.zeros((0, PRED))


def val_skill():
    """1 - MAE_model / MAE_lastprice on relative h=7 returns over the validation windows."""
    ws = val_w[:: max(1, len(val_w) // 4000)]
    ctxs = [torch.from_numpy(ctx_of(series[s][1], t)) for s, t in ws]
    med = predict_median(ctxs)[:, 6]
    last = np.array([series[s][1][t] for s, t in ws])
    act = np.array([series[s][1][t + 7] for s, t in ws])
    r, c = act / last - 1.0, med / last - 1.0
    den = np.abs(r).mean()
    return float("nan") if den == 0 else 1.0 - np.abs(r - c).mean() / den


# --- fine-tune ---
best = (val_skill(), 0, copy.deepcopy(model.state_dict()))
assert np.isfinite(best[0]), "val skill not finite: validation windows are all flat"
print(f"epoch 0 (zero-shot) val skill {best[0]:+.4f}  [{round(time.time() - T0)}s]")
zs_state = copy.deepcopy(model.state_dict())
opt = torch.optim.AdamW(model.parameters(), lr=LR, weight_decay=0.0)
done = False
for ep in range(1, MAX_EPOCHS + 1):
    model.train()
    perm = rng.permutation(len(train_w))
    losses = []
    for i in range(0, len(perm) - BATCH + 1, BATCH):
        if time.time() - T0 > TRAIN_BUDGET:
            print("TRAIN BUDGET hit mid-epoch", ep)
            done = True
            break
        ctx, tgt = batch_tensors([train_w[j] for j in perm[i : i + BATCH]])
        loss = model(context=ctx.to(dev), target=tgt.to(dev)).loss
        opt.zero_grad()
        loss.backward()
        torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
        opt.step()
        losses.append(float(loss.detach()))
        if len(losses) % 100 == 0:
            print(f"  ep{ep} step {len(losses)} loss {np.mean(losses[-100:]):.4f} [{round(time.time() - T0)}s]")
    sk = val_skill()
    print(f"epoch {ep}: train loss {np.mean(losses):.4f}, val skill {sk:+.4f}  [{round(time.time() - T0)}s]")
    if np.isfinite(sk) and sk > best[0]:
        best = (sk, ep, copy.deepcopy(model.state_dict()))
    if done:
        break
print("best epoch", best[1], f"val skill {best[0]:+.4f}")

# --- test: zero-shot and the best checkpoint on identical contexts ---
keys = keep[["slug", "forecast_date"]].drop_duplicates()
ctxs, kk = [], []
for slug, d in keys.itertuples(index=False):
    s = series.get(slug)
    if s is None:
        continue
    days, vals = s
    n = int(np.searchsorted(days, d, side="right"))  # observations with day <= d
    if n < 30:
        continue
    ctxs.append(torch.from_numpy(vals[max(0, n - CTX) : n]))
    kk.append((slug, d, float(vals[n - 1])))
print("test contexts", len(ctxs), "of", len(keys))
model.load_state_dict(zs_state)
med_zs = predict_median(ctxs)
model.load_state_dict(best[2])
med_ft = predict_median(ctxs)
idx = {k[:2]: i for i, k in enumerate(kk)}


def centre(med, row):
    i = idx.get((row.slug, row.forecast_date))
    return np.nan if i is None else med[i][int(row.horizon_days) - 1] / kk[i][2] - 1.0


keep["r_zs"] = [centre(med_zs, r) for r in keep.itertuples()]
keep["r_ft"] = [centre(med_ft, r) for r in keep.itertuples()]
keep = keep.dropna(subset=["r_zs", "r_ft"])
if len(sys.argv) > 2:
    keep.to_pickle(sys.argv[2])  # per-row test predictions, for the diagnostics


def mae(r, c):
    return float(np.mean(np.abs(r - c)))


def boot(g, fn, n=1000):
    ds = g.forecast_date.unique()
    by = {d: s for d, s in g.groupby("forecast_date")}
    out = []
    for _ in range(n):
        s = pd.concat([by[d] for d in rng.choice(ds, len(ds))])
        out.append(fn(s))
    return np.percentile(out, [5, 95])


def sk(col):
    return lambda s: (
        1 - mae(s.r_actual.to_numpy(), s[col].to_numpy()) / mae(s.r_actual.to_numpy(), 0 * s.r_actual.to_numpy())
    )


print("\nh  rows dates | skill: zero-shot | fine-tuned [90% CI] | served GBM [90% CI] | ft - zs [90% CI]")
for h in HORIZONS:
    g = keep[keep.horizon_days == h]
    if len(g) == 0:
        continue
    f_zs, f_ft, f_gb = sk("r_zs"), sk("r_ft"), sk("r_hat")

    def d_ft(s, f_ft=f_ft, f_zs=f_zs):
        return f_ft(s) - f_zs(s)

    lf, hf = boot(g, f_ft)
    lg, hg = boot(g, f_gb)
    ld, hd = boot(g, d_ft)
    print(
        f"{h:<2} {len(g):5} {g.forecast_date.nunique():3} | {f_zs(g):+.3f} | {f_ft(g):+.3f} [{lf:+.3f},{hf:+.3f}] | "
        f"{f_gb(g):+.3f} [{lg:+.3f},{hg:+.3f}] | {d_ft(g):+.3f} [{ld:+.3f},{hd:+.3f}]"
    )
print(
    "\n|centre| median / p90 (ft):",
    {h: np.round(np.percentile(np.abs(keep[keep.horizon_days == h].r_ft), [50, 90]), 4).tolist() for h in HORIZONS},
)
print("total s", round(time.time() - T0))
