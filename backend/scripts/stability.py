#!/usr/bin/env python3
"""Which items are likely to hold their price for 3 days: the rating, its public record and its one-shot test.

The rating is a within-day rank of the served h=3 `exceed_p`. Nothing here fits a model or changes a forecast.
Rule, bars and window: docs/research/2027-01-01-stability-rating-preregistration.md. Read it before the output.

    --seen     score forecast dates before WINDOW_START (already looked at, not evidence)
    --read     score the first WINDOW_DATES scored dates on or after WINDOW_START; refuses until they exist. One run.

Never writes.

    venv/bin/python -m scripts.stability --read --archive-dir DATA
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent.parent))

from backtest.scoring import excluded_forecast_date, price_tier

H = 3
LIMIT = 0.10
TIGHT = 0.05  # reported beside LIMIT, never part of the verdict
CALM, JUMPY = 0.20, 0.80
LABELS = ("stable", "typical", "jumpy")
RECORD_FROM = date(2026, 10, 1)
RECORD_DATES = 30

WINDOW_START = date(2027, 1, 2)
WINDOW_DATES = 20
MIN_SCORED = 0.8  # share of a date's rated items that need an outcome before the date counts as scored
VOL_DAYS, VOL_MIN = 30, 15
BLOCK, N_BOOT, SEED = 3, 2000, 20270101
BAR_RATE, BAR_GAP = 0.95, 0.03


def label(score: pd.Series, day: pd.Series) -> pd.Series:
    """The rating of each row from the share of its day's rows with a lower score, so ties share a label."""
    g = score.groupby(day)
    below = (g.rank(method="min") - 1) / g.transform("size")
    return pd.Series(np.select([below < CALM, below >= JUMPY], ["stable", "jumpy"], "typical"), index=score.index)


def rated(read: Callable[[str], list], start: date = RECORD_FROM) -> pd.DataFrame:
    """Every rated item from *start*: fd, item_id, px, label, tier, move (NaN until scored).
    Ranked on all of the day's items before outcomes are attached, as the site does on the night."""
    f = pd.DataFrame(
        read(
            "SELECT forecast_date, item_id, current_price, exceed_p FROM item_forecasts "
            f"WHERE horizon_days = {H} AND current_price >= 1 AND exceed_p IS NOT NULL "
            f"AND forecast_date >= '{start.isoformat()}'"
        ),
        columns=["fd", "item_id", "px", "score"],
    )
    o = pd.DataFrame(
        read(
            "SELECT forecast_date, item_id, actual_price FROM forecast_outcomes "
            f"WHERE horizon_days = {H} AND actual_price > 0 AND forecast_date >= '{start.isoformat()}'"
        ),
        columns=["fd", "item_id", "y"],
    )
    for d in (f, o):
        d["fd"] = [pd.Timestamp(v).date() for v in d["fd"]]
    f["label"] = label(f["score"], f["fd"])
    f["tier"] = [price_tier(float(p)) for p in f["px"]]
    f = f.merge(o.drop_duplicates(["fd", "item_id"]), on=["fd", "item_id"], how="left")
    f["move"] = f["y"].astype(float) / f["px"].astype(float) - 1
    return f.drop(columns="y")


def scored(r: pd.DataFrame) -> pd.DataFrame:
    """Rows with an outcome, on dates that are scoreable and at least MIN_SCORED finished; adds held."""
    if r.empty:
        return r.assign(held=[])
    done = r["move"].notna().groupby(r["fd"]).transform("mean") >= MIN_SCORED
    ok = {d: excluded_forecast_date(d) is None for d in r["fd"].unique()}
    s = r[done & r["fd"].map(ok) & r["move"].notna()]
    return s.assign(held=s["move"].abs() <= LIMIT)


def record(r: pd.DataFrame, n_dates: int = RECORD_DATES, min_rows: int = 200) -> dict | None:
    """The public record: how often each rating held, over the last *n_dates* scored dates and by week."""
    s = scored(r)
    if s.empty:
        return None
    dates = sorted(s["fd"].unique())[-n_dates:]
    w = s[s["fd"].isin(dates)]

    def rate(x: pd.DataFrame) -> float | None:
        return round(float(x["held"].mean()), 4) if len(x) >= min_rows else None

    def rates(x: pd.DataFrame) -> dict[str, float | None]:
        return {**{k: rate(x[x["label"] == k]) for k in LABELS}, "all": rate(x)}

    stable = w[w["label"] == "stable"]
    worst = stable.groupby("fd")["held"].mean()
    week = pd.Series([(d - timedelta(days=d.weekday())).isoformat() for d in s["fd"]], s.index)
    return {
        "horizon": H,
        "limit": LIMIT,
        "n_dates": len(dates),
        "start": dates[0].isoformat(),
        "end": dates[-1].isoformat(),
        "live_from": WINDOW_START.isoformat(),
        "rates": rates(w),
        "worst_day": {"date": worst.idxmin().isoformat(), "rate": round(float(worst.min()), 4)} if len(worst) else None,
        "by_tier": {str(t): rates(w[w["tier"] == t]) for t in (1, 2, 3, 4, 5)},
        "weekly": [{"week": k, **rates(g)} for k, g in s.groupby(week)],
    }


def past_vol(read: Callable[[str], list]) -> pd.DataFrame:
    """fd, item_id, vol: mean absolute daily log change of the h=3 base price over the VOL_DAYS before fd."""
    p = pd.DataFrame(
        read(
            f"SELECT forecast_date, item_id, current_price FROM item_forecasts WHERE horizon_days = {H} AND current_price > 0"
        ),
        columns=["fd", "item_id", "px"],
    )
    p["fd"] = pd.to_datetime(p["fd"])
    wide = p.pivot_table(index="fd", columns="item_id", values="px")
    wide = wide.reindex(pd.date_range(wide.index.min(), wide.index.max())).ffill(limit=3)
    vol = np.log(wide).diff().abs().rolling(VOL_DAYS, min_periods=VOL_MIN).mean()
    out = vol.rename_axis(index="fd").reset_index().melt(id_vars="fd", var_name="item_id", value_name="vol").dropna()
    out["fd"] = out["fd"].dt.date
    return out


def interval(v: np.ndarray) -> tuple[float, float, float]:
    """Mean over dates and its 90% moving-block bootstrap interval."""
    n = len(v)
    block = min(BLOCK, n)
    starts = np.random.default_rng(SEED).integers(0, n - block + 1, (N_BOOT, -(-n // block)))
    idx = (starts[:, :, None] + np.arange(block)).reshape(N_BOOT, -1)[:, :n]
    lo, hi = np.quantile(v[idx].mean(axis=1), [0.05, 0.95])
    return float(v.mean()), float(lo), float(hi)


def evaluate(s: pd.DataFrame, vol: pd.DataFrame) -> dict:
    """Every number of the read, from scored rows. Rates are means over dates."""

    def daily(x: pd.DataFrame, held: str = "held") -> pd.Series:
        return x.groupby("fd")[held].mean()

    s = s.assign(tight=s["move"].abs() <= TIGHT)
    stable, jumpy = s[s["label"] == "stable"], s[s["label"] == "jumpy"]
    both = s.merge(vol, on=["fd", "item_id"])
    both["by_score"], both["by_vol"] = label(both["score"], both["fd"]), label(both["vol"], both["fd"])
    a, b = daily(both[both["by_score"] == "stable"]), daily(both[both["by_vol"] == "stable"])
    gap = (daily(stable) - daily(s)).dropna()
    return {
        "n_dates": s["fd"].nunique(),
        "n_rows": len(s),
        "stable": interval(daily(stable).to_numpy()),
        "all": interval(daily(s).to_numpy()),
        "jumpy": interval(daily(jumpy).to_numpy()),
        "gap": interval(gap.to_numpy()),
        "vs_vol": interval((a - b).dropna().to_numpy()),
        "vol_stable": float(b.mean()),
        "stable_tight": float(daily(stable, "tight").mean()),
        "all_tight": float(daily(s, "tight").mean()),
        "stable_moved": float(stable.loc[stable["move"].abs() > 1e-9, "held"].mean()),
        "worst_day": float(daily(stable).min()),
        "tiers": {t: (float(g["held"].mean()), len(g)) for t, g in stable.groupby("tier")},
    }


def failures(r: dict) -> list[str]:
    """The bars that were missed; empty means PASS."""
    out = []
    if r["stable"][0] < BAR_RATE:
        out.append("1: stable held under 95%")
    if r["gap"][0] < BAR_GAP or r["gap"][1] <= 0:
        out.append("2: stable did not beat all items by 3pp with an interval above zero")
    if r["vs_vol"][0] <= 0:
        out.append("3: past volatility did as well")
    if r["jumpy"][0] >= r["all"][0]:
        out.append("4: jumpy items did no worse than all items")
    return out


def render(r: dict, title: str) -> str:
    def ci(k: str) -> str:
        return "{:.4f} [{:.4f}, {:.4f}]".format(*r[k])

    missed = failures(r)
    return "\n".join(
        [
            f"{title}: {r['n_dates']} dates, {r['n_rows']} rows; share within {LIMIT:.0%} after {H} days, 90% intervals",
            *(f"  {k:<8} {ci(k)}" for k in ("stable", "all", "jumpy")),
            f"  stable minus all               {ci('gap')}",
            f"  stable minus past-vol stable   {ci('vs_vol')} (past vol {r['vol_stable']:.4f})",
            f"  within {TIGHT:.0%}: stable {r['stable_tight']:.4f}, all {r['all_tight']:.4f}",
            f"  stable without exact zero moves {r['stable_moved']:.4f}; worst day {r['worst_day']:.4f}",
            "  stable by tier " + ", ".join(f"{t}: {v:.4f} (n={n})" for t, (v, n) in r["tiers"].items()),
            "  " + ("PASS" if not missed else "FAIL: " + "; ".join(missed)),
        ]
    )


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--seen", action="store_true")
    mode.add_argument("--read", action="store_true")
    ap.add_argument("--archive-dir", type=Path, required=True)
    args = ap.parse_args(argv)
    from db import ops_store

    read = ops_store.reader(("item_forecasts", "forecast_outcomes"), root=args.archive_dir / "ops")
    s = scored(rated(read))
    if args.read:
        days = sorted(d for d in s["fd"].unique() if d >= WINDOW_START)[:WINDOW_DATES]
        if len(days) < WINDOW_DATES:
            print(f"REFUSED. {len(days)} of {WINDOW_DATES} dates scored. Nothing computed.")
            return 2
        print(render(evaluate(s[s["fd"].isin(days)], past_vol(read)), "READ"))
        return 0
    print(render(evaluate(s[s["fd"] < WINDOW_START], past_vol(read)), "SEEN (not evidence)"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
