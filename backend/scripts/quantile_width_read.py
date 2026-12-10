#!/usr/bin/env python3
"""Does a frozen quantile-GBM width correction beat the served band and a per-tier multiplier?

Instrument for `docs/research/2026-12-09-quantile-width-preregistration.md`. The fit rows, features,
hyperparameters, window and bars are fixed there; this script only computes the numbers they are
applied to. Read the prereg before the output.

    --freeze DIR      fit once on forecast dates <= FIT_END, calibrate on CAL_START..CAL_END, write the
                      artifact (q10/q90 models, per-horizon scales k_h, per-(h, tier) multiplier
                      baseline, config, SHA256) and print its hash. Commit that hash before any read.
    --read --horizon H  load ONLY the frozen artifact and score the first WINDOW_DATES scoreable forecast
                      dates on or after WINDOW_START. Refuses to run before that many dates exist.

Per primary horizon (h=3, h=7) the verdict is PASS | KILL | UNDERPOWERED | VOID. h=14 is reported,
h=30 is not scored. The read never writes.

    venv/bin/python -m scripts.quantile_width_read --freeze OUT_DIR
    venv/bin/python -m scripts.quantile_width_read --read --horizon 3 --artifact OUT_DIR
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import sys
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent.parent))

from backtest.scoring import excluded_forecast_date, price_tier

logger = logging.getLogger("quantile_width_read")

FEATURES = ["h", "logb", "tier", "hw", "bm", "wedge", "t_az", "t_miss"]
MODEL_HORIZONS = (3, 7, 14)
PRIMARY_HORIZONS = (3, 7)
REPORTED_HORIZONS = (14,)
QUANTILES = (0.10, 0.90)
TARGET = 0.80
ALPHA = 1 - TARGET  # Winkler alpha
TRAIL = 20
TRAIL_MIN = 5
CI = 0.90
N_BOOT = 2000
N_PLACEBO = 200
SEED = 20261209
TIERS = (1, 2, 3)
MIN_BASE_PRICE = 1.0

COVERAGE_TOL_PP = 3.0
BAR_RATIO_SERVED = 0.95
BAR_RATIO_MULT = 0.98
BAR_GAP_PP = 5.0

LGB_PARAMS = dict(
    n_estimators=300,
    learning_rate=0.05,
    num_leaves=15,
    min_child_samples=500,
    subsample=0.8,
    subsample_freq=1,
    colsample_bytree=0.8,
    random_state=SEED,
    verbose=-1,
)


@dataclass(frozen=True)
class Config:
    fit_start: date = date(2026, 8, 20)  # amendment 3: climatology band only (live 2026-08-20)
    fit_end: date = date(2026, 10, 31)
    fit_resolved_by: date = date(2026, 11, 1)
    cal_start: date = date(2026, 11, 1)
    cal_end: date = date(2026, 11, 18)
    cal_resolved_by: date = date(2026, 11, 19)
    window_start: date = date(2026, 11, 19)
    window_dates: int = 20  # the project's MIN_HEADLINE_DATES


DEFAULT_CONFIG = Config()


# --- panel -------------------------------------------------------------------------------------


def _as_date(value) -> date | None:
    if value is None:
        return None
    if isinstance(value, pd.Timestamp):
        return value.date()
    if isinstance(value, date):
        return value
    return pd.Timestamp(str(value)[:10]).date()


def load_frame(read: Callable[[str], list]) -> pd.DataFrame:
    """Served rows >= $1 with an outcome, joined to the forecast row for band_multiplier / wedge."""
    rows = read(
        "SELECT o.item_id, o.forecast_date, o.horizon_days AS h, o.base_price AS b, "
        "o.predicted_price_low AS lo, o.predicted_price_high AS hi, o.actual_price AS a, "
        "o.resolved_at, f.bm, f.wedge "
        "FROM forecast_outcomes o LEFT JOIN ("
        "SELECT item_id, forecast_date, horizon_days, any_value(band_multiplier) AS bm, "
        "any_value(anchor_wedge_pct) AS wedge FROM item_forecasts GROUP BY 1, 2, 3) f "
        "ON f.item_id = o.item_id AND f.forecast_date = o.forecast_date AND f.horizon_days = o.horizon_days "
        f"WHERE o.base_price >= {MIN_BASE_PRICE} AND o.actual_price IS NOT NULL "
        "AND o.predicted_price_low IS NOT NULL AND o.predicted_price_high IS NOT NULL"
    )
    cols = ["item_id", "forecast_date", "h", "b", "lo", "hi", "a", "resolved_at", "bm", "wedge"]
    return pd.DataFrame([tuple(getattr(r, c) for c in cols) for r in rows], columns=cols)


def prepare(raw: pd.DataFrame) -> pd.DataFrame:
    """Derived columns. Trailing item behaviour for a row uses only outcomes `h` rows earlier or older,
    i.e. already resolved on its forecast date."""
    df = raw.copy()
    df["forecast_date"] = df["forecast_date"].map(_as_date)
    df = df[df["forecast_date"].notna()]
    df = df[df["forecast_date"].map(lambda d: excluded_forecast_date(d) is None)]
    df["resolved_at"] = pd.to_datetime(df["resolved_at"])
    for c in ("b", "lo", "hi", "a", "bm", "wedge"):
        df[c] = df[c].astype(float)
    df["lo_r"] = df["lo"] / df["b"] - 1
    df["hi_r"] = df["hi"] / df["b"] - 1
    df["hw"] = (df["hi_r"] - df["lo_r"]) / 2
    df = df[df["hw"] > 0].copy()
    df["r"] = df["a"] / df["b"] - 1
    df["z"] = df["r"] / df["hw"]
    df["tier"] = df["b"].map(price_tier)
    df["logb"] = np.log(df["b"])
    df["served_hit"] = ((df["a"] >= df["lo"]) & (df["a"] <= df["hi"])).astype(float)
    df["az"] = df["z"].abs()
    df["miss"] = 1.0 - df["served_hit"]
    df = df.sort_values(["item_id", "h", "forecast_date"]).reset_index(drop=True)
    parts = []
    for h, g in df.groupby("h"):
        grp = g.groupby("item_id")
        for name, col in (("t_az", "az"), ("t_miss", "miss")):
            roll = grp[col].transform(lambda s: s.rolling(TRAIL, min_periods=TRAIL_MIN).mean())
            g = g.assign(**{name: roll.groupby(g["item_id"]).shift(int(h))})
        parts.append(g)
    return pd.concat(parts).sort_index() if parts else df.assign(t_az=np.nan, t_miss=np.nan)


# --- scoring -----------------------------------------------------------------------------------


def winkler(a, lo, hi, alpha: float = ALPHA):
    """Interval score: width plus (2/alpha) times the miss distance."""
    return (hi - lo) + (2 / alpha) * np.maximum(lo - a, 0) + (2 / alpha) * np.maximum(a - hi, 0)


def _score(df: pd.DataFrame, lo, hi) -> np.ndarray:
    return (winkler(df["a"].to_numpy(), np.asarray(lo), np.asarray(hi)) / df["b"].to_numpy()).astype(float)


# --- freeze ------------------------------------------------------------------------------------


def _fit_quantiles(train: pd.DataFrame) -> dict[float, object]:
    import lightgbm as lgb

    models = {}
    for q in QUANTILES:
        m = lgb.LGBMRegressor(objective="quantile", alpha=q, **LGB_PARAMS)
        m.fit(train[FEATURES], train["z"])
        models[q] = m
    return models


def _raw_band(models, d: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
    zl = np.asarray(models[QUANTILES[0]].predict(d[FEATURES]))
    zh = np.asarray(models[QUANTILES[1]].predict(d[FEATURES]))
    return np.minimum(zl, zh - 1e-3), np.maximum(zh, zl + 1e-3)


def _scaled(zl, zh, k):
    mid, half = (zl + zh) / 2, np.maximum((zh - zl) / 2, 1e-3) * k
    return mid - half, mid + half


def freeze_panels(df: pd.DataFrame, cfg: Config = DEFAULT_CONFIG) -> tuple[pd.DataFrame, pd.DataFrame]:
    """The fit and calibration rows every arm uses. Raises on an empty panel or a missing horizon."""
    fd = df["forecast_date"]
    train = df[
        (fd >= cfg.fit_start)
        & (fd <= cfg.fit_end)
        & (df["resolved_at"] <= pd.Timestamp(cfg.fit_resolved_by))
        & df["h"].isin(MODEL_HORIZONS)
    ]
    cal = df[
        (fd >= cfg.cal_start)
        & (fd <= cfg.cal_end)
        & (df["resolved_at"] <= pd.Timestamp(cfg.cal_resolved_by))
        & df["h"].isin(MODEL_HORIZONS)
    ]
    if train.empty or cal.empty:
        raise ValueError(f"empty freeze panel: {len(train)} fit rows, {len(cal)} calibration rows")
    for h in MODEL_HORIZONS:
        if (cal["h"] == h).sum() == 0:
            raise ValueError(f"no calibration rows at h={h}")
    return train, cal


def multiplier_baseline(cal: pd.DataFrame) -> tuple[dict, dict]:
    """Per-(h, tier) and per-h pooled 0.80 quantile of |z|: baseline (b) of the prereg."""
    mult, pooled = {}, {}
    for h in MODEL_HORIZONS:
        ch = cal[cal["h"] == h]
        pooled[h] = float(np.quantile(ch["z"].abs(), TARGET))
        for t in TIERS:
            ct = ch[ch["tier"] == t]
            mult[f"{h}:{t}"] = float(np.quantile(ct["z"].abs(), TARGET)) if len(ct) else pooled[h]
    return mult, pooled


def freeze(df: pd.DataFrame, out_dir: Path, cfg: Config = DEFAULT_CONFIG) -> dict:
    """Fit once, calibrate once, write the artifact. Refuses to overwrite one."""
    out_dir = Path(out_dir)
    if (out_dir / "config.json").exists():
        raise FileExistsError(f"{out_dir} already holds a frozen artifact; the freeze is one-time")
    train, cal = freeze_panels(df, cfg)
    models = _fit_quantiles(train)
    k = {}
    for h in MODEL_HORIZONS:
        ch = cal[cal["h"] == h]
        zl, zh = _raw_band(models, ch)
        mid, half = (zl + zh) / 2, np.maximum((zh - zl) / 2, 1e-3)
        k[h] = float(np.quantile(np.abs(ch["z"].to_numpy() - mid) / half, TARGET))
    mult, pooled = multiplier_baseline(cal)
    out_dir.mkdir(parents=True, exist_ok=True)
    for q, m in models.items():
        m.booster_.save_model(str(out_dir / f"q{int(q * 100):02d}.txt"))
    meta = {
        "config": {k_: str(v) for k_, v in asdict(cfg).items()},
        "features": FEATURES,
        "k": k,
        "multiplier": mult,
        "multiplier_pooled": pooled,
        "fit_rows": len(train),
        "cal_rows": len(cal),
        "lgb_params": {k_: v for k_, v in LGB_PARAMS.items()},
    }
    (out_dir / "config.json").write_text(json.dumps(meta, indent=2, sort_keys=True))
    meta["sha256"] = artifact_hash(out_dir)
    return meta


def artifact_hash(art: Path) -> str:
    h = hashlib.sha256()
    for name in ("config.json", "q10.txt", "q90.txt"):
        h.update((Path(art) / name).read_bytes())
    return h.hexdigest()


class Artifact:
    """The frozen models and constants. Loading never refits."""

    def __init__(self, path: Path):
        import lightgbm as lgb

        self.path = Path(path)
        self.meta = json.loads((self.path / "config.json").read_text())
        self.k = {int(h): v for h, v in self.meta["k"].items()}
        self.mult = self.meta["multiplier"]
        self.pooled = {int(h): v for h, v in self.meta["multiplier_pooled"].items()}
        self.boosters = {q: lgb.Booster(model_file=str(self.path / f"q{int(q * 100):02d}.txt")) for q in QUANTILES}

    def model_band(self, d: pd.DataFrame, h: int):
        x = d[FEATURES]
        zl = self.boosters[QUANTILES[0]].predict(x)
        zh = self.boosters[QUANTILES[1]].predict(x)
        zl, zh = np.minimum(zl, zh - 1e-3), np.maximum(zh, zl + 1e-3)
        return zl, zh

    def model_interval(self, d: pd.DataFrame, h: int, zl=None, zh=None):
        if zl is None:
            zl, zh = self.model_band(d, h)
        zl, zh = _scaled(zl, zh, self.k[h])
        return d["b"].to_numpy() * (1 + zl * d["hw"].to_numpy()), d["b"].to_numpy() * (1 + zh * d["hw"].to_numpy())

    def mult_interval(self, d: pd.DataFrame, h: int):
        m = d["tier"].map(lambda t: self.mult.get(f"{h}:{int(t)}", self.pooled[h])).to_numpy(dtype=float)
        half = m * d["hw"].to_numpy() * d["b"].to_numpy()
        return d["b"].to_numpy() - half, d["b"].to_numpy() + half


# --- statistics --------------------------------------------------------------------------------


def window_rows(df: pd.DataFrame, h: int, cfg: Config) -> tuple[pd.DataFrame, int]:
    d = df[(df["h"] == h) & (df["forecast_date"] >= cfg.window_start)]
    dates = sorted(d["forecast_date"].unique())
    return d[d["forecast_date"].isin(dates[: cfg.window_dates])].reset_index(drop=True), len(dates)


def _per_date(w: pd.DataFrame, cols: dict[str, np.ndarray]) -> pd.DataFrame:
    """Per-date sums of each column, plus tier-1/tier-3 hit sums and counts for the gap."""
    t = pd.DataFrame({"date": w["forecast_date"].to_numpy(), "n": 1.0, **cols})
    for tier in (1, 3):
        mask = (w["tier"].to_numpy() == tier).astype(float)
        t[f"n{tier}"] = mask
        t[f"mh{tier}"] = mask * cols["m_hit"]
    return t.groupby("date").sum().sort_index()


def _stats(arr: np.ndarray, names: list[str]) -> dict[str, float]:
    s = dict(zip(names, arr.sum(axis=0), strict=True))
    gap = 100 * (s["mh3"] / s["n3"] - s["mh1"] / s["n1"]) if s["n1"] and s["n3"] else float("nan")
    return {
        "coverage": 100 * s["m_hit"] / s["n"],
        "ratio_served": s["m_is"] / s["s_is"],
        "ratio_mult": s["m_is"] / s["x_is"],
        "gap": gap,
    } | ({"ratio_rival": s["m_is"] / s["r_is"]} if "r_is" in s else {})


def block_bootstrap(agg: np.ndarray, names: list[str], block: int, n_boot: int, rng) -> dict[str, np.ndarray]:
    n = agg.shape[0]
    block = max(1, min(block, n))
    n_blocks = int(np.ceil(n / block))
    out = {k: np.empty(n_boot) for k in _stats(agg, names)}
    for b in range(n_boot):
        starts = rng.integers(0, n - block + 1, size=n_blocks)
        idx = np.concatenate([np.arange(s, s + block) for s in starts])[:n]
        st = _stats(agg[idx], names)
        for k, v in st.items():
            out[k][b] = v
    return out


def interval(draws: np.ndarray, level: float = CI) -> tuple[float, float]:
    tail = (1 - level) / 2
    finite = draws[np.isfinite(draws)]
    if finite.size == 0:
        return float("nan"), float("nan")
    return float(np.quantile(finite, tail)), float(np.quantile(finite, 1 - tail))


def placebo_ratio(w, art: Artifact, h: int, n_perm: int, rng) -> float:
    """Mean ratio (shuffled-model score / multiplier score). Offsets are permuted within forecast date."""
    zl0, zh0 = art.model_band(w, h)
    xl, xh = art.mult_interval(w, h)
    x_is = _score(w, xl, xh).sum()
    groups = [np.flatnonzero(w["forecast_date"].to_numpy() == d) for d in w["forecast_date"].unique()]
    out = []
    for _ in range(n_perm):
        perm = np.arange(len(w))
        for g in groups:
            perm[g] = rng.permutation(g)
        lo, hi = art.model_interval(w, h, zl0[perm], zh0[perm])
        out.append(_score(w, lo, hi).sum() / x_is)
    return float(np.mean(out))


def verdict(res: dict) -> str:
    """PASS | KILL | UNDERPOWERED | VOID for one primary horizon (the prereg's bars)."""
    if res["placebo_ratio"] <= 1.0:
        return "VOID"
    cov = res["coverage"]
    if abs(cov - 100 * TARGET) > COVERAGE_TOL_PP:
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
    )
    return "PASS" if ok else "UNDERPOWERED"


def rival_verdict(res: dict) -> str:
    """Challenger bar (amendment 2): the base verdict must PASS and the challenger must also beat the
    frozen LightGBM arm, ratio <= 1 with the 90% upper bound < 1."""
    if res["verdict"] != "PASS":
        return res["verdict"]
    _lo, hi = res["ci"]["ratio_rival"]
    return "PASS" if res["ratio_rival"] <= 1.0 and hi < 1.0 else "NO_GAIN_OVER_LGBM"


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


def read_horizon(
    df: pd.DataFrame,
    art: Artifact,
    h: int,
    cfg: Config = DEFAULT_CONFIG,
    seed: int = SEED,
    rival: Artifact | None = None,
) -> dict:
    """Score one horizon. `refused` is set when the window is short (nothing else is computed).
    With *rival* (the frozen LightGBM arm), the challenger's score ratio against it is added."""
    w, n_dates = window_rows(df, h, cfg)
    if n_dates < cfg.window_dates:
        return {"horizon": h, "refused": True, "dates": n_dates, "need": cfg.window_dates}
    rng = np.random.default_rng(seed)
    mlo, mhi = art.model_interval(w, h)
    xlo, xhi = art.mult_interval(w, h)
    cols = {
        "m_hit": ((w["a"] >= mlo) & (w["a"] <= mhi)).to_numpy(float),
        "m_is": _score(w, mlo, mhi),
        "s_is": _score(w, w["lo"], w["hi"]),
        "x_is": _score(w, xlo, xhi),
        "m_w": (mhi - mlo) / w["b"].to_numpy(),
        "s_w": (w["hi"] - w["lo"]).to_numpy() / w["b"].to_numpy(),
        "s_hit": w["served_hit"].to_numpy(),
        "x_hit": ((w["a"] >= xlo) & (w["a"] <= xhi)).to_numpy(float),
    }
    if rival is not None:
        rlo, rhi = rival.model_interval(w, h)
        cols["r_is"] = _score(w, rlo, rhi)
    pd_ = _per_date(w, cols)
    names = list(pd_.columns)
    agg = pd_.to_numpy()
    point = _stats(agg, names)
    draws = block_bootstrap(agg, names, h, N_BOOT, rng)
    res = {"horizon": h, "refused": False, "dates": int(n_dates and cfg.window_dates), **point}
    res["ci"] = {k: interval(v) for k, v in draws.items()}
    res["placebo_ratio"] = placebo_ratio(w, art, h, N_PLACEBO, rng)
    tot = agg.sum(axis=0)
    s = dict(zip(names, tot, strict=True))
    res["cov_served"] = 100 * s["s_hit"] / s["n"]
    res["cov_mult"] = 100 * s["x_hit"] / s["n"]
    res["width_model"], res["width_served"] = s["m_w"] / s["n"], s["s_w"] / s["n"]
    res["tier_cov"] = {
        t: 100 * cols["m_hit"][(w["tier"] == t).to_numpy()].mean() for t in TIERS if (w["tier"] == t).any()
    }
    res["verdict"] = verdict(res) if h in PRIMARY_HORIZONS else "REPORT_ONLY"
    if rival is not None:
        res["verdict_vs_rival"] = rival_verdict(res) if h in PRIMARY_HORIZONS else "REPORT_ONLY"
    return res


def render(res: dict) -> str:
    h = res["horizon"]
    if res["refused"]:
        return f"h={h}: REFUSED. {res['dates']} scoreable window dates, need {res['need']}. Nothing computed."
    lo, hi = (lambda k: res["ci"][k])("ratio_served"), res["ci"]["ratio_mult"]
    pct = int(CI * 100)
    return "\n".join(
        [
            f"h={h}: {res['dates']} window dates",
            f"coverage  model {res['coverage']:.1f}%  served {res['cov_served']:.1f}%  multiplier {res['cov_mult']:.1f}%",
            f"width     model {res['width_model']:.3f}  served {res['width_served']:.3f}",
            f"score ratio vs served     {res['ratio_served']:.3f}  {pct}% CI [{lo[0]:.3f}, {lo[1]:.3f}]",
            f"score ratio vs multiplier {res['ratio_mult']:.3f}  {pct}% CI [{hi[0]:.3f}, {hi[1]:.3f}]",
            f"tier gap G = {res['gap']:+.1f}pp; model coverage by tier "
            + ", ".join(f"{t}: {c:.1f}%" for t, c in res["tier_cov"].items()),
            f"placebo (shuffled-offset score / multiplier score) = {res['placebo_ratio']:.3f} (must exceed 1)",
            f"verdict: {res['verdict']}",
        ]
        + (
            [
                f"score ratio vs LightGBM arm {res['ratio_rival']:.3f}  {pct}% CI "
                f"[{res['ci']['ratio_rival'][0]:.3f}, {res['ci']['ratio_rival'][1]:.3f}]",
                f"challenger verdict: {res['verdict_vs_rival']}",
            ]
            if "ratio_rival" in res
            else []
        )
    )


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--freeze", metavar="DIR")
    mode.add_argument("--read", action="store_true")
    ap.add_argument("--horizon", type=int, choices=PRIMARY_HORIZONS + REPORTED_HORIZONS)
    ap.add_argument("--artifact", metavar="DIR")
    ap.add_argument("--nn-artifact", metavar="DIR", help="score the PyTorch challenger; --artifact is then its rival")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    from db import ops_store

    read = ops_store.reader(("forecast_outcomes", "item_forecasts"))
    df = prepare(load_frame(read))
    if args.freeze:
        meta = freeze(df, Path(args.freeze))
        print(f"frozen: fit {meta['fit_rows']:,} rows, calibration {meta['cal_rows']:,} rows, k={meta['k']}")
        print(f"sha256 {meta['sha256']}")
        return 0
    if args.horizon is None or not args.artifact:
        ap.error("--read needs --horizon and --artifact")
    if args.nn_artifact:
        from scripts.quantile_width_nn import NNArtifact

        res = read_horizon(df, NNArtifact(Path(args.nn_artifact)), args.horizon, rival=Artifact(Path(args.artifact)))
    else:
        res = read_horizon(df, Artifact(Path(args.artifact)), args.horizon)
    print(render(res))
    return 2 if res["refused"] else 0


if __name__ == "__main__":
    sys.exit(main())
