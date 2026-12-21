#!/usr/bin/env python3
"""Forward read for docs/research/2026-12-20-tier-windowed-conformal-h3-forward-preregistration.md.

Read the prereg first. One run on the first 20 scoreable h=3 dates >= 2026-12-18. Never writes.

    venv/bin/python -m scripts.tier_windowed_conformal_h3_read --data-repo ../../cs2-oracle-data
"""

from __future__ import annotations

import argparse
import io
import subprocess

import numpy as np
import pandas as pd

WINDOW_START = pd.Timestamp("2026-12-18")
WINDOW_DATES = 20
WARMUP_MONTHS = ("2026-09", "2026-10", "2026-11", "2026-12")
TIERS = ("T1", "T2", "T3", "T4")


def load(repo: str, ref: str) -> pd.DataFrame:
    frames = []
    for m in WARMUP_MONTHS:
        raw = subprocess.run(
            ["git", "show", f"{ref}:price-archive/ops/forecast_outcomes/{m}.parquet"],
            cwd=repo,
            capture_output=True,
            check=True,
        ).stdout
        frames.append(pd.read_parquet(io.BytesIO(raw)))
    df = pd.concat(frames)
    df = df[
        (df.horizon_days == 3)
        & df.in_interval.notna()
        & (df.current_price >= 1)
        & (df.predicted_price_high > df.predicted_price_low)
    ].copy()
    df["fd"] = pd.to_datetime(df.forecast_date)
    df["td"] = pd.to_datetime(df.target_date)
    df["tier"] = pd.cut(df.current_price, [1, 5, 20, 100, 1e12], right=False, labels=TIERS)
    df["s"] = (df.actual_price - df.predicted_price_mid).abs() / (
        (df.predicted_price_high - df.predicted_price_low) / 2
    )
    return df


def per_date(df: pd.DataFrame, dates: list) -> pd.DataFrame:
    rows = []
    for tier in TIERS:
        d = df[df.tier == tier]
        for dt in dates:
            known = d[d.td < dt]
            kd = sorted(known.fd.unique())[-7:]
            cur = d[d.fd == dt]
            if len(kd) < 3 or cur.empty:
                continue
            m = max(float(np.quantile(known[known.fd.isin(kd)].s.values, 0.8)), 0.25)
            rows.append((dt, tier, len(cur), float((cur.s <= m).sum()), float(cur.in_interval.sum()), m))
    return pd.DataFrame(rows, columns=["fd", "tier", "n", "cand", "srv", "m"])


def gap(t: pd.DataFrame, col: str) -> float:
    g = t.groupby("tier", observed=True)[[col, "n"]].sum()
    return float(((g[col] / g.n * 100) - 80).abs().mean())


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-repo", required=True)
    ap.add_argument("--ref", default="origin/main")
    a = ap.parse_args()
    df = load(a.data_repo, a.ref)
    dates = [pd.Timestamp(x) for x in sorted(df.fd.unique()) if pd.Timestamp(x) >= WINDOW_START][:WINDOW_DATES]
    if len(dates) < WINDOW_DATES:
        print(f"REFUSED: {len(dates)} scoreable h=3 dates >= {WINDOW_START.date()}, need {WINDOW_DATES}.")
        return 0
    t = per_date(df, dates)
    print(f"window {dates[0].date()}..{dates[-1].date()}  dates={len(dates)}")
    for k in TIERS:
        x = t[t.tier == k]
        print(
            f"{k}: n={int(x.n.sum())} served={x.srv.sum() / x.n.sum() * 100:.1f}% cand={x.cand.sum() / x.n.sum() * 100:.1f}% median_m={x.m.median():.2f}"
        )
    gs, gc = gap(t, "srv"), gap(t, "cand")
    rng = np.random.default_rng(1)
    by = {d: t[t.fd == d] for d in dates}
    diffs = []
    for _ in range(2000):
        idx: list[int] = []
        while len(idx) < len(dates):
            s0 = int(rng.integers(0, len(dates)))
            idx += list(range(s0, min(s0 + 3, len(dates))))
        b = pd.concat([by[dates[i]] for i in idx[: len(dates)]])
        diffs.append(gap(b, "srv") - gap(b, "cand"))
    lo, hi = np.percentile(diffs, [5, 95])
    cov = {k: t[t.tier == k].cand.sum() / t[t.tier == k].n.sum() * 100 for k in TIERS}
    ok = gs - gc >= 1.5 and lo > 0 and min(cov.values()) >= 70 and all(t[t.tier == k].m.median() <= 1.5 for k in TIERS)
    print(f"mean|gap| served={gs:.1f} cand={gc:.1f} diff={gs - gc:.1f} 90%CI [{lo:.1f},{hi:.1f}]")
    print("VERDICT:", "PASS" if ok else "NOT PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
