#!/usr/bin/env python3
"""Does the newest price beat the 3-observation median baseline as a centre?

Instrument for `docs/research/2026-12-07-lag-centre-preregistration.md`. The feature, the frozen
lambdas, the window, the bars and the void conditions are fixed there; this script only computes
the numbers they are applied to. Read the prereg before the output.

Per horizon, on the FIRST WINDOW_DATES scoreable forecast dates >= WINDOW_START (served cohort
>= $1, documented date exclusions applied):

  f      median across spot sources of  p_s(d) / median(last 3 obs of p_s <= d) - 1
  centre lambda_h * f  (a return on the served base)   vs   the last-price centre 0
  skill  1 - MAE_lag / MAE_lastprice on r = actual/base - 1, paired per row

Interval: seeded moving-block bootstrap over forecast dates (block length = h dates). Halves:
dates 1-10 and 11-20. Placebo: f permuted across items within each forecast date; the run is VOID
if the placebo mean exceeds +PLACEBO_MEAN_MAX (a shuffled feature scoring positive means leakage); a PASS also needs real skill above the placebo's 95th percentile.

REFUSAL GUARD. A horizon with fewer than WINDOW_DATES scoreable window dates is refused: the script
prints its date count and computes nothing else. The window is the FIRST 20 dates, so a re-run
returns the same answer and later dates never enter it. One run per horizon is the protocol; the
script cannot enforce that, the prereg does.

The read never writes.

    venv/bin/python -m scripts.lag_centre_read --horizon 7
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

logger = logging.getLogger("lag_centre_read")

WINDOW_START = date(2026, 12, 8)
WINDOW_DATES = 20  # the project's MIN_HEADLINE_DATES
PRIMARY_HORIZONS = (7, 14)
SECONDARY_HORIZONS = (3, 30)
LAMBDA = {3: 1.0, 7: 1.2, 14: 1.4, 30: 1.4}  # frozen in the prereg; never refit

SOURCES = tuple(
    f"aggregator_{s}"
    for s in ("csgotrader", "buff163", "steam_spot", "csfloat", "csmoney", "youpin", "skinport", "sync")
)
OBS_WINDOW = 3  # backtest.price_resolution.SMOOTH_WINDOW
MIN_ROW_PRICE = 1.0  # the >=$1 served cohort, on the resolved base

BAR_SKILL = 0.005
N_BOOT = 2000
N_PLACEBO = 200
CI = 0.90
SEED = 20261207
PLACEBO_MEAN_MAX = 0.005
MIN_NONZERO_SHARE = 0.05


def _as_date(value) -> date | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return datetime.fromisoformat(str(value)[:10]).date()


# --- feature -----------------------------------------------------------------------------------


def lag_feature(prices: pd.DataFrame) -> pd.DataFrame:
    """Per (slug, day): median over sources of `p / median(last 3 obs) - 1`.

    *prices* has columns slug, source, day (datetime64), p. Observations are the source's own rows,
    so a source that skips days is measured over its last three observations, as the baseline is.
    """
    px = prices.sort_values(["slug", "source", "day"]).copy()
    med3 = px.groupby(["slug", "source"])["p"].transform(
        lambda s: s.rolling(OBS_WINDOW, min_periods=OBS_WINDOW).median()
    )
    px["f"] = px["p"] / med3 - 1.0
    out = px.dropna(subset=["f"]).groupby(["slug", "day"])["f"].median().reset_index()
    return out.sort_values("day").reset_index(drop=True)


def attach_feature(panel: pd.DataFrame, feat: pd.DataFrame) -> pd.DataFrame:
    """f as of the forecast date or the day before; rows with none are dropped (both arms)."""
    left = panel.copy()
    left["day"] = pd.to_datetime(left["date"]).astype("datetime64[ns]")
    right = feat.rename(columns={"day": "fday"}).copy()
    right["fday"] = right["fday"].astype("datetime64[ns]")
    out = pd.merge_asof(
        left.sort_values("day"),
        right.sort_values("fday"),
        left_on="day",
        right_on="fday",
        by="slug",
        direction="backward",
        tolerance=pd.Timedelta(days=1),
    )
    return out.dropna(subset=["f"]).drop(columns=["day", "fday"]).reset_index(drop=True)


# --- panel -------------------------------------------------------------------------------------


def load_panel(read: Callable[[str], list], horizon: int, *, window_start: date = WINDOW_START) -> pd.DataFrame:
    """Scoreable served rows for *horizon*: columns date, slug, r. Not yet windowed to 20 dates."""
    rows = read(
        "SELECT o.forecast_date, i.item_id AS slug, o.base_price, o.actual_price "
        "FROM forecast_outcomes o JOIN items i ON i.id = o.item_id "
        f"WHERE o.horizon_days = {int(horizon)} AND o.actual_price IS NOT NULL "
        f"AND o.base_price >= {MIN_ROW_PRICE} AND o.actual_price > 0"
    )
    recs = []
    for r in rows:
        d = _as_date(r.forecast_date)
        if d is None or d < window_start or excluded_forecast_date(d) is not None:
            continue
        recs.append((d, r.slug, float(r.actual_price) / float(r.base_price) - 1.0))
    return pd.DataFrame(recs, columns=["date", "slug", "r"])


def first_dates(panel: pd.DataFrame, n: int = WINDOW_DATES) -> pd.DataFrame:
    """Rows on the first *n* distinct scoreable dates (the frozen window)."""
    keep = sorted(panel["date"].unique())[:n]
    return panel[panel["date"].isin(keep)].reset_index(drop=True)


# --- statistics --------------------------------------------------------------------------------


def _per_date(panel: pd.DataFrame, lam: float, f: np.ndarray | None = None) -> tuple[list[date], np.ndarray]:
    """[sum |r - lam*f|, sum |r|] per forecast date, so any date resample is a cheap sum."""
    f = panel["f"].to_numpy() if f is None else f
    r = panel["r"].to_numpy()
    dates = sorted(panel["date"].unique())
    idx = {d: i for i, d in enumerate(dates)}
    di = panel["date"].map(idx).to_numpy()
    agg = np.zeros((len(dates), 2))
    np.add.at(agg[:, 0], di, np.abs(r - lam * f))
    np.add.at(agg[:, 1], di, np.abs(r))
    return dates, agg


def _skill(agg: np.ndarray) -> float:
    return 1.0 - agg[:, 0].sum() / agg[:, 1].sum()


def block_bootstrap(agg: np.ndarray, block: int, n_boot: int, rng: np.random.Generator) -> np.ndarray:
    """Skill under a moving-block resample of forecast dates (block length = horizon)."""
    n = len(agg)
    block = max(1, min(block, n))
    starts = n - block + 1
    out = np.empty(n_boot)
    for b in range(n_boot):
        picks: list[int] = []
        while len(picks) < n:
            s = int(rng.integers(0, starts))
            picks.extend(range(s, s + block))
        out[b] = _skill(agg[picks[:n]])
    return out


def interval(draws: np.ndarray, level: float = CI) -> tuple[float, float]:
    lo = (1 - level) / 2
    return float(np.quantile(draws, lo)), float(np.quantile(draws, 1 - lo))


def placebo(panel: pd.DataFrame, lam: float, n_perm: int, rng: np.random.Generator) -> np.ndarray:
    """Skill with f permuted across items within each forecast date."""
    r = panel["r"].to_numpy()
    f = panel["f"].to_numpy()
    groups = [np.where(panel["date"].to_numpy() == d)[0] for d in panel["date"].unique()]
    denom = np.abs(r).sum()
    out = np.empty(n_perm)
    for k in range(n_perm):
        fp = f.copy()
        for ix in groups:
            fp[ix] = rng.permutation(f[ix])
        out[k] = 1.0 - np.abs(r - lam * fp).sum() / denom
    return out


def verdict(skill, lo, halves, plc, nonzero_share) -> str:
    """VOID only when the harness is untestable (flat feature, placebo scoring positive); otherwise PASS or REFUTED.

    A true null reads real ~ placebo, so "real not above the placebo" must refute, never void.
    """
    if nonzero_share < MIN_NONZERO_SHARE:
        return "VOID (feature flat)"
    if float(np.mean(plc)) > PLACEBO_MEAN_MAX:
        return "VOID (placebo)"
    if skill >= BAR_SKILL and lo > 0 and all(h > 0 for h in halves) and skill > np.quantile(plc, 0.95):
        return "PASS"
    return "REFUTED"


def overall(verdicts: dict[int, str]) -> str:
    prim = [verdicts.get(h) for h in PRIMARY_HORIZONS if h in verdicts]
    if not prim or any(v and v.startswith("VOID") for v in prim):
        return "NO VERDICT"
    passed = sum(v == "PASS" for v in prim)
    if passed == len(PRIMARY_HORIZONS):
        return "PASS (both primaries)"
    return "PARTIAL" if passed else "REFUTED"


def read_horizon(
    read: Callable[[str], list],
    read_prices: Callable[[pd.DataFrame], pd.DataFrame],
    horizon: int,
    *,
    min_dates: int = WINDOW_DATES,
    seed: int = SEED,
):
    """Score one horizon. Returns a dict; `refused` is set when the window is short. *min_dates* is
    for the synthetic tests only: the CLI never exposes it. *read_prices* maps the windowed panel
    (columns date, slug, r) to long prices (slug, source, day, p) covering its items."""
    panel = load_panel(read, horizon)
    n_dates = panel["date"].nunique() if len(panel) else 0
    if n_dates < min_dates:
        return {"horizon": horizon, "refused": True, "dates": int(n_dates), "need": min_dates}
    panel = first_dates(panel, min_dates)
    panel = attach_feature(panel, lag_feature(read_prices(panel)))
    lam = LAMBDA[horizon]
    rng = np.random.default_rng(seed)
    dates, agg = _per_date(panel, lam)
    half = len(dates) // 2
    skill = _skill(agg)
    lo, hi = interval(block_bootstrap(agg, horizon, N_BOOT, rng))
    halves = (_skill(agg[:half]), _skill(agg[half:]))
    plc = placebo(panel, lam, N_PLACEBO, rng)
    nonzero = float((panel["f"] != 0).mean())
    return {
        "horizon": horizon,
        "refused": False,
        "dates": len(dates),
        "rows": len(panel),
        "lambda": lam,
        "skill": skill,
        "ci": (lo, hi),
        "halves": halves,
        "placebo_mean": float(np.mean(plc)),
        "placebo_p95": float(np.quantile(plc, 0.95)),
        "nonzero": nonzero,
        "verdict": verdict(skill, lo, halves, plc, nonzero),
    }


def render(res: dict) -> str:
    h = res["horizon"]
    if res["refused"]:
        return f"h={h}: REFUSED. {res['dates']} scoreable window dates, need {res['need']}. Nothing computed."
    tag = "primary" if h in PRIMARY_HORIZONS else "secondary"
    return "\n".join(
        [
            f"h={h} ({tag}): {res['dates']} dates (first {WINDOW_DATES} on or after {WINDOW_START}), "
            f"{res['rows']:,} rows, lambda={res['lambda']}",
            f"skill = {res['skill']:+.4f}  {int(CI * 100)}% CI [{res['ci'][0]:+.4f}, {res['ci'][1]:+.4f}]",
            f"halves = {res['halves'][0]:+.4f} / {res['halves'][1]:+.4f}",
            f"placebo mean {res['placebo_mean']:+.4f}, p95 {res['placebo_p95']:+.4f}",
            f"feature nonzero on {res['nonzero']:.1%} of rows",
            f"verdict: {res['verdict']}",
        ]
    )


def _duckdb_prices(archive_dir: Path) -> Callable[[pd.DataFrame], pd.DataFrame]:
    """Long prices for the panel's items from the price archive (read-only).

    Through `prices_relation` and `archive_universe_sql_filter`, per the archive-reads and
    item-universe rules: a raw glob drops columns silently and the universe rules (bid sources,
    `historical_fallback:` re-stamps, phase-collapsed and phantom slugs) are not optional.
    """
    import duckdb
    from db.archive import prices_relation
    from models.item_parser import archive_universe_sql_filter

    def read_prices(panel: pd.DataFrame) -> pd.DataFrame:
        con = duckdb.connect()
        rel = prices_relation(con, archive_dir, columns=["item_slug", "day", "source", "mean_price"])
        slugs = ",".join("'" + s.replace("'", "''") + "'" for s in panel["slug"].unique())
        srcs = ",".join(f"'{s}'" for s in SOURCES)
        start = (pd.Timestamp(panel["date"].min()) - pd.Timedelta(days=30)).date()
        df = con.sql(
            f"SELECT item_slug AS slug, source, day, avg(mean_price) AS p FROM {rel} "
            f"WHERE source IN ({srcs}) AND mean_price > 0 AND item_slug IN ({slugs}) "
            f"AND day >= DATE '{start}' AND {archive_universe_sql_filter()} GROUP BY 1, 2, 3"
        ).df()
        df["day"] = pd.to_datetime(df["day"]).astype("datetime64[ns]")
        return df

    return read_prices


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--horizon", type=int, required=True, choices=PRIMARY_HORIZONS + SECONDARY_HORIZONS)
    ap.add_argument("--archive-dir", type=Path, default=None, help="price-archive dir (default: db.parquet's)")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    from db import ops_store
    from db.parquet import OPS_DIR

    archive = args.archive_dir or OPS_DIR.parent
    ops_root = archive / "ops"
    res = read_horizon(
        ops_store.reader(("forecast_outcomes", "items"), root=ops_root), _duckdb_prices(archive), args.horizon
    )
    print(render(res))
    return 2 if res["refused"] else 0


if __name__ == "__main__":
    sys.exit(main())
