#!/usr/bin/env python3
"""Does lag-aware bias-corrected ACI (BC-ACI) improve the served band?

Instrument for `docs/research/2026-12-12-bias-corrected-aci-preregistration.md`. The window, the
frozen parameters, the bars and the void conditions are fixed there; this script only computes the
numbers they are applied to. Read the prereg before the output.

Per horizon, three arms are replayed over every forecast date, then scored on the FIRST
WINDOW_DATES scoreable forecast dates on or after WINDOW_START (served cohort >= $1, documented
date exclusions applied):

  served   the published band
  aci      lag-aware ACI: the conformal quantile of the pooled |u| buffer, ACI level update
  bc_aci   the same plus the EWM bias, the MAD dead zone and the centre shift (paper Algorithm 1)

u = (actual - m) / hw in dollars, with m and hw the served band's midpoint and half-width, so the
served band covers when |u| <= 1. One step is one forecast date. LAG RULE: at forecast date t only
rows with resolved_at date <= t enter any state; a batch (all rows of one forecast date) is
ingested once, at the first step on which any of its rows are usable.

REFUSAL GUARD. A horizon with fewer than WINDOW_DATES scoreable window dates is refused: the script
prints its date count and computes nothing else. The read never writes.

    venv/bin/python -m scripts.bc_aci_read --horizon 3
"""

from __future__ import annotations

import argparse
import logging
import math
import sys
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent.parent))

from backtest.scoring import excluded_forecast_date, price_tier

logger = logging.getLogger("bc_aci_read")

WINDOW_START = date(2026, 12, 20)
WINDOW_DATES = 20  # the project's MIN_HEADLINE_DATES
PRIMARY_HORIZONS = (3, 7)
REPORTED_HORIZONS = (14, 30)
MIN_BASE_PRICE = 1.0

# Frozen: the paper's defaults (alpha mapped to our 80% band), plus W and N0, fixed once in the prereg.
ALPHA = 0.20
GAMMA = 0.005
LAMBDA = 0.05
K_DEAD = 0.5
W_BATCHES = 30
N0_BATCHES = 10

N_BOOT = 2000
N_PLACEBO = 200
CI = 0.90
BLOCK = 7
SEED = 20261212

BAR_COVER_PP = {3: 3.0, 7: 3.0, 14: 3.0, 30: 5.0}
BAR_RATIO_SERVED = 0.97
BAR_RATIO_ACI = 0.99
BAR_GAP_PP = 5.0
BAR_WINS = 14
MIN_ACTIVE_SHARE = 0.25


@dataclass(frozen=True)
class Params:
    alpha: float = ALPHA
    gamma: float = GAMMA
    lam: float = LAMBDA
    k: float = K_DEAD
    w: int = W_BATCHES
    n0: int = N0_BATCHES


# --- panel -------------------------------------------------------------------------------------


def _as_date(value) -> date | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return datetime.fromisoformat(str(value)[:10]).date()


def load_panel(read: Callable[[str], list], horizon: int) -> pd.DataFrame:
    """Scoreable served rows for *horizon* with their resolution date."""
    rows = read(
        "SELECT forecast_date, resolved_at, base_price AS b, actual_price AS a, "
        "predicted_price_low AS lo, predicted_price_high AS hi "
        f"FROM forecast_outcomes WHERE horizon_days = {int(horizon)} AND actual_price IS NOT NULL "
        f"AND resolved_at IS NOT NULL AND base_price >= {MIN_BASE_PRICE} "
        "AND predicted_price_low IS NOT NULL AND predicted_price_high IS NOT NULL"
    )
    recs = []
    for r in rows:
        fd, rd = _as_date(r.forecast_date), _as_date(r.resolved_at)
        if fd is None or rd is None or excluded_forecast_date(fd) is not None:
            continue
        recs.append((fd, rd, float(r.b), float(r.a), float(r.lo), float(r.hi)))
    return prepare(pd.DataFrame(recs, columns=["fd", "rd", "b", "a", "lo", "hi"]))


def prepare(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    out["m"] = (out["lo"] + out["hi"]) / 2
    out["hw"] = (out["hi"] - out["lo"]) / 2
    out = out[out["hw"] > 0].copy()
    out["u"] = (out["a"] - out["m"]) / out["hw"]
    out["tier"] = out["b"].map(price_tier)
    return out.sort_values("fd").reset_index(drop=True)


# --- the replay --------------------------------------------------------------------------------


def _level(alpha_t: float, n: int) -> float:
    return min(1.0, max(0.0, math.ceil((n + 1) * (1 - alpha_t)) / n))


def _mad(x: np.ndarray) -> float:
    return float(np.median(np.abs(x - np.median(x))))


DEFAULT_PARAMS = Params()


def replay(panel: pd.DataFrame, params: Params = DEFAULT_PARAMS) -> pd.DataFrame:
    """Issue (q, shift) for the aci and bc_aci arms on every forecast date, using lagged information only.

    Returns one row per forecast date: fd, initialised, q_aci, q_bc, shift_bc, active.
    """
    dates = sorted(panel["fd"].unique())
    by_fd = {d: g for d, g in panel.groupby("fd")}
    first_usable = {d: g["rd"].min() for d, g in by_fd.items()}
    ingested: set = set()
    buffer: deque = deque()  # (u array, median u) per ingested batch
    alpha_aci = alpha_bc = params.alpha
    issued_aci: dict = {}
    issued_bc: dict = {}
    b_hat, initialised = 0.0, False
    out = []
    for t in dates:
        # 1. ingest every batch that has become usable by t, oldest forecast date first
        for d in dates:
            if d >= t or d in ingested or first_usable[d] > t:
                continue
            g = by_fd[d]
            g = g[g["rd"] <= t]  # lag rule: only rows already resolved at t
            u = g["u"].to_numpy()
            if u.size == 0:
                continue
            ingested.add(d)
            if d in issued_aci:
                shift, q = issued_aci[d]
                alpha_aci += params.gamma * (params.alpha - float(np.mean(np.abs(u - shift) > q)))
                shift, q = issued_bc[d]
                alpha_bc += params.gamma * (params.alpha - float(np.mean(np.abs(u - shift) > q)))
            med = float(np.median(u))
            buffer.append((u, med))
            while len(buffer) > params.w:
                buffer.popleft()
            if initialised:
                b_hat = (1 - params.lam) * b_hat + params.lam * med
            elif len(buffer) >= params.n0:
                b_hat = float(np.mean([m for _, m in buffer]))
                initialised = True
        # 2. issue for t
        if not initialised:
            out.append({"fd": t, "initialised": False})
            continue
        pooled = np.concatenate([u for u, _ in buffer])
        active = abs(b_hat) > params.k * _mad(pooled)
        n = pooled.size
        q_aci = float(np.quantile(np.abs(pooled), _level(alpha_aci, n)))
        shift = b_hat if active else 0.0
        q_bc = float(np.quantile(np.abs(pooled - shift), _level(alpha_bc, n)))
        issued_aci[t] = (0.0, q_aci)
        issued_bc[t] = (shift, q_bc)
        out.append(
            {"fd": t, "initialised": True, "q_aci": q_aci, "q_bc": q_bc, "shift_bc": shift, "active": bool(active)}
        )
    return pd.DataFrame(out)


# --- scoring -----------------------------------------------------------------------------------


def winkler(a, lo, hi, alpha: float = ALPHA):
    return (hi - lo) + (2 / alpha) * np.maximum(lo - a, 0) + (2 / alpha) * np.maximum(a - hi, 0)


def window_dates(issued: pd.DataFrame, start: date | None = None) -> list[date]:
    start = WINDOW_START if start is None else start
    if issued.empty:
        return []
    ok = issued[issued["initialised"] & (issued["fd"] >= start)]
    return sorted(ok["fd"])


def score(panel: pd.DataFrame, issued: pd.DataFrame, dates: list[date], shifts: dict | None = None) -> pd.DataFrame:
    """Per-date sums over the window rows for the three arms. *shifts* overrides the bc shift per date (placebo)."""
    iss = issued.set_index("fd")
    rows = []
    for d in dates:
        g = panel[panel["fd"] == d]
        a, b = g["a"].to_numpy(), g["b"].to_numpy()
        m, hw = g["m"].to_numpy(), g["hw"].to_numpy()
        shift = iss.at[d, "shift_bc"] if shifts is None else shifts[d]
        arms = {
            "s": (g["lo"].to_numpy(), g["hi"].to_numpy()),
            "a": (m - iss.at[d, "q_aci"] * hw, m + iss.at[d, "q_aci"] * hw),
            "m": (m + (shift - iss.at[d, "q_bc"]) * hw, m + (shift + iss.at[d, "q_bc"]) * hw),
        }
        rec: dict = {"fd": d, "n": float(len(g))}
        tiers = g["tier"].to_numpy()
        for tier in (1, 3):
            rec[f"n{tier}"] = float((tiers == tier).sum())
        for k, (lo, hi) in arms.items():
            hit = ((a >= lo) & (a <= hi)).astype(float)
            rec[f"{k}_hit"] = hit.sum()
            rec[f"{k}_is"] = (winkler(a, lo, hi) / b).sum()
            for tier in (1, 3):
                rec[f"{k}_h{tier}"] = hit[tiers == tier].sum()
        rec["win"] = float(rec["m_is"] < rec["s_is"])
        rows.append(rec)
    return pd.DataFrame(rows).set_index("fd").sort_index()


def _names(per_date: pd.DataFrame) -> list[str]:
    return [c for c in per_date.columns if c != "win"]


def _stats(sums: np.ndarray, names: list[str]) -> dict[str, float]:
    s = dict(zip(names, sums.sum(axis=0), strict=True))
    out = {
        "cov_m": 100 * s["m_hit"] / s["n"],
        "cov_a": 100 * s["a_hit"] / s["n"],
        "cov_s": 100 * s["s_hit"] / s["n"],
        "ratio_served": s["m_is"] / s["s_is"],
        "ratio_aci": s["m_is"] / s["a_is"],
    }
    for k in ("m", "s"):
        out[f"gap_{k}"] = (
            100 * (s[f"{k}_h3"] / s["n3"] - s[f"{k}_h1"] / s["n1"]) if s["n1"] and s["n3"] else float("nan")
        )
    return out


def block_bootstrap(per_date: pd.DataFrame, block: int, n_boot: int, rng) -> dict[str, np.ndarray]:
    names = _names(per_date)
    arr = per_date[names].to_numpy()
    n = len(arr)
    starts_max = max(n - block + 1, 1)
    draws: dict[str, list[float]] = {}
    for _ in range(n_boot):
        idx: list[int] = []
        while len(idx) < n:
            s0 = int(rng.integers(0, starts_max))
            idx.extend(range(s0, min(s0 + block, n)))
        for k, v in _stats(arr[idx[:n]], names).items():
            draws.setdefault(k, []).append(v)
    return {k: np.asarray(v) for k, v in draws.items()}


def interval(draws: np.ndarray, level: float = CI) -> tuple[float, float]:
    lo, hi = np.nanpercentile(draws, [100 * (1 - level) / 2, 100 * (1 + level) / 2])
    return float(lo), float(hi)


def placebo_ratio(panel, issued, dates, n_perm: int, rng) -> float:
    """Mean ratio (bc / aci) when the issued shifts are permuted across the window dates."""
    iss = issued.set_index("fd")
    base = [float(iss.at[d, "shift_bc"]) for d in dates]
    ratios = []
    for _ in range(n_perm):
        perm = rng.permutation(len(base))
        shifts = {d: base[perm[i]] for i, d in enumerate(dates)}
        t = score(panel, issued, dates, shifts=shifts)
        ratios.append(t["m_is"].sum() / t["a_is"].sum())
    return float(np.mean(ratios))


# --- verdict -----------------------------------------------------------------------------------


def verdict(res: dict, horizon: int) -> str:
    if res["active_share"] < MIN_ACTIVE_SHARE:
        return "NOT_EXERCISED"
    if res["placebo_ratio"] < 1.0:
        return "VOID"
    cov_ok = abs(res["cov_m"] - 80.0) <= BAR_COVER_PP[horizon]
    aci_lo, aci_hi = res["ci_aci"]
    if not cov_ok or aci_lo <= 1.0 <= aci_hi:
        return "KILL"
    served_ok = res["ratio_served"] <= BAR_RATIO_SERVED and res["ci_served"][1] < 1.0
    aci_ok = res["ratio_aci"] <= BAR_RATIO_ACI and aci_hi < 1.0
    gap_ok = abs(res["gap_m"]) <= BAR_GAP_PP and abs(res["gap_m"]) <= abs(res["gap_s"])
    wins_ok = res["wins"] >= BAR_WINS
    return "PASS" if (served_ok and aci_ok and gap_ok and wins_ok) else "UNDERPOWERED"


def read_horizon(read: Callable[[str], list], horizon: int, *, min_dates: int = WINDOW_DATES, seed: int = SEED) -> dict:
    return read_panel(load_panel(read, horizon), horizon, min_dates=min_dates, seed=seed)


def read_panel(panel: pd.DataFrame, horizon: int, *, min_dates: int = WINDOW_DATES, seed: int = SEED) -> dict:
    issued = replay(panel)
    avail = window_dates(issued)
    if len(avail) < min_dates:
        return {"horizon": horizon, "refused": True, "n_dates": len(avail), "need": min_dates}
    dates = avail[:min_dates]
    per_date = score(panel, issued, dates)
    rng = np.random.default_rng(seed)
    draws = block_bootstrap(per_date, BLOCK, N_BOOT, rng)
    stats = _stats(per_date[_names(per_date)].to_numpy(), _names(per_date))
    iss = issued.set_index("fd").loc[dates]
    res = {
        "horizon": horizon,
        "refused": False,
        "n_dates": len(dates),
        "n_rows": int(per_date["n"].sum()),
        **stats,
        "ci_served": interval(draws["ratio_served"]),
        "ci_aci": interval(draws["ratio_aci"]),
        "wins": int(per_date["win"].sum()),
        "active_share": float(iss["active"].astype(bool).mean()),
        "mean_shift": float(iss["shift_bc"].mean()),
        "placebo_ratio": placebo_ratio(panel, issued, dates, N_PLACEBO, rng),
    }
    res["verdict"] = verdict(res, horizon)
    return res


def render(res: dict) -> str:
    h = res["horizon"]
    if res["refused"]:
        return f"h={h}: REFUSED, {res['n_dates']} of {res['need']} window dates scoreable. Nothing computed."
    return "\n".join(
        [
            f"h={h}  dates={res['n_dates']}  rows={res['n_rows']}  VERDICT: {res['verdict']}",
            f"  coverage  bc={res['cov_m']:.1f}  aci={res['cov_a']:.1f}  served={res['cov_s']:.1f}",
            f"  ratio bc/served={res['ratio_served']:.3f} [{res['ci_served'][0]:.3f}, {res['ci_served'][1]:.3f}]",
            f"  ratio bc/aci   ={res['ratio_aci']:.3f} [{res['ci_aci'][0]:.3f}, {res['ci_aci'][1]:.3f}]",
            f"  gap tier3-tier1 (pp)  bc={res['gap_m']:.1f}  served={res['gap_s']:.1f}",
            f"  dates bc beats served: {res['wins']}/{res['n_dates']}",
            f"  correction active on {100 * res['active_share']:.0f}% of dates, mean shift {res['mean_shift']:+.3f} hw",
            f"  placebo mean ratio bc/aci = {res['placebo_ratio']:.3f} (must be >= 1.0)",
        ]
    )


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--horizon", type=int, required=True, choices=PRIMARY_HORIZONS + REPORTED_HORIZONS)
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    from db import ops_store

    res = read_horizon(ops_store.reader(("forecast_outcomes",)), args.horizon)
    print(render(res))
    return 2 if res["refused"] else 0


if __name__ == "__main__":
    sys.exit(main())
