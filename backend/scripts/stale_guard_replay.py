"""Acceptance replay for the stale-source guard (run once).

Protocol: docs/research/artifacts/stale-source-guard-2026-12-21/config.json,
frozen before any run. Two arms differ only in ``STALE_RUN_DAYS`` (0 = the
pre-guard vote, 8 = the guard). Each trains once at ``REPLAY_ANCHOR`` into its
own model dir, serves every anchor in the config, and both are scored against
outcomes voted WITH the guard: the clean price is the truth either way.

    venv/bin/python -m scripts.stale_guard_replay train  <arm> <model_dir>
    venv/bin/python -m scripts.stale_guard_replay serve  <arm> <model_dir> <out_dir>
    venv/bin/python -m scripts.stale_guard_replay score  <out_dir> [guarded|control]

``train`` and ``serve`` each run in their own process per arm so no module
state (caches, env-derived constants) crosses arms.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(message)s")
logger = logging.getLogger(__name__)

BACKEND = Path(__file__).resolve().parents[1]
CONFIG = BACKEND.parent / "docs/research/artifacts/stale-source-guard-2026-12-21/config.json"

# .github/workflows/price-forecast.yml, forecast step env (2026-12-21).
PRODUCTION_ENV = {
    "ENVIRONMENT": "production",
    "DEBUG": "false",
    "CV_DIAGNOSTIC_CLASSIFIER": "0",
    "ENGINEERED_CACHE": "0",
    "SKIP_REGIMES": "1",
    "EXCEEDANCE_HEAD": "1",
    "FEATURE_NATIVE_NAN": "1",
    "ANCHOR_AUDIT": "1",
    "ANOMALY_GBM": "1",
    "CENTRE_OBJECTIVE": "30:regression",
}


def config_path() -> Path:
    """The frozen protocol to run: ``REPLAY_CONFIG`` names another replay's
    config (the spike guard reuses this instrument), else the stale guard's."""
    return Path(os.environ["REPLAY_CONFIG"]) if os.environ.get("REPLAY_CONFIG") else CONFIG


def load_config(path: Path | None = None) -> dict:
    return json.loads((path or config_path()).read_text())


def yardstick_env(cfg: dict, yardstick: str) -> dict:
    """Every voting flag of the yardstick arm, so outcomes vote exactly as
    that arm does."""
    return dict(cfg["arms"][yardstick])


def arm_env(cfg: dict, arm: str, model_dir: str) -> dict:
    env = dict(os.environ)
    env.update(PRODUCTION_ENV)
    env.update(cfg["arms"][arm])
    env["FORECAST_MODEL_DIR"] = model_dir
    env["VOTED_CACHE"] = "0"
    return env


# ---------------------------------------------------------------- scoring


def tier_of(price: float, edges=(1, 5, 20, 100)) -> str:
    if price < edges[1]:
        return "T1"
    if price < edges[2]:
        return "T2"
    if price < edges[3]:
        return "T3"
    return "T4"


def interval_score(low, high, real, current, alpha: float = 0.2) -> np.ndarray:
    """Winkler interval score divided by the served quote (lower is better)."""
    low, high, real, current = (np.asarray(x, dtype=float) for x in (low, high, real, current))
    s = (high - low) + (2 / alpha) * np.clip(low - real, 0, None) + (2 / alpha) * np.clip(real - high, 0, None)
    return s / current


def paired_frame(served: pd.DataFrame, outcomes: pd.DataFrame, floor: float = 1.0) -> pd.DataFrame:
    """Rows scoreable in BOTH arms.

    ``served``: arm, anchor, h, item_id, current, mid, low, high.
    ``outcomes``: anchor, h, item_id, realised.
    """
    s = served[(served["current"] >= floor) & np.isfinite(served["low"]) & np.isfinite(served["high"])]
    s = s.merge(outcomes, on=["anchor", "h", "item_id"], how="inner")
    s = s[s["realised"] > 0]
    arms = s["arm"].nunique()
    both = s.groupby(["anchor", "h", "item_id"])["arm"].transform("nunique") == arms
    s = s[both].copy()
    s["is"] = interval_score(s["low"], s["high"], s["realised"], s["current"])
    s["cov"] = ((s["realised"] >= s["low"]) & (s["realised"] <= s["high"])).astype(float)
    s["rel_ae"] = (s["mid"] - s["realised"]).abs() / s["realised"]
    # One tier per (anchor, h, item), from the guarded arm's quote, so a tier
    # cell holds the same rows in both arms (the arms quote different prices).
    ref_arm = "guarded" if (s["arm"] == "guarded").any() else s["arm"].iloc[0] if len(s) else None
    tier_src = s[s["arm"] == ref_arm][["anchor", "h", "item_id", "current"]].rename(columns={"current": "_tier_px"})
    s = s.merge(tier_src, on=["anchor", "h", "item_id"], how="left")
    s["tier"] = s["_tier_px"].map(tier_of)
    return s.drop(columns="_tier_px")


def block_bootstrap_ratio(per_anchor: pd.DataFrame, block: int, n: int, seed: int) -> tuple[float, float]:
    """95% CI of sum(guarded)/sum(control) resampling moving blocks of anchors.

    ``per_anchor``: index = anchor (sorted), columns ``control``, ``guarded``
    holding per-anchor sums of the metric over the same paired rows.
    """
    rng = np.random.default_rng(seed)
    c = per_anchor["control"].to_numpy(dtype=float)
    g = per_anchor["guarded"].to_numpy(dtype=float)
    k = len(c)
    block = max(1, min(block, k))
    starts = np.arange(k - block + 1)
    n_blocks = int(np.ceil(k / block))
    ratios = np.empty(n)
    for i in range(n):
        idx = np.concatenate([np.arange(s, s + block) for s in rng.choice(starts, n_blocks)])[:k]
        ratios[i] = g[idx].sum() / c[idx].sum()
    lo, hi = np.percentile(ratios, [2.5, 97.5])
    return float(lo), float(hi)


def score(paired: pd.DataFrame, cfg: dict) -> dict:
    boot = cfg["scoring"]["bootstrap"]
    out: dict = {"cells": [], "verdict": {}}
    for h in cfg["horizons"]:
        ph = paired[paired["h"] == h]
        for tier in ["ALL", "T1", "T2", "T3", "T4"]:
            pt = ph if tier == "ALL" else ph[ph["tier"] == tier]
            if pt.empty:
                continue
            row = {
                "h": h,
                "tier": tier,
                "n_control": int((pt["arm"] == "control").sum()),
                "n_guarded": int((pt["arm"] == "guarded").sum()),
                "n_anchors": int(pt["anchor"].nunique()),
            }
            for arm in ("control", "guarded"):
                pa = pt[pt["arm"] == arm]
                row[f"{arm}_cov"] = float(pa["cov"].mean())
                row[f"{arm}_is"] = float(pa["is"].mean())
                row[f"{arm}_rel_mae"] = float(pa["rel_ae"].mean())
            row["is_ratio"] = row["guarded_is"] / row["control_is"]
            row["rel_mae_ratio"] = row["guarded_rel_mae"] / row["control_rel_mae"]
            per_anchor = pt.pivot_table(index="anchor", columns="arm", values="is", aggfunc="sum").sort_index()
            row["is_ratio_ci95"] = block_bootstrap_ratio(
                per_anchor, boot["block_anchors"][str(h)], boot["resamples"], boot["seed"]
            )
            out["cells"].append(row)
        all_row = next(r for r in out["cells"] if r["h"] == h and r["tier"] == "ALL")
        # The bar is the config's: 1.00 for the guards, a non-inferiority margin for a
        # pure data correction (csfloat-cents-2026-12-23).
        out["verdict"][str(h)] = "PASS" if all_row["is_ratio"] <= cfg.get("ship_ratio_max", 1.0) else "FAIL"
    out["ship"] = all(v == "PASS" for v in out["verdict"].values())
    return out


# ---------------------------------------------------------------- legs


def train(arm: str, model_dir: str) -> int:
    cfg = load_config()
    env = arm_env(cfg, arm, model_dir)
    t = cfg["train"]
    env.update(
        {
            "REPLAY_ANCHOR": t["REPLAY_ANCHOR"],
            "FORCE_RETRAIN": t["FORCE_RETRAIN"],
            "TRAIN_HORIZONS": t["TRAIN_HORIZONS"],
        }
    )
    cmd = [sys.executable, "scripts/forecast_prices.py", t["mode"]]
    logger.info(f"train {arm}: {' '.join(cmd)} (model_dir={model_dir})")
    return subprocess.call(cmd, cwd=BACKEND, env=env)


def serve(arm: str, model_dir: str, out_dir: str) -> int:
    """Serve every anchor with this arm's artifact; one parquet per arm."""
    cfg = load_config()
    os.environ.update(arm_env(cfg, arm, model_dir))
    from models.forecaster import ItemForecaster

    from scripts.replay_serving import _served_rows

    rows = []
    for anchor in cfg["serve_anchors"]:
        os.environ["REPLAY_ANCHOR"] = anchor
        fc = ItemForecaster(serving_reads=True, prune_failed_groups=False, model_dir=model_dir)
        if not fc.load_models():
            logger.error(f"{arm}: no artifact in {model_dir}")
            return 2
        served = fc.predict()
        for h in cfg["horizons"]:
            fr = _served_rows(served, h)
            if fr.empty:
                continue
            fr = fr.assign(arm=arm, anchor=anchor, h=h)
            rows.append(fr[["arm", "anchor", "h", "item_id", "current", "mid", "low", "high"]])
        logger.info(f"{arm} @ {anchor}: {len(served):,} served items")
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    pd.concat(rows, ignore_index=True).to_parquet(out / f"served_{arm}.parquet")
    return 0


def result_name(yardstick: str) -> str:
    """``result.json`` is the preregistered read (guarded yardstick); any other
    yardstick is a secondary read in its own file."""
    return "result.json" if yardstick == "guarded" else f"result_{yardstick}_yardstick.json"


def outcomes_frame(cfg: dict, yardstick: str = "guarded") -> pd.DataFrame:
    """Realised prices voted as ``yardstick``'s arm votes, resolved as
    replay_serving does. The preregistered read uses the guarded arm; the
    control yardstick is the secondary read the review asked for (each arm
    then scores on a basis only one of them quoted from)."""
    os.environ.pop("REPLAY_ANCHOR", None)
    os.environ.update(yardstick_env(cfg, yardstick))
    os.environ["VOTED_CACHE"] = "0"
    from models.forecaster import ItemForecaster

    from scripts.replay_serving import _resolve

    fc = ItemForecaster(serving_reads=True, prune_failed_groups=False)
    first = date.fromisoformat(cfg["serve_anchors"][0])
    voted = fc.fetch_price_history(days_back=(date.today() - first).days + 20, backfilled_only=True)
    oc = voted[["item_id", "date", "price"]].copy()
    oc["day"] = pd.to_datetime(oc["date"])
    parts = []
    for anchor in cfg["serve_anchors"]:
        a = date.fromisoformat(anchor)
        for h in cfg["horizons"]:
            r = _resolve(oc, a + timedelta(days=h), after=a)
            parts.append(r.assign(anchor=anchor, h=h))
    return pd.concat(parts, ignore_index=True)


def score_leg(out_dir: str, yardstick: str = "guarded") -> int:
    cfg = load_config()
    out = Path(out_dir)
    served = pd.concat(
        [pd.read_parquet(out / f"served_{a}.parquet") for a in ("control", "guarded")], ignore_index=True
    )
    oc = outcomes_frame(cfg, yardstick)
    paired = paired_frame(served, oc, floor=cfg["scoring"]["tiers_usd"][0])
    result = score(paired, cfg)
    result["data_commit"] = cfg["data"]["commit"]
    result["yardstick"] = yardstick
    dest = config_path().parent / result_name(yardstick)
    dest.write_text(json.dumps(result, indent=2, default=float))
    print(json.dumps(result["verdict"]), "ship=", result["ship"])
    return 0


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 2
    leg = argv[0]
    if leg == "train":
        return train(argv[1], argv[2])
    if leg == "serve":
        return serve(argv[1], argv[2], argv[3])
    if leg == "score":
        return score_leg(argv[1], argv[2] if len(argv) > 2 else "guarded")
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
