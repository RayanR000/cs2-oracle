#!/usr/bin/env python3
"""Does the cross-market ask gap improve the served centre at h=7 and h=14?

Instrument for `docs/research/2026-12-11-cross-market-gap-preregistration.md`.

    venv/bin/python -m scripts.cross_market_gap_read --freeze OUT_DIR
    venv/bin/python -m scripts.cross_market_gap_read --read --horizon 7 --artifact OUT_DIR

The feature is gap = log(median min_ask of market_csgo, waxpeer, lis_skins / base_price), demeaned
across the day's items. The shifted centre is `served mid * exp(beta_h * gap)`. `--freeze` fits beta_h
once (OLS through the origin of log(actual/mid) on gap) and writes it. `--read` loads only that file,
refuses (exit 2, nothing computed) before WINDOW_DATES scoreable dates exist, and never writes.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import sys
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent.parent))

logger = logging.getLogger("cross_market_gap")

HORIZONS = (7, 14)
SOURCES = ("market_csgo", "waxpeer", "lis_skins")  # Skinport excluded: it also feeds the base vote
MIN_BASE = 1.0
N_BOOT = 2000
N_PLACEBO = 200
BLOCK_DATES = 7
CI = 0.90
SEED = 20261211
BAR_REL_RATIO = 0.985
MIN_DATE_WINS = 13  # of 20


@dataclass(frozen=True)
class Config:
    fit_start: date = date(2026, 8, 7)
    fit_end: date = date(2026, 11, 26)
    fit_resolved_by: date = date(2026, 12, 11)
    window_start: date = date(2026, 12, 4)
    window_dates: int = 20


DEFAULT_CONFIG = Config()


def load_supply(archive_dir: Path) -> pd.DataFrame:
    import duckdb

    pat = str(Path(archive_dir) / "supply-2026-*.parquet")
    srcs = ", ".join(f"'{s}'" for s in SOURCES)
    q = (
        "SELECT item_slug AS s, snapshot_day AS d, source, min_ask AS a "
        f"FROM read_parquet('{pat}', union_by_name=true) WHERE min_ask > 0 AND source IN ({srcs})"
    )
    df = duckdb.connect().sql(q).df()
    df["d"] = pd.to_datetime(df["d"]).dt.date
    return df.groupby(["s", "d"], as_index=False)["a"].median().rename(columns={"a": "ask"})


def load_outcomes(read) -> pd.DataFrame:
    rows = read(
        "SELECT item_slug, forecast_date, horizon_days, base_price, predicted_price_mid, actual_price, resolved_at "
        f"FROM forecast_outcomes WHERE horizon_days IN (7, 14) AND base_price >= {MIN_BASE} "
        "AND actual_price > 0 AND predicted_price_mid > 0 AND item_slug IS NOT NULL"
    )
    cols = [
        "item_slug",
        "forecast_date",
        "horizon_days",
        "base_price",
        "predicted_price_mid",
        "actual_price",
        "resolved_at",
    ]
    df = pd.DataFrame([tuple(getattr(r, c) for c in cols) for r in rows], columns=cols)
    df.columns = ["s", "d", "h", "b", "m", "a", "resolved_at"]
    df["d"] = pd.to_datetime(df["d"]).dt.date
    df["resolved_at"] = pd.to_datetime(df["resolved_at"])
    return df


def prepare(outcomes: pd.DataFrame, supply: pd.DataFrame) -> pd.DataFrame:
    """Rows with the date-demeaned gap. A row with no quote from any of the three markets keeps gap 0,
    i.e. its centre is not shifted."""
    df = outcomes.merge(supply, on=["s", "d"], how="left")
    df["has_gap"] = df["ask"].notna()
    df["g"] = np.log(df["ask"] / df["b"])
    df["g"] = df["g"] - df.groupby(["h", "d"])["g"].transform("mean")
    df["g"] = df["g"].fillna(0.0)
    df["ym"] = np.log(df["a"] / df["m"])
    return df


def fit_beta(train: pd.DataFrame) -> float:
    x, y = train["g"].to_numpy(), train["ym"].to_numpy()
    return float((x * y).sum() / (x * x).sum())


def freeze(df: pd.DataFrame, out_dir: Path, cfg: Config = DEFAULT_CONFIG) -> dict:
    out_dir = Path(out_dir)
    if (out_dir / "config.json").exists():
        raise FileExistsError(f"{out_dir} already holds a frozen artifact; the freeze is one-time")
    beta, rows = {}, {}
    for h in HORIZONS:
        t = df[
            (df["h"] == h)
            & (df["d"] >= cfg.fit_start)
            & (df["d"] <= cfg.fit_end)
            & (df["resolved_at"] <= pd.Timestamp(cfg.fit_resolved_by))
            & df["has_gap"]
        ]
        if t.empty:
            raise ValueError(f"no fit rows at h={h}")
        beta[str(h)], rows[str(h)] = fit_beta(t), len(t)
    out_dir.mkdir(parents=True, exist_ok=True)
    meta = {"config": {k: str(v) for k, v in asdict(cfg).items()}, "beta": beta, "fit_rows": rows, "sources": SOURCES}
    text = json.dumps(meta, indent=2, sort_keys=True)
    (out_dir / "config.json").write_text(text)
    meta["sha256"] = hashlib.sha256(text.encode()).hexdigest()
    return meta


def load_artifact(path: Path) -> dict:
    return json.loads((Path(path) / "config.json").read_text())


def _interval(draws: np.ndarray) -> tuple[float, float]:
    t = (1 - CI) / 2
    return float(np.quantile(draws, t)), float(np.quantile(draws, 1 - t))


def read(df: pd.DataFrame, art: dict, h: int, cfg: Config = DEFAULT_CONFIG, seed: int = SEED) -> dict:
    d = df[(df["h"] == h) & (df["d"] >= cfg.window_start)]
    dates = sorted(d["d"].unique())
    if len(dates) < cfg.window_dates:
        return {"horizon": h, "refused": True, "dates": len(dates), "need": cfg.window_dates}
    w = d[d["d"].isin(dates[: cfg.window_dates])].reset_index(drop=True)
    rng = np.random.default_rng(seed)
    beta = art["beta"][str(h)]

    def per_date(g: np.ndarray) -> pd.DataFrame:
        c = w["m"].to_numpy() * np.exp(beta * g)
        e0, e1 = np.abs(w["a"] - w["m"]), np.abs(w["a"] - c)
        t = pd.DataFrame({"d": w["d"], "n": 1.0, "r0": e0 / w["b"], "r1": e1 / w["b"], "d0": e0, "d1": e1})
        return t.groupby("d").sum().sort_index()

    agg = per_date(w["g"].to_numpy())
    a = agg.to_numpy()

    def stats(x):
        s = x.sum(axis=0)
        return s[2] / s[1], s[4] / s[3]  # columns n, r0, r1, d0, d1 -> rel ratio, dollar ratio

    rel, dol = stats(a)
    n = len(a)
    blocks = int(np.ceil(n / BLOCK_DATES))
    boot_rel = np.empty(N_BOOT)
    for i in range(N_BOOT):
        idx = np.concatenate([np.arange(s, s + BLOCK_DATES) for s in rng.integers(0, n - BLOCK_DATES + 1, blocks)])[:n]
        boot_rel[i] = stats(a[idx])[0]
    groups = [np.flatnonzero(w["d"].to_numpy() == x) for x in w["d"].unique()]
    plc = []
    for _ in range(N_PLACEBO):
        perm = np.arange(len(w))
        for g in groups:
            perm[g] = rng.permutation(g)
        plc.append(stats(per_date(w["g"].to_numpy()[perm]).to_numpy())[0])
    wins = int((agg["r1"] < agg["r0"]).sum())
    res = {
        "horizon": h,
        "refused": False,
        "dates": n,
        "beta": beta,
        "rel_ratio": float(rel),
        "dollar_ratio": float(dol),
        "ci_rel": _interval(boot_rel),
        "date_wins": wins,
        "placebo_rel": float(np.mean(plc)),
        "gap_coverage": float(w["has_gap"].mean()),
    }
    res["verdict"] = verdict(res)
    return res


def verdict(res: dict) -> str:
    """PASS | FAIL | VOID per horizon (the prereg's bars)."""
    if res["placebo_rel"] < 1.0:
        return "VOID"
    ok = (
        res["rel_ratio"] <= BAR_REL_RATIO
        and res["ci_rel"][1] < 1.0
        and res["dollar_ratio"] < 1.0
        and res["date_wins"] >= MIN_DATE_WINS
    )
    return "PASS" if ok else "FAIL"


def render(res: dict) -> str:
    if res["refused"]:
        return (
            f"h={res['horizon']}: REFUSED. {res['dates']} scoreable window dates, need {res['need']}. Nothing computed."
        )
    lo, hi = res["ci_rel"]
    return "\n".join(
        [
            f"h={res['horizon']}: {res['dates']} window dates, beta {res['beta']:+.3f}, gap coverage {100 * res['gap_coverage']:.0f}%",
            f"relative MAE ratio (shifted/served mid) {res['rel_ratio']:.4f}  90% CI [{lo:.4f}, {hi:.4f}]",
            f"dollar MAE ratio {res['dollar_ratio']:.4f}",
            f"dates where shifted beats served: {res['date_wins']} of {res['dates']}",
            f"placebo (gap shuffled within date) ratio {res['placebo_rel']:.4f} (must be >= 1)",
            f"verdict: {res['verdict']}",
        ]
    )


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--freeze", metavar="DIR")
    mode.add_argument("--read", action="store_true")
    ap.add_argument("--horizon", type=int, choices=HORIZONS)
    ap.add_argument("--artifact", metavar="DIR")
    ap.add_argument("--archive-dir", type=Path, default=None, help="price-archive dir holding supply-*.parquet")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    from db import ops_store, parquet

    archive = args.archive_dir or Path(parquet.OPS_DIR).parent
    df = prepare(load_outcomes(ops_store.reader(("forecast_outcomes",))), load_supply(archive))
    if args.freeze:
        meta = freeze(df, Path(args.freeze))
        print(f"frozen: beta {meta['beta']}, fit rows {meta['fit_rows']}")
        print(f"sha256 {meta['sha256']}")
        return 0
    if args.horizon is None or not args.artifact:
        ap.error("--read needs --horizon and --artifact")
    res = read(df, load_artifact(Path(args.artifact)), args.horizon)
    print(render(res))
    return 2 if res["refused"] else 0


if __name__ == "__main__":
    sys.exit(main())
