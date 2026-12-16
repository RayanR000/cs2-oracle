#!/usr/bin/env python3
"""Offline replay: does an online per-(horizon, tier) feedback factor fix served coverage?

Instrument for `docs/research/2026-12-13-tier-feedback-factor-preregistration.md`. The window,
the fit rule, the bars and the void conditions are fixed there; this script only computes the
numbers they are applied to. Read the prereg before the output. It changes no serving code.

For a horizon, on the FIRST WINDOW_DATES scoreable forecast dates >= WINDOW_START (served cohort
>= $1, documented date exclusions applied), three bands are scored in dollars against
`actual_price`:

  served     the band as published (`predicted_price_low/high`).
  tierless   the online factor pooled over tiers (lag-aware, same fit rule).
  tiered     the online factor per (horizon, tier), tiers 1-3; tiers 4-5 take the pooled factor.

FIT RULE (frozen). At forecast date t the factor for a cell is the split-conformal 0.80 quantile
(`served_recalibration._conformal_level`) of the BASE-band nonconformity score r * band_multiplier,
over rows with `resolved_at` <= t, in the cell's most recent FIT_DATES forecast dates, clamped to
[FACTOR_MIN, FACTOR_MAX] (per-tier cells: [TIER_FACTOR_MIN, FACTOR_MAX], Amendment 1). A cell under MIN_CELL_ROWS falls back to the pooled factor. Under
MIN_FEEDBACK_DATES distinct dates the band stays as published. LAG RULE: a row resolved after t
never enters the fit.

The simulated band is `mid -/+ factor * base_half`, base_half = stored half / band_multiplier.

PLACEBO. Tier labels are permuted within forecast date before fitting and applying the factors;
the gradient is still measured on the REAL tiers. If the tierless band shows a gradient to fix
(|G| > BAR_G_PP) the placebo must leave one behind, else the run is VOID, not a result.

h=3 and h=7 are primary. h=14 is scored the same way and reported. h=30 is descriptive only.

REFUSAL GUARD. A horizon with fewer than WINDOW_DATES scoreable window dates is refused: the
script prints the count and computes nothing else. One run per horizon is the protocol; the
script cannot enforce that, the prereg does. The replay never writes.

    venv/bin/python -m scripts.tier_feedback_replay --horizon 3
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

from backtest.scoring import MIN_FEEDBACK_DATES, excluded_forecast_date, price_tier
from models import serve_universe
from models.conformal import ALPHA
from models.served_recalibration import (
    FACTOR_MAX,
    FACTOR_MIN,
    _conformal_level,
    _geometry_floor,
    resolve_band_multiplier,
)

logger = logging.getLogger("tier_feedback_replay")

WINDOW_START = date(2026, 12, 14)
WINDOW_DATES = 20  # the project's MIN_HEADLINE_DATES
FIT_DATES = 7  # Amendment 2 (was 30)
MIN_CELL_ROWS = 200
TIER_FACTOR_MIN = 0.2  # Amendment 1: floor for the per-tier cells; the pooled factor keeps FACTOR_MIN (0.5)
PRIMARY_HORIZONS = (3, 7)
REPORTED_HORIZONS = (14,)
DESCRIPTIVE_HORIZONS = (30,)

TARGET_COVERAGE = 80.0
BAR_COVERAGE_PP = 3.0  # marginal and each of tiers 1-3
BAR_G_PP = 5.0  # |G| above this kills
N_BOOT = 2000
N_PLACEBO = 200
CI = 0.90
SEED = 20261213
TIERS = (1, 2, 3)
LOW_TIER, HIGH_TIER = 1, 3
SCORE_ALPHA = 0.2  # Winkler interval score at the 80% level


def _as_day(value) -> np.datetime64:
    if isinstance(value, datetime):
        value = value.date()
    return np.datetime64(value if isinstance(value, date) else str(value)[:10], "D")


# --- panel -------------------------------------------------------------------------------------


def load_panel(read: Callable[[str], list], horizon: int) -> pd.DataFrame:
    """Resolved served rows for *horizon*, one row per forecast, with the BASE-band quantities the
    replay needs. Rows with an unknown band multiplier, a degenerate half or a date before the
    band-geometry floor are dropped here, exactly as the live factor drops them."""
    floor = _geometry_floor()
    sql = (
        "SELECT o.forecast_date, o.resolved_at, o.current_price, COALESCE(o.base_price, o.current_price) AS base, "
        "o.predicted_price_low AS lo, o.predicted_price_mid AS mid, o.predicted_price_high AS hi, "
        "o.actual_price AS y, f.band_multiplier AS m "
        "FROM forecast_outcomes o LEFT JOIN item_forecasts f ON f.id = o.forecast_id "
        f"JOIN items i ON i.id = o.item_id AND {serve_universe.established_sql('i')} "
        f"WHERE o.horizon_days = {int(horizon)} AND o.actual_price IS NOT NULL AND o.resolved_at IS NOT NULL "
        "AND o.current_price >= 1 AND o.predicted_price_mid > 0"
    )
    recs = []
    for r in read(sql):
        fd = r.forecast_date
        if fd is None or excluded_forecast_date(fd) is not None:
            continue
        d = _as_day(fd)
        if floor is not None and d < np.datetime64(floor, "D"):
            continue
        m = resolve_band_multiplier(fd, None if r.m is None or pd.isna(r.m) else r.m)
        recs.append(
            (
                d,
                _as_day(r.resolved_at),
                price_tier(float(r.current_price)),
                float(r.base),
                float(r.lo),
                float(r.mid),
                float(r.hi),
                float(r.y),
                m,
            )
        )
    df = pd.DataFrame(recs, columns=["date", "resolved", "tier", "base", "lo", "mid", "hi", "y", "m"])
    if df.empty:
        return df
    above = df["y"] >= df["mid"]
    half = np.where(above, df["hi"] - df["mid"], df["mid"] - df["lo"])
    with np.errstate(divide="ignore", invalid="ignore"):
        r_pub = np.where(above, df["y"] - df["mid"], df["mid"] - df["y"]) / half
    df["r"] = r_pub * df["m"]  # score against the BASE band
    df["bh_lo"] = (df["mid"] - df["lo"]) / df["m"]
    df["bh_hi"] = (df["hi"] - df["mid"]) / df["m"]
    keep = np.isfinite(df["r"]) & (half > 0) & np.isfinite(df["m"]) & (df["base"] > 0)
    return df[keep].sort_values("date").reset_index(drop=True)


def window_dates(panel: pd.DataFrame, n: int = WINDOW_DATES, start: date = WINDOW_START) -> np.ndarray:
    """The frozen window: the first *n* distinct scoreable forecast dates >= *start*."""
    ds = np.sort(panel["date"].drop_duplicates().to_numpy().astype("datetime64[ns]"))
    return ds[ds >= np.datetime64(start, "D")][:n]


# --- the factor --------------------------------------------------------------------------------


def _quantile_factor(r: np.ndarray, floor: float = FACTOR_MIN) -> float:
    return float(np.clip(np.quantile(r, _conformal_level(r.size, ALPHA)), floor, FACTOR_MAX))


def factor_map(panel: pd.DataFrame, t, tiers: np.ndarray, *, tiered: bool) -> dict[int, float] | None:
    """Per-tier factor to apply on forecast date *t*, or None (serve the band as published).

    Only rows with `resolved <= t` are visible: the lag rule. *tiers* is the label array the cells are
    cut on (the real tiers, or a permutation of them for the placebo)."""
    vis = (panel["resolved"].to_numpy() <= t) & (panel["date"].to_numpy() < t)
    if not vis.any():
        return None
    days = np.unique(panel["date"].to_numpy()[vis])
    if days.size < MIN_FEEDBACK_DATES:
        return None
    recent = days[-FIT_DATES:]
    sel = vis & np.isin(panel["date"].to_numpy(), recent)
    r = panel["r"].to_numpy()[sel]
    pooled = _quantile_factor(r)
    out = {k: pooled for k in range(1, 6)}
    if tiered:
        tt = tiers[sel]
        for k in TIERS:
            rk = r[tt == k]
            if rk.size >= MIN_CELL_ROWS:
                out[k] = _quantile_factor(rk, TIER_FACTOR_MIN)
    return out


# --- scoring -----------------------------------------------------------------------------------


def winkler(lo: np.ndarray, hi: np.ndarray, y: np.ndarray, base: np.ndarray) -> np.ndarray:
    """Winkler interval score at the 80% level, per row, divided by base price."""
    s = (hi - lo) + (2 / SCORE_ALPHA) * np.maximum(lo - y, 0) + (2 / SCORE_ALPHA) * np.maximum(y - hi, 0)
    return s / base


def simulate(
    panel: pd.DataFrame, dates: np.ndarray, tiers: np.ndarray, *, tiered: bool
) -> tuple[np.ndarray, np.ndarray]:
    """(lo, hi) for the window rows (in `panel` order restricted to *dates*) under the online factor."""
    in_win = panel["date"].isin(dates).to_numpy()
    lo = panel["lo"].to_numpy().copy()
    hi = panel["hi"].to_numpy().copy()
    mid = panel["mid"].to_numpy()
    bh_lo, bh_hi = panel["bh_lo"].to_numpy(), panel["bh_hi"].to_numpy()
    for t in dates:
        f = factor_map(panel, t, tiers, tiered=tiered)
        if f is None:
            continue
        rows = np.flatnonzero(panel["date"].to_numpy() == t)
        fr = np.array([f[int(k)] for k in tiers[rows]])
        lo[rows] = mid[rows] - fr * bh_lo[rows]
        hi[rows] = mid[rows] + fr * bh_hi[rows]
    return lo[in_win], hi[in_win]


def _coverage(lo, hi, y, tier) -> dict:
    hit = (y >= lo) & (y <= hi)
    out = {"all": 100 * float(hit.mean())}
    for k in range(1, 6):
        out[k] = 100 * float(hit[tier == k].mean()) if (tier == k).any() else float("nan")
    return out


def _gap(cov: dict) -> float:
    return cov[HIGH_TIER] - cov[LOW_TIER]


def _block_ratio(num: np.ndarray, den: np.ndarray, day_idx: np.ndarray, n_days: int, block: int, n_boot: int, rng):
    """Moving-block bootstrap over forecast dates of sum(num)/sum(den)."""
    sn = np.bincount(day_idx, weights=num, minlength=n_days)
    sd = np.bincount(day_idx, weights=den, minlength=n_days)
    block = max(1, min(block, n_days))
    n_blocks = int(np.ceil(n_days / block))
    out = np.empty(n_boot)
    for b in range(n_boot):
        starts = rng.integers(0, n_days - block + 1, size=n_blocks)
        idx = np.concatenate([np.arange(s, s + block) for s in starts])[:n_days]
        out[b] = sn[idx].sum() / sd[idx].sum()
    return out


def interval(draws: np.ndarray, level: float = CI) -> tuple[float, float]:
    tail = (1 - level) / 2
    d = draws[np.isfinite(draws)]
    return (float(np.quantile(d, tail)), float(np.quantile(d, 1 - tail))) if d.size else (float("nan"),) * 2


# --- verdict -----------------------------------------------------------------------------------


def verdict(res: dict) -> str:
    """PASS | KILL | UNDERPOWERED | VOID for one primary horizon (the prereg's bars)."""
    gt = abs(res["g_tierless"])
    if gt > BAR_G_PP and res["placebo_abs_g_p5"] <= abs(res["g_tiered"]):
        return "VOID"
    r4_hi = res["ratio_tierless_ci"][1]
    # The tier dimension has to beat the tierless factor outright. An interval that spans 1, or sits
    # wholly above it, is a KILL (the prereg words only the spanning case; wholly-above is stricter).
    if abs(res["g_tiered"]) > BAR_G_PP or r4_hi >= 1.0:
        return "KILL"
    cov = res["cov_tiered"]
    cal_ok = all(abs(cov[k] - TARGET_COVERAGE) <= BAR_COVERAGE_PP for k in ("all", *TIERS))
    r3_hi = res["ratio_served_ci"][1]
    if cal_ok and res["ratio_served"] <= 1.0 and r3_hi < 1.0 and res["ratio_tierless"] <= 1.0 and r4_hi < 1.0:
        return "PASS"
    return "UNDERPOWERED"


def overall(verdicts: dict[int, str]) -> str:
    v = [verdicts.get(h, "MISSING") for h in PRIMARY_HORIZONS]
    if "VOID" in v:
        return "VOID"
    if "KILL" in v:
        return "KILL"
    if all(x == "PASS" for x in v):
        return "PASS"
    if "MISSING" in v:
        return "INCOMPLETE"
    return "UNDERPOWERED"


# --- driver ------------------------------------------------------------------------------------


def replay_horizon(read: Callable[[str], list], horizon: int, *, min_dates: int = WINDOW_DATES, seed: int = SEED):
    """Score one horizon. `refused` is set when the window is short. *min_dates* is for the
    synthetic tests only: the CLI never exposes it."""
    panel = load_panel(read, horizon)
    dates = window_dates(panel, min_dates) if len(panel) else np.array([], dtype="datetime64[ns]")
    if len(dates) < min_dates:
        return {"horizon": horizon, "refused": True, "dates": len(dates), "need": min_dates}
    rng = np.random.default_rng(seed)
    real = panel["tier"].to_numpy()
    in_win = panel["date"].isin(dates).to_numpy()
    win = panel[in_win]
    y, base, tier = win["y"].to_numpy(), win["base"].to_numpy(), real[in_win]
    day_idx = np.searchsorted(np.array(dates), win["date"].to_numpy())

    bands = {
        "served": (win["lo"].to_numpy(), win["hi"].to_numpy()),
        "tierless": simulate(panel, dates, real, tiered=False),
        "tiered": simulate(panel, dates, real, tiered=True),
    }
    score = {k: winkler(lo, hi, y, base) for k, (lo, hi) in bands.items()}
    cov = {k: _coverage(lo, hi, y, tier) for k, (lo, hi) in bands.items()}
    n_days = len(dates)
    r_served = _block_ratio(score["tiered"], score["served"], day_idx, n_days, horizon, N_BOOT, rng)
    r_tierless = _block_ratio(score["tiered"], score["tierless"], day_idx, n_days, horizon, N_BOOT, rng)
    r_tl_served = _block_ratio(score["tierless"], score["served"], day_idx, n_days, horizon, N_BOOT, rng)

    groups = [np.flatnonzero(panel["date"].to_numpy() == d) for d in panel["date"].unique()]
    plc = np.empty(N_PLACEBO)
    for k in range(N_PLACEBO):
        perm = real.copy()
        for g in groups:
            perm[g] = rng.permutation(real[g])
        lo, hi = simulate(panel, dates, perm, tiered=True)
        plc[k] = abs(_gap(_coverage(lo, hi, y, tier)))

    res = {
        "horizon": horizon,
        "refused": False,
        "dates": n_days,
        "rows": len(win),
        "cov_served": cov["served"],
        "cov_tierless": cov["tierless"],
        "cov_tiered": cov["tiered"],
        "g_tiered": _gap(cov["tiered"]),
        "g_tierless": _gap(cov["tierless"]),
        "ratio_served": float(score["tiered"].sum() / score["served"].sum()),
        "ratio_served_ci": interval(r_served),
        "ratio_tierless": float(score["tiered"].sum() / score["tierless"].sum()),
        "ratio_tierless_ci": interval(r_tierless),
        "ratio_tierless_vs_served": float(score["tierless"].sum() / score["served"].sum()),
        "ratio_tierless_vs_served_ci": interval(r_tl_served),
        "placebo_abs_g_mean": float(plc.mean()),
        "placebo_abs_g_p5": float(np.quantile(plc, 0.05)),
    }
    res["verdict"] = verdict(res) if horizon in PRIMARY_HORIZONS else "REPORT_ONLY"
    return res


def render(res: dict) -> str:
    h = res["horizon"]
    if res["refused"]:
        return f"h={h}: REFUSED. {res['dates']} scoreable window dates, need {res['need']}. Nothing computed."
    ci = int(CI * 100)

    def row(name, c):
        return f"{name:<9}" + "  ".join(f"{c[k]:5.1f}" for k in ("all", 1, 2, 3, 4, 5))

    lines = [
        f"h={h}: {res['dates']} dates, {res['rows']:,} rows (first {WINDOW_DATES} on or after {WINDOW_START})",
        "coverage  all    t1     t2     t3     t4     t5",
        row("served", res["cov_served"]),
        row("tierless", res["cov_tierless"]),
        row("tiered", res["cov_tiered"]),
        f"G served/tierless/tiered = {_gap(res['cov_served']):+.1f} / {res['g_tierless']:+.1f} / {res['g_tiered']:+.1f}pp",
        f"score ratio tiered/served   {res['ratio_served']:.3f}  {ci}% CI "
        f"[{res['ratio_served_ci'][0]:.3f}, {res['ratio_served_ci'][1]:.3f}]",
        f"score ratio tiered/tierless {res['ratio_tierless']:.3f}  {ci}% CI "
        f"[{res['ratio_tierless_ci'][0]:.3f}, {res['ratio_tierless_ci'][1]:.3f}]",
        f"[reported, not gated] tierless/served {res['ratio_tierless_vs_served']:.3f}  {ci}% CI "
        f"[{res['ratio_tierless_vs_served_ci'][0]:.3f}, {res['ratio_tierless_vs_served_ci'][1]:.3f}]",
        f"placebo |G| mean {res['placebo_abs_g_mean']:.1f}pp, 5th pct {res['placebo_abs_g_p5']:.1f}pp",
        f"verdict: {res['verdict']}",
    ]
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument(
        "--horizon", type=int, required=True, choices=PRIMARY_HORIZONS + REPORTED_HORIZONS + DESCRIPTIVE_HORIZONS
    )
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    from db import ops_store

    res = replay_horizon(ops_store.reader(("forecast_outcomes", "item_forecasts", "items")), args.horizon)
    print(render(res))
    return 2 if res["refused"] else 0


if __name__ == "__main__":
    sys.exit(main())
