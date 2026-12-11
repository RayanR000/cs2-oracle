#!/usr/bin/env python3
"""h=30 learned band width: freeze once, read once.

Instrument for `docs/research/2026-12-11-quantile-width-h30-preregistration.md`. It reuses the frozen
h=3/7/14 instrument (`quantile_width_read.py`, untouched) for the panel, the LightGBM fit, the
artifact format and the scoring, and changes only what h=30 needs: its own fit/calibration split, a
window that starts earlier, a shorter bootstrap block, and the bars below.

    venv/bin/python -m scripts.quantile_width_h30 --freeze OUT_DIR
    venv/bin/python -m scripts.quantile_width_h30 --read --artifact OUT_DIR

`--read` loads only the frozen artifact, refuses (exit 2, nothing computed) before WINDOW_DATES
scoreable forecast dates exist, and never writes.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent.parent))

from scripts import quantile_width_read as qw

logger = logging.getLogger("quantile_width_h30")

H = 30
BLOCK_DATES = 7  # forecast-date block for the bootstrap. A 30-day label window overlaps ~4x across 20 dates.
COVERAGE_TOL_PP = 5.0  # wider than h<=14 (3pp): ~1 independent 30-day window, and k is fit on one regime
BAR_RATIO_SERVED = 0.95
BAR_RATIO_MULT = 0.98
BAR_GAP_PP = 5.0
MIN_DATE_WINS = 15  # of 20 dates the model must beat the served band on


@dataclass(frozen=True)
class Config:
    fit_start: date = date(2026, 8, 20)
    fit_end: date = date(2026, 10, 10)
    fit_resolved_by: date = date(2026, 11, 11)
    cal_start: date = date(2026, 10, 11)
    cal_end: date = date(2026, 11, 10)
    cal_resolved_by: date = date(2026, 12, 11)
    window_start: date = date(2026, 11, 11)
    window_dates: int = 20


DEFAULT_CONFIG = Config()


def panels(df: pd.DataFrame, cfg: Config = DEFAULT_CONFIG) -> tuple[pd.DataFrame, pd.DataFrame]:
    d = df[df["h"] == H]
    fd = d["forecast_date"]
    train = d[(fd >= cfg.fit_start) & (fd <= cfg.fit_end) & (d["resolved_at"] <= pd.Timestamp(cfg.fit_resolved_by))]
    cal = d[(fd >= cfg.cal_start) & (fd <= cfg.cal_end) & (d["resolved_at"] <= pd.Timestamp(cfg.cal_resolved_by))]
    if train.empty or cal.empty:
        raise ValueError(f"empty h=30 panel: {len(train)} fit rows, {len(cal)} calibration rows")
    return train, cal


def freeze(df: pd.DataFrame, out_dir: Path, cfg: Config = DEFAULT_CONFIG) -> dict:
    out_dir = Path(out_dir)
    if (out_dir / "config.json").exists():
        raise FileExistsError(f"{out_dir} already holds a frozen artifact; the freeze is one-time")
    train, cal = panels(df, cfg)
    models = qw._fit_quantiles(train)
    zl, zh = qw._raw_band(models, cal)
    mid, half = (zl + zh) / 2, np.maximum((zh - zl) / 2, 1e-3)
    k = float(np.quantile(np.abs(cal["z"].to_numpy() - mid) / half, qw.TARGET))
    pooled = float(np.quantile(cal["z"].abs(), qw.TARGET))
    mult = {}
    for t in qw.TIERS:
        ct = cal[cal["tier"] == t]
        mult[f"{H}:{t}"] = float(np.quantile(ct["z"].abs(), qw.TARGET)) if len(ct) else pooled
    out_dir.mkdir(parents=True, exist_ok=True)
    for q, m in models.items():
        m.booster_.save_model(str(out_dir / f"q{int(q * 100):02d}.txt"))
    meta = {
        "config": {k_: str(v) for k_, v in asdict(cfg).items()},
        "features": qw.FEATURES,
        "k": {str(H): k},
        "multiplier": mult,
        "multiplier_pooled": {str(H): pooled},
        "fit_rows": len(train),
        "cal_rows": len(cal),
        "lgb_params": dict(qw.LGB_PARAMS),
    }
    (out_dir / "config.json").write_text(json.dumps(meta, indent=2, sort_keys=True))
    meta["sha256"] = qw.artifact_hash(out_dir)
    return meta


def verdict(res: dict) -> str:
    """PASS | KILL | UNDERPOWERED | VOID (the prereg's bars)."""
    if res["placebo_ratio"] <= 1.0:
        return "VOID"
    if abs(res["coverage"] - 100 * qw.TARGET) > COVERAGE_TOL_PP:
        return "KILL"
    lo_m, hi_m = res["ci"]["ratio_mult"]
    if lo_m <= 1.0 <= hi_m:
        return "KILL"
    ok = (
        res["ratio_served"] <= BAR_RATIO_SERVED
        and res["ci"]["ratio_served"][1] < 1.0
        and res["ratio_mult"] <= BAR_RATIO_MULT
        and hi_m < 1.0
        and abs(res["gap"]) <= BAR_GAP_PP
        and res["date_wins"] >= MIN_DATE_WINS
    )
    return "PASS" if ok else "UNDERPOWERED"


def read(df: pd.DataFrame, art: qw.Artifact, cfg: Config = DEFAULT_CONFIG, seed: int = qw.SEED) -> dict:
    d = df[(df["h"] == H) & (df["forecast_date"] >= cfg.window_start)]
    dates = sorted(d["forecast_date"].unique())
    if len(dates) < cfg.window_dates:
        return {"horizon": H, "refused": True, "dates": len(dates), "need": cfg.window_dates}
    w = d[d["forecast_date"].isin(dates[: cfg.window_dates])].reset_index(drop=True)
    rng = np.random.default_rng(seed)
    mlo, mhi = art.model_interval(w, H)
    xlo, xhi = art.mult_interval(w, H)
    cols = {
        "m_hit": ((w["a"] >= mlo) & (w["a"] <= mhi)).to_numpy(float),
        "m_is": qw._score(w, mlo, mhi),
        "s_is": qw._score(w, w["lo"], w["hi"]),
        "x_is": qw._score(w, xlo, xhi),
        "m_w": (mhi - mlo) / w["b"].to_numpy(),
        "s_w": (w["hi"] - w["lo"]).to_numpy() / w["b"].to_numpy(),
        "s_hit": w["served_hit"].to_numpy(),
        "x_hit": ((w["a"] >= xlo) & (w["a"] <= xhi)).to_numpy(float),
    }
    pd_ = qw._per_date(w, cols)
    names = list(pd_.columns)
    agg = pd_.to_numpy()
    res = {"horizon": H, "refused": False, "dates": len(pd_), **qw._stats(agg, names)}
    draws = qw.block_bootstrap(agg, names, BLOCK_DATES, qw.N_BOOT, rng)
    res["ci"] = {k: qw.interval(v) for k, v in draws.items()}
    res["placebo_ratio"] = qw.placebo_ratio(w, art, H, qw.N_PLACEBO, rng)
    res["date_wins"] = int((pd_["m_is"] < pd_["s_is"]).sum())
    s = dict(zip(names, agg.sum(axis=0), strict=True))
    res["cov_served"], res["cov_mult"] = 100 * s["s_hit"] / s["n"], 100 * s["x_hit"] / s["n"]
    res["width_model"], res["width_served"] = s["m_w"] / s["n"], s["s_w"] / s["n"]
    res["tier_cov"] = {
        t: 100 * cols["m_hit"][(w["tier"] == t).to_numpy()].mean() for t in qw.TIERS if (w["tier"] == t).any()
    }
    res["verdict"] = verdict(res)
    return res


def render(res: dict) -> str:
    if res["refused"]:
        return f"h=30: REFUSED. {res['dates']} scoreable window dates, need {res['need']}. Nothing computed."
    a, m = res["ci"]["ratio_served"], res["ci"]["ratio_mult"]
    return "\n".join(
        [
            f"h=30: {res['dates']} window dates",
            f"coverage  model {res['coverage']:.1f}%  served {res['cov_served']:.1f}%  multiplier {res['cov_mult']:.1f}%",
            f"width     model {res['width_model']:.3f}  served {res['width_served']:.3f}",
            f"score ratio vs served     {res['ratio_served']:.3f}  90% CI [{a[0]:.3f}, {a[1]:.3f}]",
            f"score ratio vs multiplier {res['ratio_mult']:.3f}  90% CI [{m[0]:.3f}, {m[1]:.3f}]",
            f"dates where model beats served: {res['date_wins']} of {res['dates']}",
            f"tier gap G = {res['gap']:+.1f}pp; model coverage by tier "
            + ", ".join(f"{t}: {c:.1f}%" for t, c in res["tier_cov"].items()),
            f"placebo (shuffled-offset score / multiplier score) = {res['placebo_ratio']:.3f} (must exceed 1)",
            f"verdict: {res['verdict']}",
        ]
    )


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--freeze", metavar="DIR")
    mode.add_argument("--read", action="store_true")
    ap.add_argument("--artifact", metavar="DIR")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    from db import ops_store

    df = qw.prepare(qw.load_frame(ops_store.reader(("forecast_outcomes", "item_forecasts"))))
    if args.freeze:
        meta = freeze(df, Path(args.freeze))
        print(f"frozen: fit {meta['fit_rows']:,} rows, calibration {meta['cal_rows']:,} rows, k={meta['k']}")
        print(f"sha256 {meta['sha256']}")
        return 0
    if not args.artifact:
        ap.error("--read needs --artifact")
    res = read(df, qw.Artifact(Path(args.artifact)))
    print(render(res))
    return 2 if res["refused"] else 0


if __name__ == "__main__":
    sys.exit(main())
