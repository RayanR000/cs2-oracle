#!/usr/bin/env python3
"""Do new releases get a better h=3 range from their own width factor?

Instrument for `docs/research/2026-12-30-new-release-width-preregistration.md`. The rule, window and
bars are fixed there. New releases (items that are not `is_backfilled`) are served at h=3 on the width
factor of established items. The arm rescales their served band to a factor fitted on their own last
FIT_DATES resolved forecast dates, all price tiers pooled.

    --replay   score forecast dates up to REPLAY_END (exploratory, already seen)
    --read     score the first WINDOW_DATES scoreable dates on or after WINDOW_START; refuses before
               that many exist. One run.

DATA is a `price-archive` directory extracted from origin/main of the data repo. Never writes.

    venv/bin/python -m scripts.new_release_width_read --read --archive-dir DATA
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent.parent))

from backtest.scoring import excluded_forecast_date, interval_score, price_tier
from db import ops_store
from models.serve_universe import established_sql
from models.served_recalibration import ALPHA, _conformal_level, resolve_band_multiplier

from scripts.learned_band_h3_read import ratio_ci

HORIZON = 3
WINDOW_START, WINDOW_DATES = pd.Timestamp("2026-12-31"), 20
REPLAY_END = pd.Timestamp("2026-12-26")
FIT_DATES, FACTOR_FLOOR, FACTOR_CAP = 7, 0.4, 2.0
FLAT = 1.5  # the control: the same served band, always this much wider
BAR_SCORE, TIER_SLACK = 0.97, 0.03
MIN_ROWS_PER_DATE, MAX_UNKNOWN = 100, 0.05


def load(archive_dir: Path) -> pd.DataFrame:
    """Resolved h=3 rows for new releases at $1 and up."""
    rows = ops_store.reader(("forecast_outcomes", "item_forecasts", "items"), root=Path(archive_dir) / "ops")(
        "SELECT o.forecast_date, o.resolved_at, o.current_price, o.base_price, o.actual_price, "
        "o.predicted_price_low, o.predicted_price_mid, o.predicted_price_high, f.band_multiplier "
        "FROM forecast_outcomes o LEFT JOIN item_forecasts f ON f.id = o.forecast_id "
        f"JOIN items i ON i.id = o.item_id AND NOT coalesce({established_sql('i')}, false) "
        f"WHERE o.horizon_days = {HORIZON} AND o.in_interval IS NOT NULL AND o.resolved_at IS NOT NULL "
        "AND o.current_price >= 1 AND o.base_price > 0 AND o.actual_price > 0 AND o.predicted_price_mid > 0"
    )
    return pd.DataFrame(rows, columns=["d", "resolved", "q", "b", "a", "lo", "m", "hi", "mult"])


def build(raw: pd.DataFrame) -> pd.DataFrame:
    """Band and outcome as returns (the basis of `in_interval`), plus `r`, the factor that just covers the row."""
    x = raw[[excluded_forecast_date(d) is None for d in raw["d"]]].copy()
    for c in ("q", "b", "a", "lo", "m", "hi"):
        x[c] = x[c].astype(float)
    x["mult"] = [resolve_band_multiplier(d, None if pd.isna(k) else k) for d, k in zip(x["d"], x["mult"])]
    x["d"] = pd.to_datetime(x["d"]).astype("datetime64[ns]")
    x["resolved"] = pd.to_datetime(x["resolved"]).dt.tz_localize(None).dt.normalize()
    x["tier"] = [price_tier(p) for p in x["q"]]
    y = x["a"] / x["b"]
    x = x.assign(y=y, lo=x["lo"] / x["q"], m=x["m"] / x["q"], hi=x["hi"] / x["q"])
    half = np.where(x["y"] >= x["m"], x["hi"] - x["m"], x["m"] - x["lo"])
    with np.errstate(divide="ignore", invalid="ignore"):
        x["r"] = (x["y"] - x["m"]).abs() / half * x["mult"]
    return x.reset_index(drop=True)


def factors(x: pd.DataFrame) -> dict:
    """{forecast date: own factor}. A row is visible only if it resolved on an earlier day than the
    forecast. Dates with fewer than FIT_DATES visible dates are left out and keep the served band."""
    usable, out = x[np.isfinite(x["r"])], {}
    for d in sorted(x["d"].unique()):
        seen = usable[(usable["d"] < d) & (usable["resolved"] < d)]
        days = np.sort(seen["d"].unique())[-FIT_DATES:]
        if len(days) == FIT_DATES:
            r = seen.loc[seen["d"].isin(days), "r"].to_numpy()
            out[d] = float(np.clip(np.quantile(r, _conformal_level(r.size, ALPHA)), FACTOR_FLOOR, FACTOR_CAP))
    return out


def band(w: pd.DataFrame, scale) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(score, hit, width) of the served band scaled about its centre."""
    lo = (w["m"] - (w["m"] - w["lo"]) * scale).to_numpy()
    hi = (w["m"] + (w["hi"] - w["m"]) * scale).to_numpy()
    y = w["y"].to_numpy()
    return interval_score(lo, hi, y), (y >= lo) & (y <= hi), hi - lo


def evaluate(x: pd.DataFrame, dates: list) -> dict:
    """*x* holds every date, because the factor needs the earlier ones; only *dates* are scored."""
    own = x["d"].map(factors(x))
    w = x.assign(scale=(own / x["mult"]).fillna(1.0), own=own)
    w = w[w["d"].isin(dates)].reset_index(drop=True)
    arms = {"own": band(w, w["scale"]), "served": band(w, 1.0), "flat": band(w, FLAT)}
    r: dict = {"dates": len(dates), "rows": len(w), "first": min(dates), "last": max(dates)}
    r["unknown"] = float(w["own"].isna().mean() if len(w) else 1.0) + float(w["mult"].isna().mean())
    r["served"] = ratio_ci(arms["own"][0], arms["served"][0], w["d"])
    r["flat"] = ratio_ci(arms["own"][0], arms["flat"][0], w["d"])
    r["coverage"] = {a: float(v[1].mean()) for a, v in arms.items()}
    r["width"] = {a: float(np.median(v[2])) for a, v in arms.items()}
    r["tiers"] = {
        int(t): (len(i), float(arms["own"][1][i].mean()), float(arms["served"][1][i].mean()))
        for t, i in w.groupby("tier").indices.items()
    }
    r["factor"] = (float(w["own"].min()), float(w["own"].median()), float(w["own"].max()))
    r["verdict"], r["failed"] = verdict(r)
    return r


def verdict(r: dict) -> tuple[str, list[str]]:
    if r["rows"] < MIN_ROWS_PER_DATE * r["dates"]:
        return "VOID", [f"under {MIN_ROWS_PER_DATE} rows per date"]
    if r["unknown"] > MAX_UNKNOWN:
        return "VOID", [f"over {MAX_UNKNOWN:.0%} of rows have no known factor"]
    cov = r["coverage"]
    bars = {
        f"interval score vs served <= {BAR_SCORE} with upper bound < 1": r["served"][0] <= BAR_SCORE
        and r["served"][2] < 1,
        f"interval score better than the served band x{FLAT}": r["flat"][0] < 1,
        "coverage closer to 80% than served": abs(cov["own"] - (1 - ALPHA)) < abs(cov["served"] - (1 - ALPHA)),
        "no tier 1-3 loses more than 3pp coverage": all(
            n >= o - TIER_SLACK for t, (_, n, o) in r["tiers"].items() if 1 <= t <= 3
        ),
    }
    failed = [name for name, ok in bars.items() if not ok]
    return ("FAIL" if failed else "PASS"), failed


def render(r: dict) -> str:
    def line(name: str, v: tuple) -> str:
        return f"{name:28} {v[0]:.4f}  90% CI [{v[1]:.4f}, {v[2]:.4f}]"

    return "\n".join(
        [
            f"h={HORIZON}, new releases: {r['dates']} dates {r['first'].date()}..{r['last'].date()}, {r['rows']:,} rows",
            line("interval score vs served", r["served"]),
            line(f"interval score vs x{FLAT}", r["flat"]),
            *(f"  {a:7} coverage {c:.1%}, median width {r['width'][a]:.1%}" for a, c in r["coverage"].items()),
            *(f"  tier {t}: n={n:,} own {a:.1%} served {b:.1%}" for t, (n, a, b) in r["tiers"].items()),
            "own factor min / median / max: {:.2f} / {:.2f} / {:.2f}".format(*r["factor"]),
            f"verdict: {r['verdict']}" + "".join(f"\n  failed: {f}" for f in r["failed"]),
        ]
    )


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--replay", action="store_true")
    mode.add_argument("--read", action="store_true")
    ap.add_argument("--start", type=pd.Timestamp, default=None, help="replay only: first date")
    ap.add_argument("--end", type=pd.Timestamp, default=REPLAY_END, help="replay only: last date")
    ap.add_argument("--archive-dir", type=Path, required=True)
    a = ap.parse_args(argv)
    x = build(load(a.archive_dir))
    if a.read:
        have = sorted(d for d in x["d"].unique() if d >= WINDOW_START)
        if len(have) < WINDOW_DATES:
            print(f"REFUSED. {len(have)} scoreable dates on or after {WINDOW_START.date()}, need {WINDOW_DATES}.")
            return 2
        dates = have[:WINDOW_DATES]
    else:
        end = min(a.end, REPLAY_END)
        dates = [d for d in sorted(factors(x)) if d <= end and (a.start is None or d >= a.start)]
        print("REPLAY: exploratory, dates already seen. Not the read.")
    print(render(evaluate(x, dates)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
