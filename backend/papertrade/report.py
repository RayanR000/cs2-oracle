"""Scoreboard and real-money gate for the paper-trading accounts.

Net return is the equity change after friction; gross adds back the spread and commission paid
on closed trades (mids are recovered by inverting `engine.buy_price` / `sell_proceeds`; a
limit fill pays no spread, so `limit_patient` gross is inflated and the gate marks it an upper
bound). Intervals are a seeded circular block bootstrap over days (block 7, 2,000 draws) on the
sum of daily returns. The gate is the one preregistered in docs/specs/2026-12-10-paper-trader-design.md.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
from backtest.friction import DEFAULT_VENUE, ROUND_TRIP_COST, SPREAD_BY_TIER
from backtest.scoring import price_tier

from papertrade.ledger import read_table
from papertrade.strategies import STRATEGIES

CONTROLS = ("control_hold", "control_random")
MIN_GATE_DATES = 20  # the project's MIN_HEADLINE_DATES
BLOCK = 7
DRAWS = 2000
UPPER_BOUND = ("limit_patient",)


def _buy_mid(cost: float) -> float:
    for t, s in SPREAD_BY_TIER.items():
        mid = cost / (1 + s / 2)
        if price_tier(mid) == t:
            return mid
    return cost


def _sell_mid(proceeds: float) -> float:
    for t, s in SPREAD_BY_TIER.items():
        mid = proceeds / ((1 - s / 2) * (1 - ROUND_TRIP_COST[DEFAULT_VENUE]))
        if price_tier(mid) == t:
            return mid
    return proceeds


def _boot(x: np.ndarray, rng: np.random.Generator) -> tuple[float, float]:
    n = len(x)
    if n == 0:
        return (np.nan, np.nan)
    b = min(BLOCK, n)
    k = -(-n // b)
    sums = np.empty(DRAWS)
    for i in range(DRAWS):
        starts = rng.integers(0, n, size=k)
        idx = ((starts[:, None] + np.arange(b)) % n).ravel()[:n]
        sums[i] = x[idx].sum()
    return float(np.percentile(sums, 2.5)), float(np.percentile(sums, 97.5))


def scoreboard(out_dir: Path, since: dict[str, date] | None = None) -> pd.DataFrame:
    """One row per account, over each account's dates on or after `since[name]` (all if absent)."""
    eq, tr, ac = (read_table(out_dir, t) for t in ("equity", "trades", "accounts"))
    if eq.empty:
        return pd.DataFrame()
    eq = eq.assign(day=pd.to_datetime(eq["day"]))
    tr = tr.assign(closed=pd.to_datetime(tr["closed"])) if not tr.empty else tr
    stored = dict(zip(ac["account"], ac["config_hash"], strict=True))
    paths: dict[str, pd.Series] = {}
    for name, g in eq.groupby("account"):
        s = g.sort_values("day").set_index("day")["equity"].astype(float)
        if since and name in since:
            s = s[s.index >= pd.Timestamp(since[name])]
        paths[name] = s
    hold = paths.get("control_hold")
    rows = []
    for name, s in paths.items():
        if len(s) < 2:
            continue
        r = s.pct_change().dropna()
        base = float(s.iloc[0])
        net = float(s.iloc[-1] / base - 1)
        mine = tr[(tr["account"] == name) & (tr["closed"] > s.index[0])] if not tr.empty else tr
        fric = sum((_sell_mid(t.proceeds) - _buy_mid(t.cost)) - (t.proceeds - t.cost) for t in mine.itertuples())
        lo, hi = _boot(r.to_numpy(), np.random.default_rng(0))
        row = {
            "account": name,
            "n_dates": len(r),
            "net_return": net,
            "gross_return": net + fric / base,
            "ci_lo": lo,
            "ci_hi": hi,
            "n_trades": len(mine),
            "hit_rate": float((mine["proceeds"] > mine["cost"]).mean()) if len(mine) else np.nan,
            "turnover": float(mine["cost"].sum() / base) if len(mine) else 0.0,
            "max_drawdown": float((s / s.cummax() - 1).min()),
            "half1": float(r.iloc[: len(r) // 2].sum()),
            "half2": float(r.iloc[len(r) // 2 :].sum()),
            "vs_hold": np.nan,
            "vs_hold_ci_lo": np.nan,
            "vs_hold_ci_hi": np.nan,
            "config_void": name in STRATEGIES and stored.get(name) != STRATEGIES[name].config.hash(),
        }
        if hold is not None and name != "control_hold":
            h = hold[hold.index >= s.index[0]]
            hr = h.pct_change().dropna()
            joined = pd.concat([r, hr], axis=1, join="inner").dropna()
            if len(joined):
                row["vs_hold"] = net - float(h.iloc[-1] / h.iloc[0] - 1) if len(h) > 1 else np.nan
                row["vs_hold_ci_lo"], row["vs_hold_ci_hi"] = _boot(
                    (joined.iloc[:, 0] - joined.iloc[:, 1]).to_numpy(), np.random.default_rng(0)
                )
        rows.append(row)
    return pd.DataFrame(rows).sort_values("account").reset_index(drop=True)


def gate(frame: pd.DataFrame) -> pd.DataFrame:
    """PASS / NO / VOID_CONFIG_CHANGED per non-control account, with the reasons for a NO."""
    if frame.empty:
        return pd.DataFrame(columns=["account", "verdict", "reasons", "upper_bound"])
    by = frame.set_index("account")
    rnd = by["net_return"].get("control_random", np.nan)
    out = []
    for name, r in by.iterrows():
        if name in CONTROLS:
            continue
        why = []
        if r["n_dates"] < MIN_GATE_DATES:
            why.append(f"n_dates {int(r['n_dates'])} < {MIN_GATE_DATES}")
        if not r["ci_lo"] > 0:
            why.append("net ci_lo <= 0")
        if not r["vs_hold"] > 0:
            why.append("not above control_hold")
        if not r["net_return"] > rnd:
            why.append("not above control_random")
        if not (r["half1"] > 0 and r["half2"] > 0):
            why.append("a half of the window is not positive")
        verdict = "VOID_CONFIG_CHANGED" if r["config_void"] else ("NO" if why else "PASS")
        out.append(
            {
                "account": name,
                "verdict": verdict,
                "reasons": "; ".join(why),
                "upper_bound": name in UPPER_BOUND,
            }
        )
    return pd.DataFrame(out)


def forward_since(out_dir: Path) -> dict[str, date]:
    ac = read_table(out_dir, "accounts")
    return {r.account: pd.Timestamp(r.frozen_on).date() for r in ac.itertuples()}
