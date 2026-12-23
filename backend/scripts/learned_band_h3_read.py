#!/usr/bin/env python3
"""Does a learned 3-day band beat the served one on fresh dates?

Instrument for `docs/research/2026-12-23-learned-band-h3-preregistration.md`. The features, refit
rule, calibration, window and bars are fixed there. Read the prereg before the output.

    --replay   score forecast dates REPLAY_START..REPLAY_END (exploratory, already seen)
    --read     score the first WINDOW_DATES scoreable dates on or after WINDOW_START; refuses before
               that many exist. One run.

DATA is a `price-archive` directory extracted from origin/main of the data repo. Never writes.

    venv/bin/python -m scripts.learned_band_h3_read --read --archive-dir DATA
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent.parent))

from backtest.scoring import excluded_forecast_date, interval_score, price_tier
from db import ops_store
from db.archive import prices_relation

H = 3
PANEL_START = pd.Timestamp("2026-08-13")
FIRST_CUT = pd.Timestamp("2026-10-01")
REFIT_DAYS = 7
REPLAY_START, REPLAY_END = pd.Timestamp("2026-10-15"), pd.Timestamp("2026-12-03")
WINDOW_START = pd.Timestamp("2026-12-24")
WINDOW_DATES = 20
LIVE = ("buff163", "csfloat", "csmoney", "skinport")
BID = "buff163_buy"
ASK_VENUES = ("market_csgo", "waxpeer", "lis_skins", "skinport")
MIN_LIVE = 3
QUANTILES = (0.10, 0.90)
CAL_DAYS, CAL_MIN_ROWS = 28, 200
SCALES = np.exp(np.linspace(-0.9, 0.9, 37))
LABEL_CLIP = 0.7
BLOCK, N_BOOT, N_PLACEBO, SEED = 7, 2000, 50, 20261223
BAR_SERVED, BAR_RESCALED = 0.97, 0.98
TARGET, COVERAGE_SLACK = 0.80, 0.01
TIER_FLOOR, TIER_SLACK = 0.70, 0.03
N_TREES = 250
LGB_PARAMS = dict(
    objective="quantile",
    learning_rate=0.03,
    num_leaves=15,
    min_child_samples=300,
    feature_fraction=0.5,
    bagging_fraction=0.7,
    bagging_freq=1,
    lambda_l2=10,
    num_threads=4,
    deterministic=True,
    force_row_wise=True,
    seed=0,
    verbose=-1,
)
# Levels keep their market-wide part; everything else is taken relative to the day's median item.
LEVELS = ("vol7", "vol14", "vol30", "rng30", "disp", "spread", "d5", "age", "inflow")


def _days(n: int) -> pd.Timedelta:
    return pd.Timedelta(int(n), "D")


# --- data --------------------------------------------------------------------------------------


def load(archive_dir: Path) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """(outcomes, quotes, supply, sales). Quotes are per venue, not the voted price, so the bid is
    asked for by name; the outcome panel already carries the universe rules."""
    read = ops_store.reader(("forecast_outcomes",), root=Path(archive_dir) / "ops")
    rows = read(
        "SELECT item_slug, forecast_date AS d, base_price AS base, actual_price AS act, "
        "predicted_price_low AS lo, predicted_price_high AS hi FROM forecast_outcomes "
        f"WHERE horizon_days = {H} AND base_price >= 1 AND actual_price > 0 "
        f"AND predicted_price_high > predicted_price_low AND forecast_date >= DATE '{PANEL_START.date()}'"
    )
    out = pd.DataFrame(rows, columns=["item_slug", "d", "base", "act", "lo", "hi"])
    con = duckdb.connect()
    con.register("slugs", out[["item_slug"]].drop_duplicates())
    names = ", ".join(f"'aggregator_{s}'" for s in (*LIVE, BID))
    rel = prices_relation(con, archive_dir, ["item_slug", "day", "source", "mean_price"], f"source IN ({names})")
    quotes = con.sql(
        "SELECT item_slug, day AS d, replace(source, 'aggregator_', '') AS s, median(mean_price) AS p "
        f"FROM {rel} JOIN slugs USING (item_slug) WHERE mean_price > 0 AND day >= DATE '2026-07-09' GROUP BY 1, 2, 3"
    ).df()

    def monthly(kind: str) -> str:
        return f"read_parquet('{Path(archive_dir) / f'{kind}-20[0-9][0-9]-[0-9][0-9].parquet'}', union_by_name = true)"

    supply = con.sql(
        "SELECT item_slug, snapshot_day AS d, source AS s, min_ask, p25_ask, median_ask, listing_count AS n, "
        f"depth_5pct AS d5, age_median_days AS age, inflow_24h AS inflow FROM {monthly('supply')} JOIN slugs USING (item_slug)"
    ).df()
    sales = con.sql(
        "SELECT item_slug, day AS d, sales_24h, sales_7d, sales_30d, sales_90d, median_30d "
        f"FROM {monthly('volume')} JOIN slugs USING (item_slug)"
    ).df()
    for f in (out, quotes, supply, sales):
        f["d"] = pd.to_datetime(f["d"]).astype("datetime64[ns]")
    return out, quotes, supply, sales


# --- features ----------------------------------------------------------------------------------


def build(out: pd.DataFrame, quotes: pd.DataFrame, supply: pd.DataFrame, sales: pd.DataFrame):
    """One row per scoreable (item, forecast date) and the feature names. A feature on day d reads days <= d."""
    out = out[out["d"].map(lambda d: excluded_forecast_date(d) is None)].drop_duplicates(["item_slug", "d"])
    items = pd.Index(sorted(out["item_slug"].unique()))
    end = max(quotes["d"].max(), out["d"].max() + _days(H))
    days = pd.date_range(quotes["d"].min(), end, freq="D")

    def wide(df: pd.DataFrame, col: str) -> pd.DataFrame:
        w = df.pivot_table(index="d", columns="item_slug", values=col, aggfunc="median")
        return w.reindex(index=days, columns=items).astype(float)

    q = {s: np.log(wide(quotes[quotes["s"] == s], "p")) for s in (*LIVE, BID)}
    stack = np.stack([q[s].to_numpy() for s in LIVE])
    enough = np.isfinite(stack).sum(axis=0) >= MIN_LIVE
    with np.errstate(all="ignore"):
        live = pd.DataFrame(np.where(enough, _nan(np.nanmedian, stack), np.nan), days, items)
        disp = pd.DataFrame(np.where(enough, _nan(np.nanstd, stack), np.nan), days, items)
    filled = live.ffill(limit=2)
    step = filled.diff().abs()
    f: dict[str, pd.DataFrame] = {f"ret{k}": filled - filled.shift(k) for k in (1, 3, 7, 14, 30)}
    f |= {f"vol{k}": step.rolling(k, min_periods=k // 2).mean() for k in (7, 14, 30)}
    roll = filled.rolling(30, min_periods=10)
    f["rng30"] = roll.max() - roll.min()
    f["dmed14"] = filled - filled.rolling(14, min_periods=5).median()
    f["disp"] = disp
    for s in LIVE:
        f[f"src_{s}"], f[f"src_{s}_r3"] = q[s] - live, q[s] - q[s].shift(3)
    f["bidgap"], f["spread"] = q[BID] - live, q["buff163"] - q[BID]
    f["bid_r3"], f["bid_r7"] = q[BID] - q[BID].shift(3), q[BID] - q[BID].shift(7)
    asks = {}
    for s in ASK_VENUES:
        rows = supply[supply["s"] == s]
        asks[s], n = np.log(wide(rows, "min_ask")), np.log1p(wide(rows, "n"))
        f |= {
            f"ask_{s}": asks[s] - live,
            f"ask_{s}_r3": asks[s] - asks[s].shift(3),
            f"n_{s}": n,
            f"n_{s}_r7": n - n.shift(7),
        }
    med = pd.DataFrame(_nan(np.nanmedian, np.stack([asks[s].to_numpy() for s in ASK_VENUES[:3]])), days, items)
    f["gap"], f["gap_r3"] = med - live, med - med.shift(3)
    f["gap_dev"] = f["gap"] - f["gap"].rolling(14, min_periods=5).median()
    lis = supply[supply["s"] == "lis_skins"]
    f["p25"], f["ask_med"] = np.log(wide(lis, "p25_ask")) - live, np.log(wide(lis, "median_ask")) - live
    f |= {k: np.log1p(wide(lis, k)) for k in ("d5", "age", "inflow")}
    sold = {k: np.log1p(wide(sales, k)) for k in ("sales_24h", "sales_7d", "sales_30d", "sales_90d")}
    f |= sold
    f["accel"], f["sale_gap"] = sold["sales_7d"] - sold["sales_30d"], np.log(wide(sales, "median_30d")) - live

    i, j = days.get_indexer(out["d"]), items.get_indexer(out["item_slug"])
    x = out.assign(**{k: v.to_numpy()[i, j] for k, v in f.items()}).reset_index(drop=True)
    now, later = live.to_numpy()[i, j], live.to_numpy()[i + H, j]
    x["y_live"] = later - now
    x["y"] = np.log(x["act"] / x["base"])
    x["wedge"] = np.log(x["base"]) - now
    relative = [k for k in f if k not in LEVELS and not k.startswith(("n_", "sales"))] + ["wedge"]
    x[relative] = x[relative] - x.groupby("d")[relative].transform("median")
    x["lp"], x["tier"] = np.log(x["base"]), x["base"].map(price_tier).clip(upper=4)
    x["s_lo"], x["s_hi"] = np.log(x["lo"] / x["base"]), np.log(x["hi"] / x["base"])
    return x, ["lp", "tier", "wedge", *f]


def _nan(fn, stack: np.ndarray) -> np.ndarray:
    import warnings

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        return fn(stack, axis=0)


# --- candidate ---------------------------------------------------------------------------------


def predict(x: pd.DataFrame, features: list[str], last: pd.Timestamp) -> pd.DataFrame:
    """Out-of-sample raw band for every date from FIRST_CUT to *last*, refit every REFIT_DAYS on labels
    clear of the embargo. The label is the live-venue move."""
    import lightgbm as lgb
    from models.forecaster import embargo_days

    parts = []
    for cut in pd.date_range(FIRST_CUT, last, freq=f"{REFIT_DAYS}D"):
        test = x[(x["d"] >= cut) & (x["d"] < cut + _days(REFIT_DAYS)) & (x["d"] <= last)]
        train = x[(x["d"] + _days(embargo_days(H)) <= cut) & x["y_live"].notna()]
        if test.empty or train.empty:
            continue
        label = train["y_live"].clip(-LABEL_CLIP, LABEL_CLIP)
        edges = [
            lgb.train({**LGB_PARAMS, "alpha": a}, lgb.Dataset(train[features], label), N_TREES).predict(test[features])
            for a in QUANTILES
        ]
        parts.append(test.assign(m_lo=np.minimum(*edges), m_hi=np.maximum(*edges)))
    return pd.concat(parts, ignore_index=True)


def score(lo, hi, y) -> np.ndarray:
    """Winkler score per dollar of base price, from log bounds."""
    return np.asarray(interval_score(np.expm1(lo), np.expm1(hi), np.expm1(y)))


def rescale(p: pd.DataFrame, lo: str, hi: str) -> tuple[np.ndarray, np.ndarray]:
    """The online layer both arms get: per tier, the scale about the band's middle that minimised the
    score over the trailing CAL_DAYS of dates already resolved."""
    mid, half = ((p[lo] + p[hi]) / 2).to_numpy(), ((p[hi] - p[lo]) / 2).to_numpy()
    y, d, tier, k = p["y"].to_numpy(), p["d"], p["tier"].to_numpy(), np.ones(len(p))
    for day in d.unique():
        now = (d == day).to_numpy()
        past = ((d + _days(H + 1) <= day) & (d + _days(H + 1 + CAL_DAYS) > day)).to_numpy()
        for t in np.unique(tier[now]):
            c = past & (tier == t)
            if c.sum() >= CAL_MIN_ROWS:
                losses = [score(mid[c] - s * half[c], mid[c] + s * half[c], y[c]).mean() for s in SCALES]
                k[now & (tier == t)] = SCALES[int(np.argmin(losses))]
    return mid - k * half, mid + k * half


# --- read --------------------------------------------------------------------------------------


def ratio_ci(num: np.ndarray, den: np.ndarray, dates: pd.Series) -> tuple[float, float, float]:
    """Ratio of sums and its 90% moving-block bootstrap interval over dates."""
    t = pd.DataFrame({"n": num, "d": den, "date": dates.to_numpy()}).groupby("date").sum().sort_index().to_numpy()
    n = len(t)
    block = min(BLOCK, n)
    starts = np.random.default_rng(SEED).integers(0, n - block + 1, (N_BOOT, -(-n // block)))
    idx = (starts[:, :, None] + np.arange(block)).reshape(N_BOOT, -1)[:, :n]
    draws = t[idx].sum(axis=1)
    lo, hi = np.quantile(draws[:, 0] / draws[:, 1], [0.05, 0.95])
    return float(num.sum() / den.sum()), float(lo), float(hi)


def evaluate(p: pd.DataFrame, dates: list) -> dict:
    """*p* holds every predicted date (the calibration needs the earlier ones); only *dates* are scored."""
    c_lo, c_hi = rescale(p, "m_lo", "m_hi")
    r_lo, r_hi = rescale(p, "s_lo", "s_hi")
    w = p.assign(c_lo=c_lo, c_hi=c_hi, r_lo=r_lo, r_hi=r_hi)
    w = w[w["d"].isin(dates)].reset_index(drop=True)
    cand, served = score(w["c_lo"], w["c_hi"], w["y"]), score(w["s_lo"], w["s_hi"], w["y"])
    hit = {a: ((w["y"] >= w[f"{a}_lo"]) & (w["y"] <= w[f"{a}_hi"])) for a in ("c", "s", "r")}
    res: dict = {"dates": len(dates), "rows": len(w), "first": min(dates), "last": max(dates)}
    res["served"] = ratio_ci(cand, served, w["d"])
    res["rescaled"] = ratio_ci(cand, score(w["r_lo"], w["r_hi"], w["y"]), w["d"])
    v = w[w["y_live"].notna()]
    res["live"] = ratio_ci(score(v["c_lo"], v["c_hi"], v["y_live"]), score(v["s_lo"], v["s_hi"], v["y_live"]), v["d"])
    res["coverage"] = {a: float(h.mean()) for a, h in hit.items()}
    res["tiers"] = {
        int(t): (len(g), float(hit["c"][g.index].mean()), float(hit["s"][g.index].mean())) for t, g in w.groupby("tier")
    }
    res["width"] = float(
        (np.expm1(w["c_hi"]) - np.expm1(w["c_lo"])).mean() / (np.expm1(w["s_hi"]) - np.expm1(w["s_lo"])).mean()
    )
    res["above"], res["below"] = float((w["y"] > w["c_hi"]).mean()), float((w["y"] < w["c_lo"]).mean())
    by_day = pd.DataFrame({"d": w["d"], "c": cand, "s": served}).groupby("d").sum()
    res["wins"] = int((by_day["c"] < by_day["s"]).sum())
    rng, bounds = np.random.default_rng(SEED), w[["c_lo", "c_hi"]].to_numpy()
    cells = list(w.groupby(["d", "tier"]).indices.values())
    shuffled = []
    for _ in range(N_PLACEBO):
        b = bounds.copy()
        for c in cells:
            b[c] = bounds[rng.permutation(c)]
        shuffled.append(score(b[:, 0], b[:, 1], w["y"]).sum())
    res["placebo"] = float(np.mean(shuffled) / cand.sum())
    res["verdict"], res["failed"] = verdict(res)
    return res


def verdict(r: dict) -> tuple[str, list[str]]:
    if r["placebo"] <= 1.0:
        return "VOID", ["shuffling the learned bands between items does not hurt"]
    bars = {
        f"score vs served <= {BAR_SERVED} with upper bound < 1": r["served"][0] <= BAR_SERVED and r["served"][2] < 1,
        f"score vs rescaled served <= {BAR_RESCALED} with upper bound < 1": r["rescaled"][0] <= BAR_RESCALED
        and r["rescaled"][2] < 1,
        "score vs served < 1 on live venues": r["live"][0] < 1,
        "coverage no further from 80% than served, within 1pp": abs(r["coverage"]["c"] - TARGET)
        <= abs(r["coverage"]["s"] - TARGET) + COVERAGE_SLACK,
        "no tier 1-3 both under 70% and more than 3pp below served": all(
            c >= TIER_FLOOR or c >= s - TIER_SLACK for t, (_, c, s) in r["tiers"].items() if t <= 3
        ),
    }
    failed = [k for k, ok in bars.items() if not ok]
    return ("FAIL" if failed else "PASS"), failed


def render(r: dict) -> str:
    def line(name: str, key: str) -> str:
        return f"score {name:20} {r[key][0]:.3f}  90% CI [{r[key][1]:.3f}, {r[key][2]:.3f}]"

    c = r["coverage"]
    out = [
        f"h={H}: {r['dates']} dates {r['first'].date()}..{r['last'].date()}, {r['rows']:,} rows",
        line("vs served", "served"),
        line("vs rescaled served", "rescaled"),
        line("vs served, live", "live"),
        f"dates won {r['wins']}/{r['dates']}; width vs served {r['width']:.3f}",
        f"coverage learned {c['c']:.1%}, served {c['s']:.1%}, rescaled served {c['r']:.1%} (target 80%, reported)",
        f"learned misses above {r['above']:.1%}, below {r['below']:.1%}",
        *(f"  tier {t}: n={n:,} learned {a:.1%} served {b:.1%}" for t, (n, a, b) in r["tiers"].items()),
        f"placebo {r['placebo']:.3f} (must exceed 1)",
        f"verdict: {r['verdict']}" + "".join(f"\n  failed: {k}" for k in r["failed"]),
    ]
    return "\n".join(out)


def window(dates, start=WINDOW_START, need=WINDOW_DATES) -> tuple[list, int]:
    have = sorted(d for d in set(dates) if d >= start)
    return have[:need], len(have)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--replay", action="store_true")
    mode.add_argument("--read", action="store_true")
    ap.add_argument("--archive-dir", type=Path, required=True)
    a = ap.parse_args(argv)
    raw = load(a.archive_dir)
    if a.read:
        dates, have = window(d for d in raw[0]["d"] if excluded_forecast_date(d) is None)
        if have < WINDOW_DATES:
            print(f"REFUSED: {have} scoreable dates on or after {WINDOW_START.date()}, need {WINDOW_DATES}.")
            return 2
    x, features = build(*raw)
    if a.replay:
        dates = sorted(d for d in x["d"].unique() if REPLAY_START <= d <= REPLAY_END)
        print("REPLAY: exploratory, dates already seen. Not the read.")
    print(render(evaluate(predict(x, features, max(dates)), dates)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
