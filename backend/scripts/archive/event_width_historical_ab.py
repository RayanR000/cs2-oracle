"""Do release-timing features improve a learned band width? Walk-forward on the 2016-2025 Steam archive.

Exploratory (not preregistered), run 2026-12-10. Three LightGBM q10/q90 arms on z = log(P[t+h]/anchor) / hw,
anchor = median of the last 3 observations, hw = 1.2816 * vol20 * sqrt(h):
C base features; E base + days-since case / collection / capsule release; P = E with the event vectors
permuted across dates. M is a per-tier multiplier. Fit <= 2022, calibrate 2023H1, test 2023-07-15..2025-12.
See docs/changelog/2026-12-10-release-features-do-not-improve-width.md.

    venv/bin/python -m scripts.archive.event_width_historical_ab --archive-dir <cs2-oracle-data>/price-archive
"""
# ruff: noqa: B023, UP031  (loop closures are called inside their own iteration; one-off script)

import argparse
import sys
import warnings

import duckdb
import lightgbm as lgb
import numpy as np
import pandas as pd

warnings.filterwarnings("ignore")
_ap = argparse.ArgumentParser()
_ap.add_argument("--archive-dir", required=True)
A = _ap.parse_args().archive_dir.rstrip("/") + "/"
con = duckdb.connect()
df = (
    con.execute(f"""select item_slug s, day d, mean_price p, volume v from read_parquet('{A}prices-20*.parquet')
 where source is null and mean_price>0 and day>='2015-06-01'""")
    .df()
    .drop_duplicates(["s", "d"])
)


def piv(c):
    x = df.pivot(index="d", columns="s", values=c)
    x.index = pd.to_datetime(x.index)
    return x.sort_index().asfreq("D")


P = piv("p")
V = piv("v")
liq = (V.rolling(30, min_periods=10).mean() >= 5) & (P >= 1)
good = liq.mean().sort_values(ascending=False)
items = good.index[:900]
P = P[items]
liq = liq[items]
L = np.log(P)
anc = np.log(P.rolling(3, min_periods=2).median())
r1 = L.diff()
vol20 = r1.rolling(20, min_periods=10).std()
vol60 = r1.rolling(60, min_periods=30).std()
abs7 = (anc - anc.shift(7)).abs()
cal = pd.read_parquet(A + "event-calendar.parquet")
cal["day"] = pd.to_datetime(cal["day"])
cal = cal.set_index("day").reindex(P.index)
ev = {
    "d_case": "days_since_crate_case_first_sale",
    "d_coll": "days_since_collection_release",
    "d_caps": "days_since_crate_capsule_first_sale",
}
E = {k: cal[v].astype(float).clip(upper=90).fillna(90) for k, v in ev.items()}
post = (E["d_case"] <= 30) | (E["d_coll"] <= 30)
dates = P.index[(P.index >= "2016-06-01") & (P.index <= "2025-12-01")][::3]


def tier(a):
    return np.digitize(a, [2, 5, 10, 25, 100])


def build(h):
    y = L.shift(-h) - anc
    frames = []
    for d in dates:
        m = liq.loc[d] & y.loc[d].notna() & vol20.loc[d].notna() & vol60.loc[d].notna() & anc.loc[d].notna()
        idx = m[m].index
        if len(idx) == 0:
            continue
        a = np.exp(anc.loc[d, idx]).values
        f = pd.DataFrame(
            {
                "date": d,
                "item": idx,
                "y": y.loc[d, idx].values,
                "logA": anc.loc[d, idx].values,
                "tier": tier(a),
                "vol20": vol20.loc[d, idx].values,
                "vol60": vol60.loc[d, idx].values,
                "abs7": abs7.loc[d, idx].values,
            }
        )
        for k in E:
            f[k] = E[k].loc[d]
        f["post"] = post.loc[d]
        frames.append(f)
    f = pd.concat(frames, ignore_index=True)
    f["hw"] = 1.2816 * np.maximum(f.vol20, 1e-4) * np.sqrt(h)
    f["z"] = (f.y / f.hw).clip(-8, 8)
    f["lhw"] = np.log(f.hw)
    f["vr"] = np.log(np.maximum(f.vol20, 1e-4) / np.maximum(f.vol60, 1e-4))
    return f


BASE = ["logA", "tier", "lhw", "vr", "abs7"]
EV = ["d_case", "d_coll", "d_caps"]
P_ = dict(
    n_estimators=250,
    learning_rate=0.05,
    num_leaves=15,
    min_child_samples=500,
    subsample=0.8,
    subsample_freq=1,
    colsample_bytree=0.8,
    random_state=1,
    verbose=-1,
    n_jobs=4,
)


def fit(tr, feats):
    return {q: lgb.LGBMRegressor(objective="quantile", alpha=q, **P_).fit(tr[feats], tr.z) for q in (0.1, 0.9)}


def band(ms, d, feats):
    zl = ms[0.1].predict(d[feats])
    zh = ms[0.9].predict(d[feats])
    return np.minimum(zl, zh - 1e-3), np.maximum(zh, zl + 1e-3)


def wink(y, lo, hi, a=0.2):
    return (hi - lo) + (2 / a) * np.maximum(lo - y, 0) + (2 / a) * np.maximum(y - hi, 0)


rng = np.random.default_rng(0)
for h in (3, 7, 14):
    f = build(h)
    tr = f[(f.date <= "2022-12-31") & (f.date <= pd.Timestamp("2022-12-31") - pd.Timedelta(days=h))]
    ca = f[(f.date >= "2023-01-01") & (f.date <= "2023-06-30")]
    te = f[(f.date >= "2023-07-15")]
    # placebo: permute event vectors across dates in tr+ca
    ud = np.array(sorted(pd.concat([tr.date, ca.date]).unique()))
    pm = dict(zip(ud, ud[rng.permutation(len(ud))]))
    evd = f.drop_duplicates("date").set_index("date")[EV]

    def perm(d):
        o = d.copy()
        src = o.date.map(pm)
        for c in EV:
            o[c] = src.map(evd[c]).values
        return o

    arms = {"C": (BASE, tr, ca), "E": (BASE + EV, tr, ca), "P": (BASE + EV, perm(tr), perm(ca))}
    res = {}
    for n, (feats, t_, c_) in arms.items():
        ms = fit(t_, feats)
        zl, zh = band(ms, c_, feats)
        mid = (zl + zh) / 2
        half = np.maximum((zh - zl) / 2, 1e-3)
        k = np.quantile(np.abs(c_.z.values - mid) / half, 0.8)
        zl, zh = band(ms, te, feats)
        mid = (zl + zh) / 2
        half = np.maximum((zh - zl) / 2, 1e-3) * k
        lo, hi = (mid - half) * te.hw.values, (mid + half) * te.hw.values
        res[n] = (lo, hi)
    # multiplier baseline per tier
    mult = ca.assign(az=ca.z.abs()).groupby("tier").az.quantile(0.8)
    m = te.tier.map(mult).values
    res["M"] = (-m * te.hw.values, m * te.hw.values)
    y = te.y.values
    tbl = pd.DataFrame({"date": te.date.values, "post": te.post.values})
    for n, (lo, hi) in res.items():
        tbl[n + "_is"] = wink(y, lo, hi)
        tbl[n + "_hit"] = ((y >= lo) & (y <= hi)).astype(float)
    g = tbl.groupby("date").agg(["sum", "count"]) if False else None
    byd = tbl.groupby("date").sum(numeric_only=True)
    cnt = tbl.groupby("date").size()
    pn = tbl.groupby("date").post.sum()

    def stat(ix, mask=None):
        s = byd.iloc[ix].sum()
        n = cnt.iloc[ix].sum()
        out = {"cov_" + k: 100 * s[k + "_hit"] / n for k in "CEPM"}
        out.update({"E/C": s.E_is / s.C_is, "E/P": s.E_is / s.P_is, "C/M": s.C_is / s.M_is})
        return out

    nd = len(byd)
    pt = stat(np.arange(nd))
    bl = max(1, int(np.ceil(2 * h / 3)) * 3 // 3 + 4)
    nb = int(np.ceil(nd / bl))
    bs = []
    for _ in range(600):
        st = rng.integers(0, nd - bl + 1, nb)
        ix = np.concatenate([np.arange(s, s + bl) for s in st])[:nd]
        bs.append(stat(ix))
    bs = pd.DataFrame(bs)
    # post split
    pm_ = tbl.post.values

    def covpost(n, mask):
        return 100 * np.mean(tbl[n + "_hit"].values[mask])

    print(f"h={h} test rows={len(te):,} dates={nd} post-share={pm_.mean():.2f}")
    print(
        "  coverage  C %.1f E %.1f P %.1f mult %.1f | post: C %.1f E %.1f | non-post: C %.1f E %.1f"
        % (
            pt["cov_C"],
            pt["cov_E"],
            pt["cov_P"],
            pt["cov_M"],
            covpost("C", pm_),
            covpost("E", pm_),
            covpost("C", ~pm_),
            covpost("E", ~pm_),
        )
    )
    for k in ("E/C", "E/P", "C/M"):
        lo, hi = np.percentile(bs[k], [5, 95])
        print(f"  IS ratio {k}: {pt[k]:.3f}  90%CI [{lo:.3f},{hi:.3f}]")
    # by year ratio E/C
    t2 = tbl.assign(yr=pd.to_datetime(tbl.date).dt.year).groupby("yr")[["E_is", "C_is"]].sum()
    print("  E/C by year:", {int(i): round(r.E_is / r.C_is, 3) for i, r in t2.iterrows()})
    sys.stdout.flush()
