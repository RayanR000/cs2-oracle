#!/usr/bin/env python3
"""Would serving the cross-market ask gap improve the whole h=7 / h=14 forecast on fresh dates?

Instrument for `docs/research/2026-12-27-gap-serving-preregistration.md`, the follow-up that #163
authorizes only if it passes. The shift, coefficients, window and bars are fixed there.

    --replay    score forecast dates REPLAY_START..REPLAY_END (exploratory, already seen)
    --fit-bids  print the bid coefficients fitted on dates up to FIT_END (how BID_COEF was made)
    --read      score the first WINDOW_DATES scoreable dates on or after WINDOW_START. Needs the saved
                output of a PASSING #163 read at the same horizon; refuses otherwise. One run.

DATA is a `price-archive` directory extracted from origin/main of the data repo. Never writes.

    venv/bin/python -m scripts.gap_serving_read --read --horizon 7 --first-read FILE --archive-dir DATA
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent.parent))

from backtest.scoring import excluded_forecast_date, interval_score, price_tier
from db import ops_store
from db.archive import prices_relation

from scripts.cross_market_gap_read import HORIZONS, MIN_BASE, SOURCES, load_artifact
from scripts.learned_band_h3_read import BID, LIVE, MIN_LIVE, ratio_ci

ARTIFACT = Path(__file__).parents[2] / "docs/research/artifacts/cross-market-gap-2026-12-11"
MAX_QUOTE_AGE_H = 30  # a day's quotes normally arrive 23-29 h after its 00:00 UTC, before the forecast
FIT_START, FIT_END = pd.Timestamp("2026-08-07"), pd.Timestamp("2026-11-26")
FIT_RESOLVED_BY = pd.Timestamp("2026-12-11")
REPLAY_START, REPLAY_END = pd.Timestamp("2026-10-01"), pd.Timestamp("2026-12-03")
WINDOW_START, WINDOW_DATES = pd.Timestamp("2026-12-28"), 20
BID_COEF = {7: (0.0577, 0.0659), 14: (0.0827, 0.0634)}  # (bid gap, 3-day bid change), on top of the gap
CLIP = 1.0
N_PLACEBO, SEED = 200, 20261227
BAR_CENTRE, BAR_SCORE, MIN_DATE_WINS = 0.99, 0.99, 13
TARGET, COVERAGE_SLACK, TIER_SLACK = 0.80, 0.01, 0.03


# --- data --------------------------------------------------------------------------------------


def load(archive_dir: Path) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """(outcomes, median ask per item-day, venue quotes). The bid is asked for by name; the outcome
    panel already carries the universe rules."""
    archive_dir = Path(archive_dir)
    rows = ops_store.reader(("forecast_outcomes",), root=archive_dir / "ops")(
        "SELECT item_slug, forecast_date, horizon_days, base_price, predicted_price_low, predicted_price_mid, "
        "predicted_price_high, actual_price, resolved_at FROM forecast_outcomes "
        f"WHERE horizon_days IN {HORIZONS} AND base_price >= {MIN_BASE} AND actual_price > 0 "
        f"AND predicted_price_mid > 0 AND item_slug IS NOT NULL AND forecast_date >= DATE '{FIT_START.date()}'"
    )
    out = pd.DataFrame(rows, columns=["s", "d", "h", "b", "lo", "m", "hi", "a", "resolved_at"])
    con = duckdb.connect()
    con.register("slugs", out[["s"]].drop_duplicates())
    supply = f"read_parquet('{archive_dir / 'supply-20[0-9][0-9]-[0-9][0-9].parquet'}', union_by_name = true)"
    asks = con.sql(
        f"SELECT item_slug AS s, snapshot_day AS d, median(min_ask) AS ask FROM {supply} JOIN slugs ON item_slug = s "
        f"WHERE min_ask > 0 AND source IN {SOURCES} AND "
        f"epoch(collected_at) - epoch(CAST(snapshot_day AS TIMESTAMP)) <= {MAX_QUOTE_AGE_H * 3600} GROUP BY 1, 2"
    ).df()
    names = ", ".join(f"'aggregator_{v}'" for v in (*LIVE, BID))
    rel = prices_relation(con, archive_dir, ["item_slug", "day", "source", "mean_price"], f"source IN ({names})")
    quotes = con.sql(
        "SELECT item_slug AS s, day AS d, replace(source, 'aggregator_', '') AS v, median(mean_price) AS p "
        f"FROM {rel} JOIN slugs ON item_slug = s WHERE mean_price > 0 AND day >= DATE '2026-08-01' GROUP BY 1, 2, 3"
    ).df()
    for f in (out, asks, quotes):
        f["d"] = pd.to_datetime(f["d"]).astype("datetime64[ns]")
    out["resolved_at"] = pd.to_datetime(out["resolved_at"])
    return out, asks, quotes


def prepare(out: pd.DataFrame, asks: pd.DataFrame, quotes: pd.DataFrame) -> pd.DataFrame:
    """One row per scoreable (item, date, horizon). Every signal is taken relative to the day's mean item,
    and a missing one is 0, i.e. no shift."""
    x = out[out["d"].map(lambda d: excluded_forecast_date(d) is None)].merge(asks, on=["s", "d"], how="left")
    bid = quotes[quotes["v"] == BID][["s", "d", "p"]]
    live = quotes[quotes["v"].isin(LIVE)].groupby(["s", "d"])["p"].agg(["median", "count"]).reset_index()
    live = live[live["count"] >= MIN_LIVE][["s", "d", "median"]]

    def join(f: pd.DataFrame, name: str, lag: pd.Series | int) -> None:
        key = pd.DataFrame({"s": x["s"], "d": x["d"] + pd.to_timedelta(lag, unit="D")})
        x[name] = key.merge(f.set_axis(["s", "d", name], axis=1), on=["s", "d"], how="left")[name].to_numpy()

    join(bid, "bid", 0)
    join(bid, "bid3", -3)
    join(live, "live0", 0)
    join(live, "live1", x["h"])
    raw = {"g": x["ask"] / x["b"], "bg": x["bid"] / x["b"], "bc": x["bid"] / x["bid3"]}
    for k, ratio in raw.items():
        v = np.log(ratio.astype(float))
        x[k] = (v - v.groupby([x["h"], x["d"]]).transform("mean")).fillna(0.0)
    x["y"], x["y_live"] = x["a"] / x["b"], x["live1"] / x["live0"]
    x["tier"] = x["b"].map(price_tier).clip(upper=4)
    return x


def fit_bids(x: pd.DataFrame, beta: float, h: int) -> tuple[float, float]:
    """Least squares of what the gap shift leaves over on the two bid signals."""
    t = x[(x["h"] == h) & x["d"].between(FIT_START, FIT_END) & (x["resolved_at"] <= FIT_RESOLVED_BY)]
    left = (np.log(t["a"] / t["m"]) - beta * t["g"]).clip(-CLIP, CLIP)
    coef = np.linalg.lstsq(t[["bg", "bc"]].clip(-CLIP, CLIP).to_numpy(), left.to_numpy(), rcond=None)[0]
    return float(coef[0]), float(coef[1])


# --- read --------------------------------------------------------------------------------------


def first_read_passed(text: str, h: int) -> bool:
    """True only for the saved output of a #163 read at *h* that ran and passed."""
    return bool(re.search(rf"^h={h}: \d+ window dates", text, re.M) and re.search(r"^verdict: PASS\s*$", text, re.M))


def window(dates) -> tuple[list, int]:
    have = sorted(d for d in set(dates) if d >= WINDOW_START)
    return have[:WINDOW_DATES], len(have)


def errors(w: pd.DataFrame, factor) -> dict[str, np.ndarray]:
    """Per-row losses, per dollar of base price, with the served centre and both edges times *factor*."""
    lo, m, hi = (w[k].to_numpy() / w["b"].to_numpy() * factor for k in ("lo", "m", "hi"))
    y = w["y"].to_numpy()
    return {
        "centre": np.abs(y - m),
        "dollar": np.abs(y - m) * w["b"].to_numpy(),
        "live": np.abs(w["y_live"].to_numpy() - m),
        "score": np.asarray(interval_score(lo, hi, y)),
        "hit": (y >= lo) & (y <= hi),
    }


def evaluate(x: pd.DataFrame, h: int, dates: list, beta: float, bids: tuple[float, float]) -> dict:
    w = x[(x["h"] == h) & x["d"].isin(dates)].reset_index(drop=True)
    g = w["g"].to_numpy()
    old, new = errors(w, 1.0), errors(w, np.exp(beta * g))
    r: dict = {"h": h, "dates": len(dates), "rows": len(w), "first": min(dates), "last": max(dates), "beta": beta}
    r |= {k: ratio_ci(new[k], old[k], w["d"]) for k in ("centre", "dollar", "score")}
    v = w["y_live"].notna().to_numpy()
    r["live"], r["live_rows"] = ratio_ci(new["live"][v], old["live"][v], w["d"][v]), float(v.mean())
    day = pd.DataFrame({"d": w["d"], "n": new["centre"], "o": old["centre"]}).groupby("d").sum()
    r["wins"] = int((day["n"] < day["o"]).sum())
    r["coverage"] = (float(new["hit"].mean()), float(old["hit"].mean()))
    r["tiers"] = {
        int(t): (len(i), float(new["hit"][i].mean()), float(old["hit"][i].mean()))
        for t, i in w.groupby("tier").indices.items()
    }
    r["quoted"] = float(w["ask"].notna().mean())
    rng, cells, plc = np.random.default_rng(SEED), list(w.groupby("d").indices.values()), []
    for _ in range(N_PLACEBO):
        s = g.copy()
        for c in cells:
            s[c] = g[rng.permutation(c)]
        plc.append(errors(w, np.exp(beta * s))["centre"].sum())
    r["placebo"] = float(np.mean(plc) / old["centre"].sum())
    shift = w[["bg", "bc"]].clip(-CLIP, CLIP).to_numpy() @ np.asarray(bids)
    both = errors(w, np.exp(beta * g + shift))
    r["bids"] = {k: ratio_ci(both[k], new[k], w["d"]) for k in ("centre", "score")}
    r["verdict"], r["failed"] = verdict(r)
    return r


def verdict(r: dict) -> tuple[str, list[str]]:
    if r["placebo"] < 1.0:
        return "VOID", ["a shuffled gap also helps"]
    new, old = r["coverage"]
    bars = {
        f"centre error <= {BAR_CENTRE} with upper bound < 1": r["centre"][0] <= BAR_CENTRE and r["centre"][2] < 1,
        "dollar error < 1": r["dollar"][0] < 1,
        f"at least {MIN_DATE_WINS} dates won": r["wins"] >= MIN_DATE_WINS,
        f"interval score <= {BAR_SCORE} with upper bound < 1": r["score"][0] <= BAR_SCORE and r["score"][2] < 1,
        "centre error < 1 on live venues": r["live"][0] < 1,
        "coverage no further from 80% than served, within 1pp": abs(new - TARGET) <= abs(old - TARGET) + COVERAGE_SLACK,
        "no tier 1-3 loses more than 3pp coverage": all(
            n >= o - TIER_SLACK for t, (_, n, o) in r["tiers"].items() if t <= 3
        ),
    }
    failed = [k for k, ok in bars.items() if not ok]
    return ("FAIL" if failed else "PASS"), failed


def render(r: dict) -> str:
    def line(name: str, v: tuple) -> str:
        return f"{name:34} {v[0]:.4f}  90% CI [{v[1]:.4f}, {v[2]:.4f}]"

    new, old = r["coverage"]
    return "\n".join(
        [
            f"h={r['h']}: {r['dates']} dates {r['first'].date()}..{r['last'].date()}, {r['rows']:,} rows, "
            f"beta {r['beta']:.3f}, quoted {r['quoted']:.0%}",
            line("centre error vs served", r["centre"]),
            line("dollar error vs served", r["dollar"]),
            line("interval score vs served", r["score"]),
            line(f"centre error, live ({r['live_rows']:.0%} rows)", r["live"]),
            f"dates won {r['wins']}/{r['dates']}; coverage {new:.1%} vs served {old:.1%} (target 80%)",
            *(f"  tier {t}: n={n:,} shifted {a:.1%} served {b:.1%}" for t, (n, a, b) in r["tiers"].items()),
            f"placebo {r['placebo']:.4f} (must be >= 1)",
            line("bids on top, centre (reported)", r["bids"]["centre"]),
            line("bids on top, score (reported)", r["bids"]["score"]),
            f"verdict: {r['verdict']}" + "".join(f"\n  failed: {k}" for k in r["failed"]),
        ]
    )


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    mode = ap.add_mutually_exclusive_group(required=True)
    for m in ("--replay", "--fit-bids", "--read"):
        mode.add_argument(m, action="store_true")
    ap.add_argument("--horizon", type=int, choices=HORIZONS, required=True)
    ap.add_argument("--archive-dir", type=Path, required=True)
    ap.add_argument("--first-read", type=Path, help="saved output of the passing #163 read at this horizon")
    a = ap.parse_args(argv)
    h = a.horizon
    if a.read and not (a.first_read and first_read_passed(a.first_read.read_text(), h)):
        print(f"REFUSED: needs the saved output of a passing #163 read at h={h}. Nothing computed.")
        return 2
    raw = load(a.archive_dir)
    seen = {d for d in raw[0].loc[raw[0]["h"] == h, "d"].unique() if excluded_forecast_date(d) is None}
    dates, have = window(seen)
    if a.read and have < WINDOW_DATES:
        print(f"REFUSED: {have} scoreable dates on or after {WINDOW_START.date()}, need {WINDOW_DATES}.")
        return 2
    x, beta = prepare(*raw), load_artifact(ARTIFACT)["beta"][str(h)]
    if a.fit_bids:
        print(f"h={h}: bid coefficients {fit_bids(x, beta, h)}")
        return 0
    if a.replay:
        dates = sorted(d for d in seen if REPLAY_START <= d <= REPLAY_END)
        print("REPLAY: exploratory, dates already seen. Not the read.")
    print(render(evaluate(x, h, dates, beta, BID_COEF[h])))
    return 0


if __name__ == "__main__":
    sys.exit(main())
