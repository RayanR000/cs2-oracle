#!/usr/bin/env python3
"""Does widening the served band on a market-wide volatility jump fix post-shift coverage?

Instrument for `docs/research/2026-12-17-market-vol-widening-preregistration.md`. The signal, the
window, the bars and the verdict rules are fixed there; this script only computes the numbers they
are applied to. Read the prereg before the output.

Per horizon, on the FIRST WINDOW_DATES scoreable forecast dates >= WINDOW_START (served cohort
base price >= $1, documented date exclusions applied, no sampling):

  signal   rel_t = M_t / median(M_{t-60..t-1}), M_t = cross-item median of fast/slow EWMA volatility,
           from prices on or before t only. A date is signal-high when rel_t > SIGNAL_HIGH.
  band     the served band widened about its midpoint by clip(rel_t, 1.0, 1.6). Never narrower. Shadow only.

REFUSAL GUARD. A horizon with fewer than WINDOW_DATES scoreable window dates is refused: the script
prints its date count and computes nothing else. The window is the FIRST dates, so a re-run returns
the same answer and later dates never enter it. `--extend` widens the window once, to 2x
WINDOW_DATES, and only the prereg's INCONCLUSIVE rule (fewer than MIN_HIGH_DATES signal-high dates)
authorizes it. The read never writes.

    venv/bin/python -m scripts.vol_widening_read --horizon 3
"""

from __future__ import annotations

import argparse
import logging
import sys
from collections.abc import Callable
from datetime import date, datetime
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent.parent))

from backtest.scoring import excluded_forecast_date

logger = logging.getLogger("vol_widening_read")

WINDOW_START = date(2026, 12, 18)
WINDOW_DATES = 20
PRIMARY_HORIZONS = (3, 7)
REPORTED_HORIZONS = (14,)
MIN_BASE_PRICE = 1.0
ALPHA = 0.20  # Winkler alpha; nominal coverage 80%
TARGET = 0.80
ALPHA_FAST, ALPHA_SLOW = 0.06, 0.015
MIN_FAST, MIN_SLOW = 20, 40
BASELINE_DAYS, BASELINE_MIN = 60, 30
SIGNAL_HIGH = 1.3
SCALE_FLOOR, SCALE_CAP = 1.0, 1.6
MIN_HIGH_DATES = 7
CI = 0.90
N_BOOT = 2000
SEED = 20261217

COVERAGE_TOL_PP = 3.0
CLOSER_BY_PP = 4.0
BAR_COST_UPPER = 1.02
BAR_CALM_POINT = 1.01
FILL_LIMIT_DAYS = 3


# --- signal ------------------------------------------------------------------------------------


def compute_rel(prices: pd.DataFrame) -> pd.Series:
    """rel_t for every day in *prices* (index = day, columns = item, values = daily price).

    Uses only data on or before each day: EWMAs are causal, and the baseline is the median of the
    PREVIOUS BASELINE_DAYS values of M (shifted by one). A test fails if a later price changes rel_t.
    """
    px = prices.sort_index().asfreq("D").ffill(limit=FILL_LIMIT_DAYS)
    lr = np.log(px).diff()
    sq = lr**2
    fast = np.sqrt(sq.ewm(alpha=ALPHA_FAST, min_periods=MIN_FAST, ignore_na=True).mean())
    slow = np.sqrt(sq.ewm(alpha=ALPHA_SLOW, min_periods=MIN_SLOW, ignore_na=True).mean())
    m = (fast / slow).where(px >= MIN_BASE_PRICE).median(axis=1)
    base = m.rolling(BASELINE_DAYS, min_periods=BASELINE_MIN).median().shift(1)
    return (m / base).rename("rel")


def scale_from_rel(rel: np.ndarray | pd.Series) -> np.ndarray:
    return np.clip(np.asarray(rel, dtype=float), SCALE_FLOOR, SCALE_CAP)


def widen(lo: np.ndarray, hi: np.ndarray, scale: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    mid = (lo + hi) / 2.0
    half = (hi - lo) / 2.0 * scale
    return mid - half, mid + half


def interval_score(lo, hi, y, base, alpha: float = ALPHA):
    lo, hi, y, base = (np.asarray(a, dtype=float) for a in (lo, hi, y, base))
    return ((hi - lo) + (2 / alpha) * np.maximum(lo - y, 0) + (2 / alpha) * np.maximum(y - hi, 0)) / base


# --- data --------------------------------------------------------------------------------------


def _as_date(value) -> date | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return datetime.fromisoformat(str(value)[:10]).date()


def load_price_panel(archive_dir: Path | None = None) -> pd.DataFrame:
    """Daily median across spot sources (not `aggregator_sync`), through `prices_relation` with the universe filter."""
    import duckdb
    from db.archive import prices_relation
    from models.item_parser import archive_universe_sql_filter

    con = duckdb.connect()
    rel = prices_relation(
        con,
        archive_dir,
        columns=["item_slug", "day", "source", "mean_price"],
        where=f"mean_price > 0 AND source <> 'aggregator_sync' AND {archive_universe_sql_filter()}",
    )
    df = con.sql(f"SELECT item_slug, day, median(mean_price) AS p FROM {rel} GROUP BY 1, 2").df()
    df["day"] = pd.to_datetime(df["day"])
    return df.pivot(index="day", columns="item_slug", values="p")


def load_panel(read: Callable[[str], list], horizon: int, *, window_start: date = WINDOW_START) -> pd.DataFrame:
    """Scoreable served rows for *horizon*: date, base, lo, hi, y."""
    rows = read(
        "SELECT forecast_date, COALESCE(base_price, current_price) AS base, "
        "predicted_price_low AS lo, predicted_price_high AS hi, actual_price AS y "
        f"FROM forecast_outcomes WHERE horizon_days = {int(horizon)} AND actual_price IS NOT NULL "
        "AND COALESCE(base_price, current_price) >= 1 AND predicted_price_low IS NOT NULL"
    )
    recs = []
    for r in rows:
        d = _as_date(r.forecast_date)
        if d is None or d < window_start or excluded_forecast_date(d) is not None:
            continue
        recs.append((d, float(r.base), float(r.lo), float(r.hi), float(r.y)))
    return pd.DataFrame(recs, columns=["date", "base", "lo", "hi", "y"])


def first_dates(panel: pd.DataFrame, n: int) -> pd.DataFrame:
    keep = sorted(panel["date"].unique())[:n]
    return panel[panel["date"].isin(keep)].reset_index(drop=True)


# --- scoring -----------------------------------------------------------------------------------


def score_panel(panel: pd.DataFrame, rel: pd.Series) -> pd.DataFrame:
    """Per-date table: rel, signal-high flag, rows, served and challenger coverage hits and interval scores."""
    p = panel.copy()
    p["rel"] = rel.reindex(pd.to_datetime(p["date"])).to_numpy()
    p = p[p["rel"].notna()].copy()
    clo, chi = widen(p["lo"].to_numpy(), p["hi"].to_numpy(), scale_from_rel(p["rel"]))
    p["s_hit"] = ((p["y"] >= p["lo"]) & (p["y"] <= p["hi"])).astype(float)
    p["c_hit"] = ((p["y"] >= clo) & (p["y"] <= chi)).astype(float)
    p["s_is"] = interval_score(p["lo"], p["hi"], p["y"], p["base"])
    p["c_is"] = interval_score(clo, chi, p["y"], p["base"])
    return p


def per_date(p: pd.DataFrame) -> pd.DataFrame:
    g = p.groupby("date").agg(
        rel=("rel", "first"),
        n=("y", "size"),
        s_hit=("s_hit", "mean"),
        c_hit=("c_hit", "mean"),
        s_is=("s_is", "mean"),
        c_is=("c_is", "mean"),
    )
    g["high"] = g["rel"] > SIGNAL_HIGH
    return g


def _ratio(d: pd.DataFrame) -> float:
    return float(d["c_is"].mean() / d["s_is"].mean()) if len(d) else float("nan")


def block_bootstrap_ratio(d: pd.DataFrame, block: int, n_boot: int, rng: np.random.Generator) -> np.ndarray:
    n = len(d)
    block = max(1, min(block, n))
    n_blocks = int(np.ceil(n / block))
    c, s = d["c_is"].to_numpy(), d["s_is"].to_numpy()
    out = np.empty(n_boot)
    for b in range(n_boot):
        starts = rng.integers(0, n - block + 1, size=n_blocks)
        idx = np.concatenate([np.arange(a, a + block) for a in starts])[:n]
        out[b] = c[idx].mean() / s[idx].mean()
    return out


def interval(draws: np.ndarray, level: float = CI) -> tuple[float, float]:
    tail = (1 - level) / 2
    f = draws[np.isfinite(draws)]
    if f.size == 0:
        return float("nan"), float("nan")
    return float(np.quantile(f, tail)), float(np.quantile(f, 1 - tail))


def pooled_coverage(p: pd.DataFrame, high: bool) -> tuple[float, float, int]:
    """Row-pooled (served, challenger) coverage in % on signal-high (or calm) dates, and the row count."""
    sub = p[(p["rel"] > SIGNAL_HIGH) == high]
    if sub.empty:
        return float("nan"), float("nan"), 0
    return 100 * float(sub["s_hit"].mean()), 100 * float(sub["c_hit"].mean()), len(sub)


def verdict(n_high: int, s_cov: float, c_cov: float, ratio_lo: float, ratio_hi: float, calm_ratio: float) -> str:
    """PASS | KILL | NOT_PASS | INCONCLUSIVE for one primary horizon (the prereg's bars)."""
    if n_high < MIN_HIGH_DATES:
        return "INCONCLUSIVE"
    closer = abs(c_cov - 100 * TARGET) < abs(s_cov - 100 * TARGET)
    if not closer or ratio_lo > BAR_COST_UPPER:
        return "KILL"
    bar1 = (
        abs(c_cov - 100 * TARGET) <= COVERAGE_TOL_PP
        or (abs(s_cov - 100 * TARGET) - abs(c_cov - 100 * TARGET)) >= CLOSER_BY_PP
    )
    bar2 = ratio_hi <= BAR_COST_UPPER
    bar3 = calm_ratio <= BAR_CALM_POINT
    return "PASS" if (bar1 and bar2 and bar3) else "NOT_PASS"


def overall(primary: dict[int, str]) -> str:
    """Overall verdict across both primary horizons: both PASS; either KILL; either INCONCLUSIVE; else UNDERPOWERED."""
    v = [primary[h] for h in PRIMARY_HORIZONS]
    if all(x == "PASS" for x in v):
        return "PASS"
    if any(x == "KILL" for x in v):
        return "KILL"
    if any(x == "INCONCLUSIVE" for x in v):
        return "INCONCLUSIVE"
    return "UNDERPOWERED"


def read_horizon(
    read: Callable[[str], list],
    prices: pd.DataFrame,
    horizon: int,
    *,
    extend: bool = False,
    min_dates: int = WINDOW_DATES,
    seed: int = SEED,
) -> dict:
    """Score one horizon. `refused` is set when the window is short. *min_dates* is for the tests only."""
    n_window = min_dates * (2 if extend else 1)
    panel = load_panel(read, horizon)
    n_dates = panel["date"].nunique() if len(panel) else 0
    if n_dates < n_window:
        return {"horizon": horizon, "refused": True, "dates": int(n_dates), "need": n_window}
    panel = first_dates(panel, n_window)
    p = score_panel(panel, compute_rel(prices))
    d = per_date(p)
    out = {"horizon": horizon, "refused": False, "dates": len(d), "n_high": int(d["high"].sum()), "table": d}
    s_hi, c_hi, n_hi = pooled_coverage(p, True)
    s_lo, c_lo, _ = pooled_coverage(p, False)
    out.update(s_cov_high=s_hi, c_cov_high=c_hi, rows_high=n_hi, s_cov_calm=s_lo, c_cov_calm=c_lo)
    rng = np.random.default_rng(seed)
    draws = block_bootstrap_ratio(d, horizon, N_BOOT, rng)
    lo, hi = interval(draws)
    out.update(ratio=_ratio(d), ratio_ci=(lo, hi), calm_ratio=_ratio(d[~d["high"]]))
    if horizon in PRIMARY_HORIZONS:
        out["verdict"] = verdict(out["n_high"], s_hi, c_hi, lo, hi, out["calm_ratio"])
    else:
        out["verdict"] = "REPORT_ONLY"
    return out


def render(res: dict) -> str:
    h = res["horizon"]
    if res["refused"]:
        return f"h={h}: REFUSED. {res['dates']} scoreable window dates, need {res['need']}. Nothing computed."
    lines = [
        f"h={h}: {res['dates']} dates (first on or after {WINDOW_START}); {res['n_high']} signal-high (rel > {SIGNAL_HIGH})",
        f"signal-high rows {res['rows_high']}: coverage served {res['s_cov_high']:.1f}% -> challenger {res['c_cov_high']:.1f}%",
        f"calm coverage: served {res['s_cov_calm']:.1f}% -> challenger {res['c_cov_calm']:.1f}%",
        f"interval-score ratio (challenger / served) {res['ratio']:.3f}  {int(CI * 100)}% CI "
        f"[{res['ratio_ci'][0]:.3f}, {res['ratio_ci'][1]:.3f}]; calm-date ratio {res['calm_ratio']:.3f}",
        f"verdict: {res['verdict']}",
    ]
    if res["n_high"] < MIN_HIGH_DATES and res["verdict"] == "INCONCLUSIVE":
        lines.append(f"fewer than {MIN_HIGH_DATES} signal-high dates: the prereg allows ONE extension (--extend).")
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--horizon", type=int, required=True, choices=PRIMARY_HORIZONS + REPORTED_HORIZONS)
    ap.add_argument("--extend", action="store_true", help="the one prereg-authorized extension to 2x the window")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    from db import ops_store

    res = read_horizon(ops_store.reader(("forecast_outcomes",)), load_price_panel(), args.horizon, extend=args.extend)
    print(render(res))
    return 2 if res["refused"] else 0


if __name__ == "__main__":
    sys.exit(main())
