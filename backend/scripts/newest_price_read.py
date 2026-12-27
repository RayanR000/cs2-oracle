#!/usr/bin/env python3
"""Is the served forecast closer when it starts from the newest price, not the 3-observation median?

Instrument for `docs/research/2026-12-27-newest-price-preregistration.md`. The rule, window and bars
are fixed there. It replays `SERVE_OUTLIER_GATED_ANCHOR=1`: the served low, mid and high are multiplied
by newest / median, using the two prices the nightly job recorded in `ops/anchor_audit` when it served.
An item more than ANCHOR_OUTLIER_TOLERANCE away from its median is left alone.

    --replay   score forecast dates REPLAY_START..REPLAY_END (exploratory, already seen)
    --read     score the first WINDOW_DATES scoreable dates on or after WINDOW_START; refuses before
               that many exist. One run per horizon.

DATA is a `price-archive` directory extracted from origin/main of the data repo. Never writes.

    venv/bin/python -m scripts.newest_price_read --read --horizon 3 --archive-dir DATA
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent.parent))

from backtest.scoring import excluded_forecast_date
from db import ops_store
from db.archive import prices_relation
from models.candidate_predictions import CENTRE_CHAMPIONS
from models.forecaster import ItemForecaster

from scripts.gap_serving_read import WINDOW_DATES, WINDOW_START, errors, prepare, window
from scripts.learned_band_h3_read import LIVE, ratio_ci

HORIZONS = (3, 7, 14, 30)
REPORT_ONLY = (30,)
REPLAY_START, REPLAY_END = pd.Timestamp("2026-10-01"), pd.Timestamp("2026-12-03")
N_PLACEBO, SEED = 200, 20261228
BAR_CENTRE, BAR_SCORE, MIN_DATE_WINS = 0.985, 0.99, 13
COVERAGE_SLACK, TIER_SLACK = 0.01, 0.03


# --- data --------------------------------------------------------------------------------------


def load(archive_dir: Path, h: int) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """(outcomes, prices recorded at serve time, live-venue quotes)."""
    archive_dir = Path(archive_dir)
    rows = ops_store.reader(("forecast_outcomes",), root=archive_dir / "ops")(
        "SELECT item_slug, forecast_date, horizon_days, base_price, predicted_price_low, predicted_price_mid, "
        f"predicted_price_high, actual_price FROM forecast_outcomes WHERE horizon_days = {h} AND base_price >= 1 "
        "AND actual_price > 0 AND predicted_price_mid > 0 AND item_slug IS NOT NULL "
        f"AND forecast_date >= DATE '{REPLAY_START.date()}'"
    )
    out = pd.DataFrame(rows, columns=["s", "d", "h", "b", "lo", "m", "hi", "a"])
    con = duckdb.connect()
    con.register("slugs", out[["s"]].drop_duplicates())
    audit = con.sql(
        "SELECT item_id AS s, anchor_date AS d, arg_max(price, captured_at) AS newest, "
        "arg_max(_smoothed_price, captured_at) AS median "
        f"FROM read_parquet('{archive_dir / 'ops/anchor_audit/*.parquet'}', union_by_name = true) GROUP BY 1, 2"
    ).df()
    names = ", ".join(f"'aggregator_{v}'" for v in LIVE)
    rel = prices_relation(con, archive_dir, ["item_slug", "day", "source", "mean_price"], f"source IN ({names})")
    quotes = con.sql(
        "SELECT item_slug AS s, day AS d, replace(source, 'aggregator_', '') AS v, median(mean_price) AS p "
        f"FROM {rel} JOIN slugs ON item_slug = s WHERE mean_price > 0 AND day >= DATE '{REPLAY_START.date()}' "
        "GROUP BY 1, 2, 3"
    ).df()
    for f in (out, audit, quotes):
        f["d"] = pd.to_datetime(f["d"]).astype("datetime64[ns]")
    return out, audit, quotes


def build(out: pd.DataFrame, audit: pd.DataFrame, quotes: pd.DataFrame) -> pd.DataFrame:
    """One row per scoreable (item, date) with `k`, the multiplier the switch would apply. No audit
    row means no change."""
    no_asks = pd.DataFrame({"s": pd.Series(dtype=object), "d": pd.Series(dtype="datetime64[ns]"), "ask": 0.0})
    x = prepare(out, no_asks, quotes).merge(audit, on=["s", "d"], how="left")
    x["audited"] = (x["newest"] > 0) & (x["median"] > 0)
    k = x["newest"] / x["median"]
    usable = x["audited"] & ((k - 1).abs() <= ItemForecaster.ANCHOR_OUTLIER_TOLERANCE)
    x["k"] = k.where(usable, 1.0)
    # Two live yardsticks. The level asks whether the published price is near the venues' price at the
    # target. The move asks about their return from today, which a fresher quote cannot help.
    x["y_move"], x["y_live"] = x["y_live"], x["live1"] / x["b"]
    return x


def recentre(x: pd.DataFrame, h: int) -> pd.DataFrame:
    """Replay only: put older rows on the centre served today (the median, where last price is champion)."""
    if CENTRE_CHAMPIONS[h] != "last_price":
        return x
    move = x["b"] / x["m"]
    return x.assign(lo=x["lo"] * move, m=x["b"], hi=x["hi"] * move)


# --- read --------------------------------------------------------------------------------------


def evaluate(x: pd.DataFrame, h: int, dates: list) -> dict:
    """Everything is scored in dollars over the base price: the published range against the realised price."""
    w = x[x["d"].isin(dates)].reset_index(drop=True)
    k = w["k"].to_numpy()
    old, new = errors(w, 1.0), errors(w, k)
    r: dict = {"h": h, "dates": len(dates), "rows": len(w), "first": min(dates), "last": max(dates)}
    r |= {m: ratio_ci(new[m], old[m], w["d"]) for m in ("centre", "dollar", "score")}
    v = w["y_live"].notna().to_numpy()
    r["live"] = ratio_ci(new["live"][v], old["live"][v], w["d"][v])
    move = w[w["y_move"].notna()]
    r["move"] = ratio_ci(
        errors(move.assign(y_live=move["y_move"]), move["k"].to_numpy())["live"],
        errors(move.assign(y_live=move["y_move"]), 1.0)["live"],
        move["d"],
    )
    day = pd.DataFrame({"d": w["d"], "n": new["centre"], "o": old["centre"]}).groupby("d").sum()
    r["wins"] = int((day["n"] < day["o"]).sum())
    r["coverage"] = (float(new["hit"].mean()), float(old["hit"].mean()))
    r["tiers"] = {
        int(t): (len(i), float(new["hit"][i].mean()), float(old["hit"][i].mean()))
        for t, i in w.groupby("tier").indices.items()
    }
    r["audited"], r["moved"] = float(w["audited"].mean()), float((np.abs(k - 1) > 0.005).mean())
    rng, cells, plc = np.random.default_rng(SEED), list(w.groupby("d").indices.values()), []
    for _ in range(N_PLACEBO):
        s = k.copy()
        for c in cells:
            s[c] = k[rng.permutation(c)]
        plc.append(errors(w, s)["centre"].sum())
    r["placebo"] = float(np.mean(plc) / old["centre"].sum())
    r["verdict"], r["failed"] = verdict(r)
    return r


def verdict(r: dict) -> tuple[str, list[str]]:
    if r["h"] in REPORT_ONLY:
        return "REPORTED", []
    if r["placebo"] < 1.0:
        return "VOID", ["a shuffled multiplier also helps"]
    if r["audited"] < 0.9:
        return "VOID", ["under 90% of rows have a recorded serve-time price"]
    new, old = r["coverage"]
    bars = {
        f"centre error <= {BAR_CENTRE} with upper bound < 1": r["centre"][0] <= BAR_CENTRE and r["centre"][2] < 1,
        "dollar error < 1": r["dollar"][0] < 1,
        "centre error against the live-venue price < 1 with upper bound < 1": r["live"][2] < 1,
        f"at least {MIN_DATE_WINS} dates won": r["wins"] >= MIN_DATE_WINS,
        f"interval score <= {BAR_SCORE} with upper bound < 1": r["score"][0] <= BAR_SCORE and r["score"][2] < 1,
        "coverage not more than 1pp below served": new >= old - COVERAGE_SLACK,
        "no tier 1-3 loses more than 3pp coverage": all(
            n >= o - TIER_SLACK for t, (_, n, o) in r["tiers"].items() if t <= 3
        ),
    }
    failed = [name for name, ok in bars.items() if not ok]
    return ("FAIL" if failed else "PASS"), failed


def render(r: dict) -> str:
    def line(name: str, v: tuple) -> str:
        return f"{name:30} {v[0]:.4f}  90% CI [{v[1]:.4f}, {v[2]:.4f}]"

    new, old = r["coverage"]
    return "\n".join(
        [
            f"h={r['h']}: {r['dates']} dates {r['first'].date()}..{r['last'].date()}, {r['rows']:,} rows, "
            f"recorded {r['audited']:.0%}, moved over 0.5% {r['moved']:.0%}",
            line("centre error vs served", r["centre"]),
            line("dollar error vs served", r["dollar"]),
            line("centre error, live price", r["live"]),
            line("same, live move (reported)", r["move"]),
            line("interval score vs served", r["score"]),
            f"dates won {r['wins']}/{r['dates']}; coverage {new:.1%} vs served {old:.1%} (dollars, target 80%)",
            *(f"  tier {t}: n={n:,} newest {a:.1%} served {b:.1%}" for t, (n, a, b) in r["tiers"].items()),
            f"placebo {r['placebo']:.4f} (must be >= 1)",
            f"verdict: {r['verdict']}" + "".join(f"\n  failed: {f}" for f in r["failed"]),
        ]
    )


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--replay", action="store_true")
    mode.add_argument("--read", action="store_true")
    ap.add_argument("--horizon", type=int, choices=HORIZONS, required=True)
    ap.add_argument("--archive-dir", type=Path, required=True)
    a = ap.parse_args(argv)
    h = a.horizon
    raw = load(a.archive_dir, h)
    seen = {d for d in raw[0]["d"].unique() if excluded_forecast_date(d) is None}
    if a.read:
        dates, have = window(seen)
        if have < WINDOW_DATES:
            print(f"h={h}: REFUSED. {have} scoreable dates on or after {WINDOW_START.date()}, need {WINDOW_DATES}.")
            return 2
        x = build(*raw)
    else:
        dates = sorted(d for d in seen if REPLAY_START <= d <= REPLAY_END)
        x = recentre(build(*raw), h)
        print("REPLAY: exploratory, dates already seen. Not the read.")
    print(render(evaluate(x, h, dates)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
