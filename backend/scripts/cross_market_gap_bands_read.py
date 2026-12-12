#!/usr/bin/env python3
"""Is the cross-market gap gain concentrated in cheap items?

Instrument for `docs/research/2026-12-12-gap-by-price-band-preregistration.md`. A secondary, read-only
view of the #163 window: it loads the frozen `config.json` from the cross-market gap read, never refits,
never writes, and refuses (exit 2) before the window has WINDOW dates.

    venv/bin/python -m scripts.cross_market_gap_bands_read --horizon 7 --artifact OUT_DIR
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent.parent))

from scripts import cross_market_gap_read as cg  # noqa: E402

CHEAP_MAX = 5.0  # base_price < 5
DEAR_MIN = 25.0  # base_price >= 25
MIN_LISTINGS = 10
MIN_CHEAP_ROWS_PER_DATE = 100
BAR_CHEAP_RATIO = 0.97
BAR_LIQUID_RATIO = 0.985
BANDS = ("cheap", "mid", "dear")


def band_of(price: pd.Series) -> pd.Series:
    return pd.Series(
        np.where(price < CHEAP_MAX, "cheap", np.where(price >= DEAR_MIN, "dear", "mid")), index=price.index
    )


def load_supply_liq(archive_dir: Path) -> pd.DataFrame:
    """Per (item, day): median min_ask over the gap markets, and the smallest listing_count among them."""
    import duckdb

    pat = str(Path(archive_dir) / "supply-2026-*.parquet")
    srcs = ", ".join(f"'{s}'" for s in cg.SOURCES)
    q = (
        "SELECT item_slug AS s, snapshot_day AS d, source, min_ask AS a, listing_count AS n "
        f"FROM read_parquet('{pat}', union_by_name=true) WHERE min_ask > 0 AND source IN ({srcs})"
    )
    df = duckdb.connect().sql(q).df()
    df["d"] = pd.to_datetime(df["d"]).dt.date
    return df.groupby(["s", "d"], as_index=False).agg(ask=("a", "median"), min_listings=("n", "min"))


def _ratio(a: np.ndarray) -> float:
    s = a.sum(axis=0)  # columns n, r0, r1
    return float(s[2] / s[1]) if s[1] > 0 else float("nan")


def read_bands(df: pd.DataFrame, art: dict, h: int, cfg: cg.Config = cg.DEFAULT_CONFIG, seed: int = cg.SEED) -> dict:
    d = df[(df["h"] == h) & (df["d"] >= cfg.window_start)]
    dates = sorted(d["d"].unique())
    if len(dates) < cfg.window_dates:
        return {"horizon": h, "refused": True, "dates": len(dates), "need": cfg.window_dates}
    w = d[d["d"].isin(dates[: cfg.window_dates])].reset_index(drop=True)
    w["band"] = band_of(w["b"])
    w["liquid"] = w["has_gap"] & (w["min_listings"] >= MIN_LISTINGS)
    beta, rng = art["beta"][str(h)], np.random.default_rng(seed)
    wd = list(dates[: cfg.window_dates])

    def table(g: np.ndarray, mask: np.ndarray) -> np.ndarray:
        """dates x [n, rel err served, rel err shifted] over rows in mask."""
        c = w["m"].to_numpy() * np.exp(beta * g)
        t = pd.DataFrame(
            {
                "d": w["d"],
                "n": mask.astype(float),
                "r0": np.where(mask, np.abs(w["a"] - w["m"]) / w["b"], 0.0),
                "r1": np.where(mask, np.abs(w["a"] - c) / w["b"], 0.0),
            }
        )
        return t.groupby("d").sum().reindex(wd).fillna(0.0).to_numpy()

    g0 = w["g"].to_numpy()
    masks = {b: (w["band"] == b).to_numpy() for b in BANDS}
    liq_cheap = masks["cheap"] & w["liquid"].to_numpy()
    tabs = {b: table(g0, m) for b, m in masks.items()}
    tabs["liquid_cheap"] = table(g0, liq_cheap)
    n = len(wd)
    blocks = int(np.ceil(n / cg.BLOCK_DATES))
    boot = {k: np.empty(cg.N_BOOT) for k in ("cheap", "mid", "dear", "diff", "liquid_cheap")}
    for i in range(cg.N_BOOT):
        idx = np.concatenate(
            [np.arange(s, s + cg.BLOCK_DATES) for s in rng.integers(0, n - cg.BLOCK_DATES + 1, blocks)]
        )[:n]
        r = {k: _ratio(tabs[k][idx]) for k in ("cheap", "mid", "dear", "liquid_cheap")}
        for k, v in r.items():
            boot[k][i] = v
        boot["diff"][i] = r["cheap"] - r["dear"]
    # placebo: shuffle gap across items within band x date, cheap-band ratio
    cells = [np.flatnonzero((w["d"].to_numpy() == x) & (w["band"].to_numpy() == b)) for x in wd for b in BANDS]
    plc = []
    for _ in range(cg.N_PLACEBO):
        perm = np.arange(len(w))
        for c in cells:
            perm[c] = rng.permutation(c)
        plc.append(_ratio(table(g0[perm], masks["cheap"])))
    res = {
        "horizon": h,
        "refused": False,
        "dates": n,
        "beta": beta,
        "ratio": {k: _ratio(tabs[k]) for k in ("cheap", "mid", "dear", "liquid_cheap")},
        "ci": {k: cg._interval(v) for k, v in boot.items()},
        "diff": _ratio(tabs["cheap"]) - _ratio(tabs["dear"]),
        "placebo_cheap": float(np.mean(plc)),
        "cheap_rows_per_date": float(tabs["cheap"][:, 0].mean()),
        "liquid_cheap_rows_per_date": float(tabs["liquid_cheap"][:, 0].mean()),
    }
    res["verdict"] = verdict(res)
    return res


def verdict(res: dict) -> str:
    """PASS | FAIL | VOID per horizon (the prereg's bars)."""
    if res["placebo_cheap"] < 1.0 or res["cheap_rows_per_date"] < MIN_CHEAP_ROWS_PER_DATE:
        return "VOID"
    ok = (
        res["ratio"]["cheap"] <= BAR_CHEAP_RATIO
        and res["ci"]["cheap"][1] < 1.0
        and res["diff"] < 0
        and res["ci"]["diff"][1] < 0
        and res["ratio"]["liquid_cheap"] <= BAR_LIQUID_RATIO
    )
    return "PASS" if ok else "FAIL"


def render(res: dict) -> str:
    if res["refused"]:
        return (
            f"h={res['horizon']}: REFUSED. {res['dates']} scoreable window dates, need {res['need']}. Nothing computed."
        )
    out = [f"h={res['horizon']}: {res['dates']} window dates, beta {res['beta']:+.3f} (frozen)"]
    for k in ("cheap", "mid", "dear", "liquid_cheap"):
        lo, hi = res["ci"][k]
        out.append(f"{k:>13} rel-MAE ratio {res['ratio'][k]:.4f}  90% CI [{lo:.4f}, {hi:.4f}]")
    lo, hi = res["ci"]["diff"]
    out += [
        f"cheap - dear {res['diff']:+.4f}  90% CI [{lo:+.4f}, {hi:+.4f}]",
        f"rows/date: cheap {res['cheap_rows_per_date']:.0f}, liquid cheap {res['liquid_cheap_rows_per_date']:.0f}",
        f"placebo (gap shuffled within band and date), cheap ratio {res['placebo_cheap']:.4f} (must be >= 1)",
        f"verdict: {res['verdict']}",
    ]
    return "\n".join(out)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--horizon", type=int, choices=cg.HORIZONS, required=True)
    ap.add_argument("--artifact", metavar="DIR", required=True)
    ap.add_argument("--archive-dir", type=Path, default=None)
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    from db import ops_store, parquet

    archive = args.archive_dir or Path(parquet.OPS_DIR).parent
    df = cg.prepare(cg.load_outcomes(ops_store.reader(("forecast_outcomes",))), load_supply_liq(archive))
    res = read_bands(df, cg.load_artifact(Path(args.artifact)), args.horizon)
    print(render(res))
    return 2 if res["refused"] else 0


if __name__ == "__main__":
    sys.exit(main())
