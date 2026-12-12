"""Exploratory (not preregistered, read-only): does market-level state predict the date-level coverage
miss of the served band, beyond the autoregressive baseline? Forecast dates 2026-08-20..2026-11-18 ONLY
(before the 11-19 quantile-width window opens, so no confirmatory outcome is touched).

Target  y_d(h)  = share of >=$1 rows whose actual price is inside the published [low, high] (dollar basis).
Baseline        = OLS on the mean of y over the last LAGN resolved dates (forecast date <= d - h).
Candidate       = baseline + ONE covariate computed from information <= d (no lookahead):
                  breadth3, breadth7 (share of items with |return| beyond a threshold), disp7 (MAD of the
                  cross-section), absmkt7 (|median 7-obs return|), mkt7 (signed), supply_gap (median
                  |log(median 4-market ask / price)|).
Score   leave-block-out CV (blocks of BLOCK dates, an h-date embargo each side), SSE vs baseline.
"""

import sys
from datetime import date

import duckdb
import numpy as np
import pandas as pd

sys.path.insert(0, ".")
from db import ops_store
from db.archive import prices_relation
from models.item_parser import archive_universe_sql_filter

ARCH = sys.argv[1]
START, END = date(2026, 8, 20), date(2026, 11, 18)
HORIZONS = (3, 7, 14)
LAGN = 5
BLOCK = 10

# ---- date-level coverage ------------------------------------------------------------------------
read = ops_store.reader(("forecast_outcomes", "items"), root=f"{ARCH}/ops")
cov = {}
for h in HORIZONS:
    rows = read(
        "SELECT o.forecast_date, o.predicted_price_low lo, o.predicted_price_high hi, o.actual_price a "
        f"FROM forecast_outcomes o WHERE o.horizon_days = {h} AND o.actual_price IS NOT NULL "
        "AND o.base_price >= 1 AND o.predicted_price_low IS NOT NULL"
    )
    d = pd.DataFrame(rows, columns=["date", "lo", "hi", "a"])
    d["date"] = pd.to_datetime(d["date"]).dt.date
    d = d[(d.date >= START) & (d.date <= END)]
    d["inb"] = ((d.a >= d.lo) & (d.a <= d.hi)).astype(float)
    cov[h] = d.groupby("date")["inb"].agg(["mean", "count"])
    print(
        f"h={h}: {len(cov[h])} dates, mean coverage {cov[h]['mean'].mean():.3f}, rows/date {cov[h]['count'].median():.0f}"
    )

# ---- market-state covariates --------------------------------------------------------------------
con = duckdb.connect()
SPOT = ",".join(
    f"'aggregator_{x}'" for x in ("csgotrader", "buff163", "csfloat", "csmoney", "youpin", "skinport", "sync")
)
rel = prices_relation(con, ARCH, columns=["item_slug", "day", "source", "mean_price"])
px = con.sql(
    f"select item_slug slug, day, median(mean_price) p from {rel} where source in ({SPOT}) and mean_price>=1 "
    f"and day >= DATE '2026-07-01' and day <= DATE '2026-11-18' and {archive_universe_sql_filter()} group by 1,2 order by 1,2"
).df()
px["day"] = pd.to_datetime(px["day"]).dt.date
g = px.groupby("slug")["p"]
px["r3"], px["r7"] = px["p"] / g.shift(3) - 1, px["p"] / g.shift(7) - 1
cv = pd.DataFrame(index=sorted(px.day.unique()))
cv["breadth3"] = px.groupby("day")["r3"].apply(lambda s: (s.abs() > 0.05).mean())
cv["breadth7"] = px.groupby("day")["r7"].apply(lambda s: (s.abs() > 0.10).mean())
cv["disp7"] = px.groupby("day")["r7"].apply(lambda s: (s - s.median()).abs().median())
cv["mkt7"] = px.groupby("day")["r7"].median()
cv["absmkt7"] = cv["mkt7"].abs()
sup = con.sql(
    "select item_slug as slug, snapshot_day as day, median(min_ask) as ask, count(*) as n "
    f"from read_parquet('{ARCH}/supply-2026-*.parquet', union_by_name=true) "
    "where source in ('skinport','market_csgo','waxpeer','lis_skins') and min_ask>0 "
    "and snapshot_day >= DATE '2026-08-01' and snapshot_day <= DATE '2026-11-18' group by 1,2"
).df()
sup["day"] = pd.to_datetime(sup["day"]).dt.date
m = sup[sup.n >= 2].merge(px[["slug", "day", "p"]], on=["slug", "day"])
m["ag"] = np.log(m["ask"] / m["p"]).abs()
cv["supply_gap"] = m.groupby("day")["ag"].median()
COVS = ["breadth3", "breadth7", "disp7", "absmkt7", "mkt7", "supply_gap"]
print("\ncovariate coverage (dates with value):", {c: int(cv[c].notna().sum()) for c in COVS})


# ---- leave-block-out CV -------------------------------------------------------------------------
def ols_fit(X, y):
    return np.linalg.lstsq(np.c_[np.ones(len(X)), X], y, rcond=None)[0]


def ols_pred(b, X):
    return np.c_[np.ones(len(X)), X] @ b


def cv_sse(dates, y, Xb, Xc, h):
    """SSE of baseline Xb and baseline+Xc under leave-block-out, plus per-block SSE for both."""
    n = len(dates)
    per = []
    for s in range(0, n, BLOCK):
        te = np.arange(s, min(n, s + BLOCK))
        tr = np.array([i for i in range(n) if i < te[0] - h or i > te[-1] + h])
        if len(tr) < 25:
            continue
        mu, sd = Xc[tr].mean(0), Xc[tr].std(0) + 1e-12
        bb = ols_fit(Xb[tr], y[tr])
        bc = ols_fit(np.c_[Xb[tr], (Xc[tr] - mu) / sd], y[tr])
        eb = ((y[te] - ols_pred(bb, Xb[te])) ** 2).sum()
        ec = ((y[te] - ols_pred(bc, np.c_[Xb[te], (Xc[te] - mu) / sd])) ** 2).sum()
        per.append((eb, ec))
    per = np.array(per)
    return per[:, 0].sum(), per[:, 1].sum(), int((per[:, 1] < per[:, 0]).sum()), len(per)


print("\nh | covariate | dates | SSE gain vs AR baseline | SSE gain vs constant-mean | AR baseline block-CV R2")
for h in HORIZONS:
    c = cov[h]
    dates = sorted(c.index)
    y = c["mean"].reindex(dates).to_numpy()
    # baseline regressor: mean coverage over the last LAGN resolved dates (forecast date <= d - h)
    ar = []
    for d in dates:
        past = [x for x in dates if (d - x).days >= h][-LAGN:]
        ar.append(c["mean"][past].mean() if len(past) == LAGN else np.nan)
    ar = np.array(ar)
    for cname in COVS:
        xc = cv[cname].reindex(dates).to_numpy()
        ok = ~np.isnan(ar) & ~np.isnan(xc) & ~np.isnan(y)
        dd = [d for d, k in zip(dates, ok) if k]
        if len(dd) < 40:
            print(f"{h:2d} | {cname:10s} | {len(dd)} | too few dates")
            continue
        sb, sc_, nb, nt = cv_sse(dd, y[ok], ar[ok].reshape(-1, 1), xc[ok].reshape(-1, 1), h)
        r2 = 1 - sb / ((y[ok] - y[ok].mean()) ** 2).sum()
        k0, kc, kb, kt = cv_sse(
            dd, y[ok], np.empty((ok.sum(), 0)), xc[ok].reshape(-1, 1), h
        )  # constant vs constant+cov
        print(
            f"{h:2d} | {cname:10s} | {len(dd):3d} | vs AR {100 * (1 - sc_ / sb):+6.1f}% ({nb}/{nt}) | "
            f"vs CONSTANT {100 * (1 - kc / k0):+6.1f}% ({kb}/{kt}) | AR-baseline R2 {r2:+.2f}"
        )
