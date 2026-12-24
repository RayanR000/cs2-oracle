#!/usr/bin/env python3
"""Do the logged ratings pick items that beat the market over the next 7 days?

Instrument for `docs/research/2026-12-23-skin-ratings-preregistration.md`; the window, yardsticks and
bars are fixed there. Read it before the output.

    --replay   re-rate forecast dates REPLAY_START..REPLAY_END as if live (already seen, exploratory)
    --read     score the first WINDOW_DATES logged days on or after WINDOW_START; refuses before every
               one of them has finished. One run.

Never writes.

    venv/bin/python -m scripts.item_ratings_read --read --archive-dir DATA
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent.parent))

from backtest.scoring import excluded_forecast_date, price_tier
from db import ops_store

from scripts import item_ratings as ir

REPLAY_START, REPLAY_END = pd.Timestamp("2026-10-15"), pd.Timestamp("2026-12-03")
WINDOW_START = pd.Timestamp("2026-12-24")
WINDOW_DATES = 20
MAX_LOG_DELAY_DAYS = 2  # a row created later than this after its day was not a live pick
TOP, BOTTOM = 0.9, 0.1
BLOCK, N_BOOT, N_PLACEBO, SEED = 8, 2000, 200, 20261223
BAR_BEAT = 0.55
YARDSTICKS = ("official", "live")
RIVALS = ("base_served_centre", "base_gap", "base_reversal")
SELLER_FEE = 0.02  # CSFloat, backtest/friction.py
# Reported only, never part of the verdict: picks ranked inside their own price group, against that group's median.
GROUPS = {1: "$1-5", 2: "$5-20", 3: "$20-100"}
MIN_GROUP = 20  # items a group needs on a day, so its top 10% is at least two


def official_move(archive_dir: Path) -> pd.DataFrame:
    """Voted-price return of the h=7 forecast made ENTRY_LAG days after each day."""
    read = ops_store.reader(("forecast_outcomes",), root=Path(archive_dir) / "ops")
    rows = read(
        "SELECT item_slug, forecast_date AS d, base_price AS b, actual_price AS a FROM forecast_outcomes "
        f"WHERE horizon_days = {ir.H} AND base_price > 0 AND actual_price > 0 AND item_slug IS NOT NULL"
    )
    o = pd.DataFrame(rows, columns=["item_slug", "d", "b", "a"]).drop_duplicates(["item_slug", "d"])
    o = o[[excluded_forecast_date(d) is None for d in o["d"]]]
    d = pd.to_datetime(o["d"]).astype("datetime64[ns]") - pd.Timedelta(ir.ENTRY_LAG, "D")
    return pd.DataFrame({"item_slug": o["item_slug"], "forecast_date": d, "official": o["a"] / o["b"] - 1})


def attach(picks: pd.DataFrame, quotes: pd.DataFrame, official: pd.DataFrame) -> pd.DataFrame:
    p = picks.assign(forecast_date=pd.to_datetime(picks["forecast_date"]).astype("datetime64[ns]"))
    p["live"] = np.expm1(ir.late_move(ir.live_price(quotes), p.rename(columns={"forecast_date": "d"})))
    return p.merge(official, on=["item_slug", "forecast_date"], how="left")


def per_day(p: pd.DataFrame, move: str, rank: str = "rank_pct") -> pd.DataFrame:
    """One row a day: share of top picks above and of bottom picks below the day's median item, and the medians."""
    q = p[p[move].notna() & p[rank].notna()]
    out = {}
    for d, g in q.groupby("forecast_date"):
        market, top, bottom = g[move].median(), g.loc[g[rank] > TOP, move], g.loc[g[rank] <= BOTTOM, move]
        if len(top) and len(bottom):
            out[d] = {
                "beat": (top > market).mean(),
                "lag": (bottom < market).mean(),
                "top": top.median(),
                "bottom": bottom.median(),
                "market": market,
                "net": (1 + top).mean() * (1 - SELLER_FEE) - 1,
            }
    columns = ["beat", "lag", "top", "bottom", "market", "net"]  # present even when no day can be scored
    t = pd.DataFrame.from_dict(out, orient="index", columns=columns).sort_index()
    return t.assign(spread=t["top"] - t["bottom"])


def in_group(p: pd.DataFrame, tier: int) -> pd.DataFrame:
    """The picks of one price group, re-ranked within it; days with under MIN_GROUP of them are dropped."""
    g = p[p["current_price"].map(price_tier) == tier]
    day = g.groupby("forecast_date")["rank_pct"]
    return g.assign(rank_pct=day.rank(pct=True, method="first"))[day.transform("size") >= MIN_GROUP]


def groups(p: pd.DataFrame, move: str) -> dict[str, dict]:
    out = {}
    for tier, name in GROUPS.items():
        g = in_group(p, tier)
        t = per_day(g, move)
        if len(t):
            out[name] = {
                "days": len(t),
                "items": len(g) / g["forecast_date"].nunique(),
                **{k: interval(t[k].to_numpy()) for k in ("beat", "lag", "spread")},
            }
    return out


def interval(v: np.ndarray) -> tuple[float, float, float]:
    """Mean over days and its 90% moving-block bootstrap interval."""
    n = len(v)
    block = min(BLOCK, n)
    starts = np.random.default_rng(SEED).integers(0, n - block + 1, (N_BOOT, -(-n // block)))
    idx = (starts[:, :, None] + np.arange(block)).reshape(N_BOOT, -1)[:, :n]
    lo, hi = np.quantile(v[idx].mean(axis=1), [0.05, 0.95])
    return float(v.mean()), float(lo), float(hi)


def placebo(p: pd.DataFrame, move: str) -> float:
    """95th percentile of the top-pick beat rate when ranks are shuffled within each day."""
    rng, q = np.random.default_rng(SEED), p[p[move].notna()]
    beats = (q[move] > q.groupby("forecast_date")[move].transform("median")).to_numpy()
    days = [np.flatnonzero((q["forecast_date"] == d).to_numpy()) for d in q["forecast_date"].unique()]
    k = [max(1, round(len(i) * (1 - TOP))) for i in days]
    draws = [
        np.mean([beats[rng.choice(i, n, replace=False)].mean() for i, n in zip(days, k, strict=True)])
        for _ in range(N_PLACEBO)
    ]
    return float(np.quantile(draws, 0.95))


def evaluate(p: pd.DataFrame) -> dict:
    res: dict = {
        "dates": p["forecast_date"].nunique(),
        "first": p["forecast_date"].min(),
        "last": p["forecast_date"].max(),
    }
    for m in YARDSTICKS:
        t = per_day(p, m)
        r = {
            "days": len(t),
            "scored": float(p[m].notna().mean()),
            "beat": interval(t["beat"].to_numpy()),
            "spread": interval(t["spread"].to_numpy()),
            "won": float((t["spread"] > 0).mean()),
            "placebo95": placebo(p, m),
            **{k: float(t[k].mean()) for k in ("top", "market", "bottom", "net")},
            "rivals": {},
            "groups": groups(p, m),
        }
        for rival in RIVALS:
            ranks = p.groupby("forecast_date")[rival].rank(pct=True, method="average")
            u = per_day(p.assign(rival=ranks), m, "rival")
            r["rivals"][rival] = (float(u["beat"].mean()), float(u["spread"].mean()))
        res[m] = r
    res["failed"] = failures(res)
    res["verdict"] = "FAIL" if res["failed"] else "PASS"
    return res


def failures(res: dict) -> list[str]:
    """The prereg's bars, each on both yardsticks."""
    out = []
    for m in YARDSTICKS:
        r = res[m]
        checks = {
            "top picks beat the market under 55% of the time": r["beat"][0] >= BAR_BEAT,
            "beat-rate interval reaches 50%": r["beat"][1] > 0.50,
            "top-minus-bottom interval reaches zero": r["spread"][1] > 0,
            "no better than shuffled ranks": r["beat"][0] > r["placebo95"],
            "no better than the served centre": r["beat"][0] > r["rivals"]["base_served_centre"][0],
        }
        out += [f"{m}: {name}" for name, ok in checks.items() if not ok]
    return out


def window(log: pd.DataFrame) -> list[pd.Timestamp]:
    """The first WINDOW_DATES days logged on time by the frozen version, or fewer if they do not exist yet."""
    if log.empty:
        return []
    d, made = pd.to_datetime(log["forecast_date"]), pd.to_datetime(log["created_at"])
    ok = (d >= WINDOW_START) & (made < d + pd.Timedelta(MAX_LOG_DELAY_DAYS, "D")) & (log["version"] == ir.VERSION)
    return sorted(d[ok].unique())[:WINDOW_DATES]


def ready(days: list, official: pd.DataFrame) -> bool:
    """Every window day has finished: the last one's outcomes are in, so all earlier ones are too."""
    return len(days) == WINDOW_DATES and (official["forecast_date"] >= max(days)).any()


def replay(data: dict[str, pd.DataFrame]) -> pd.DataFrame:
    from joblib import Parallel, delayed

    x, features = ir.panel(data)
    days = [d for d in sorted(x["d"].unique()) if REPLAY_START <= d <= REPLAY_END]
    # Labels past a day are dropped inside `rate`; features never look ahead (test_item_ratings.py).
    return pd.concat(Parallel(3)(delayed(ir.rate)(x, features, pd.Timestamp(d)) for d in days), ignore_index=True)


def render(res: dict, title: str) -> str:
    lines = [f"{title}: {res['dates']} days, {res['first']:%Y-%m-%d}..{res['last']:%Y-%m-%d}"]
    for m in YARDSTICKS:
        r = res[m]
        b, s = r["beat"], r["spread"]
        lines += [
            f"[{m}] {r['days']} days, {100 * r['scored']:.0f}% of ratings scored",
            f"  top picks beat the market {100 * b[0]:.1f}% [{100 * b[1]:.1f}, {100 * b[2]:.1f}]  (shuffled 95th pct {100 * r['placebo95']:.1f}%)",
            f"  top - bottom {100 * s[0]:+.2f}pp [{100 * s[1]:+.2f}, {100 * s[2]:+.2f}], positive on {100 * r['won']:.0f}% of days",
            f"  median move: top {100 * r['top']:+.2f}%  market {100 * r['market']:+.2f}%  bottom {100 * r['bottom']:+.2f}%; "
            f"top mean after a 2% fee {100 * r['net']:+.2f}%",
            "  rivals (beat rate, spread): "
            + ", ".join(f"{k[5:]} {100 * v[0]:.1f}% {100 * v[1]:+.2f}pp" for k, v in r["rivals"].items()),
            *(
                f"  within {k} (report only, {g['days']} days, {g['items']:.0f} items a day): top beats it "
                f"{100 * g['beat'][0]:.1f}% [{100 * g['beat'][1]:.1f}, {100 * g['beat'][2]:.1f}], bottom lags it "
                f"{100 * g['lag'][0]:.1f}% [{100 * g['lag'][1]:.1f}, {100 * g['lag'][2]:.1f}], top - bottom "
                f"{100 * g['spread'][0]:+.2f}pp [{100 * g['spread'][1]:+.2f}, {100 * g['spread'][2]:+.2f}]"
                for k, g in r["groups"].items()
            ),
        ]
    return "\n".join([*lines, f"verdict: {res['verdict']}", *(f"  failed: {f}" for f in res["failed"])])


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--replay", action="store_true")
    mode.add_argument("--read", action="store_true")
    ap.add_argument("--archive-dir", type=Path, required=True)
    args = ap.parse_args(argv)
    official = official_move(args.archive_dir)
    if args.read:
        log = ir.read_log(args.archive_dir)
        days = window(log)
        if not ready(days, official):
            print(
                f"REFUSED. {len(days)} of {WINDOW_DATES} days logged on time, or the last has not finished. Nothing computed."
            )
            return 2
        picks = log[pd.to_datetime(log["forecast_date"]).isin(days)]
        quotes = ir.load(args.archive_dir)["quotes"]
        print(render(evaluate(attach(picks, quotes, official)), "READ"))
        return 0
    # Nothing past the last replay day's exit is loaded into the panel.
    data = ir.load(args.archive_dir, REPLAY_END + pd.Timedelta(ir.ENTRY_LAG + ir.H, "D"))
    print(render(evaluate(attach(replay(data), data["quotes"], official)), "REPLAY (already seen, not evidence)"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
