"""Diagnostics on the fine-tuned Chronos test rows: is the h=30 skill one market-wide call?

Usage: python ft_diag.py ft_rows.pkl
1. Market-wide vs cross-sectional: per forecast date, mean of the centre and mean of the realised
   return. If the centre's date-mean tracks the realised date-mean, it is a market call.
2. Skill with the date-mean removed from BOTH centre and actual (cross-sectional skill vs 0).
3. Skill with a block bootstrap over dates (block = min(h, n_dates)); at h=30 with 25 dates this is a
   single block, i.e. one independent episode, and the interval says so.
4. A constant-centre baseline: the best single constant per horizon fitted on the test itself
   (an optimistic ceiling for "always predict the market drift").
"""

import sys

import numpy as np
import pandas as pd

rng = np.random.default_rng(7)
df = pd.read_pickle(sys.argv[1])


def mae(r, c):
    return float(np.mean(np.abs(r - c)))


def skill(r, c):
    return 1 - mae(r, c) / mae(r, 0 * r)


def block_boot(g, col, h, n=2000, demean=False):
    dates = sorted(g.forecast_date.unique())
    by = {d: s for d, s in g.groupby("forecast_date")}
    b = max(1, min(h, len(dates)))
    starts = len(dates) - b + 1
    out = []
    for _ in range(n):
        picks = []
        while len(picks) < len(dates):
            s0 = int(rng.integers(0, starts))
            picks.extend(range(s0, s0 + b))
        s = pd.concat([by[dates[i]] for i in picks[: len(dates)]])
        r, c = s.r_actual.to_numpy(), s[col].to_numpy()
        out.append(skill(r, c))
    return np.percentile(out, [5, 95])


print("h | corr(date-mean centre, date-mean actual) | mean centre / mean actual (pp) | share centre>0")
for h in (3, 7, 14, 30):
    g = df[df.horizon_days == h]
    dm = g.groupby("forecast_date")[["r_ft", "r_actual"]].mean()
    print(
        f"{h:2d} | {dm.r_ft.corr(dm.r_actual):+.2f} | {100 * dm.r_ft.mean():+.2f} / {100 * dm.r_actual.mean():+.2f} "
        f"| {(g.r_ft > 0).mean():.2f}"
    )

print(
    "\nh | skill raw | block-boot 90% CI (block=min(h,dates)) | cross-sectional skill (date-mean removed from both) | zs cross-sec"
)
for h in (3, 7, 14, 30):
    g = df[df.horizon_days == h].copy()
    raw = skill(g.r_actual.to_numpy(), g.r_ft.to_numpy())
    lo, hi = block_boot(g, "r_ft", h)
    for c in ("r_ft", "r_zs", "r_actual"):
        g[c + "_dm"] = g[c] - g.groupby("forecast_date")[c].transform("mean")
    cs = skill(g.r_actual_dm.to_numpy(), g.r_ft_dm.to_numpy())
    cz = skill(g.r_actual_dm.to_numpy(), g.r_zs_dm.to_numpy())
    print(f"{h:2d} | {raw:+.3f} | [{lo:+.3f},{hi:+.3f}] | {cs:+.3f} | {cz:+.3f}")

print("\nh | best constant centre (fitted on test, ceiling) skill | its value (pp)")
for h in (3, 7, 14, 30):
    g = df[df.horizon_days == h]
    r = g.r_actual.to_numpy()
    c = float(np.median(r))
    print(f"{h:2d} | {skill(r, np.full_like(r, c)):+.3f} | {100 * c:+.2f}")
