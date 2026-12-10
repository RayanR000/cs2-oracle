"""PyTorch challenger arm for the quantile-width read.

Amendment 2 of `docs/research/2026-12-09-quantile-width-preregistration.md`. Same fit rows, calibration
rows, target `z` and band construction as the frozen LightGBM arm in `quantile_width_read.py`; only the
learner differs. A pinball-loss MLP predicts (q10, q90) of `z` jointly, with q90 = q10 + softplus(.) so
the pair cannot cross. The artifact exposes the same interface as `quantile_width_read.Artifact`, so
`read_horizon` scores it unchanged and a `rival=` artifact adds the challenger-vs-LightGBM ratio.

    venv/bin/python -m scripts.quantile_width_nn --freeze OUT_DIR
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from dataclasses import asdict
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent.parent))

from scripts import quantile_width_read as qw

NUMERIC = ["logb", "hw", "bm", "wedge", "t_az", "t_miss"]  # hw enters as log(hw)
HORIZON_LEVELS = (3, 7, 14)
TIER_LEVELS = (1, 2, 3, 4)  # tier 5 folds into 4
NN_SEED = 20261209
NN_PARAMS = dict(hidden=(64, 32), dropout=0.1, lr=2e-3, weight_decay=1e-4, epochs=12, batch=2048, z_clip=8.0)


def design(d: pd.DataFrame, mean: dict | None = None, std: dict | None = None):
    """Feature matrix and the standardisation it used. NaNs become 0 after scaling plus a missing flag."""
    x = d[NUMERIC].astype(float).copy()
    x["hw"] = np.log(x["hw"])
    na = x.isna().astype(float).add_suffix("_na")
    if mean is None:
        mean = {c: float(x[c].mean()) for c in NUMERIC}
        std = {c: float(x[c].std()) or 1.0 for c in NUMERIC}
    for c in NUMERIC:
        x[c] = ((x[c] - mean[c]) / std[c]).fillna(0.0)
    hh = np.stack([(d["h"].to_numpy() == h).astype(float) for h in HORIZON_LEVELS], axis=1)
    tt = np.stack([(np.minimum(d["tier"].to_numpy(), 4) == t).astype(float) for t in TIER_LEVELS], axis=1)
    return np.hstack([x.to_numpy(), na.to_numpy(), hh, tt]).astype(np.float32), mean, std


def _net(n_in: int):
    import torch.nn as nn

    h1, h2 = NN_PARAMS["hidden"]
    return nn.Sequential(
        nn.Linear(n_in, h1), nn.ReLU(), nn.Dropout(NN_PARAMS["dropout"]), nn.Linear(h1, h2), nn.ReLU(), nn.Linear(h2, 2)
    )


def _heads(out):
    import torch.nn.functional as F

    lo = out[:, 0]
    return lo, lo + F.softplus(out[:, 1])


def _pinball(pred, y, q):
    import torch

    e = y - pred
    return torch.mean(torch.maximum(q * e, (q - 1) * e))


def fit_net(X: np.ndarray, z: np.ndarray, seed: int = NN_SEED):
    import torch

    torch.manual_seed(seed)
    torch.set_num_threads(1)  # deterministic weights, so the freeze hash is reproducible
    torch.use_deterministic_algorithms(True)
    net = _net(X.shape[1])
    opt = torch.optim.AdamW(net.parameters(), NN_PARAMS["lr"], weight_decay=NN_PARAMS["weight_decay"])
    xt = torch.tensor(X)
    yt = torch.tensor(np.clip(z, -NN_PARAMS["z_clip"], NN_PARAMS["z_clip"]).astype(np.float32))
    g = torch.Generator().manual_seed(seed)
    for _ in range(NN_PARAMS["epochs"]):
        net.train()
        perm = torch.randperm(len(xt), generator=g)
        for i in range(0, len(xt), NN_PARAMS["batch"]):
            idx = perm[i : i + NN_PARAMS["batch"]]
            lo, hi = _heads(net(xt[idx]))
            loss = _pinball(lo, yt[idx], qw.QUANTILES[0]) + _pinball(hi, yt[idx], qw.QUANTILES[1])
            opt.zero_grad()
            loss.backward()
            opt.step()
    net.eval()
    return net


def _predict(net, X: np.ndarray):
    import torch

    with torch.no_grad():
        lo, hi = _heads(net(torch.tensor(X)))
    zl, zh = lo.numpy().astype(float), hi.numpy().astype(float)
    return zl, np.maximum(zh, zl + 1e-3)


def freeze_nn(df: pd.DataFrame, out_dir: Path, cfg: qw.Config = qw.DEFAULT_CONFIG) -> dict:
    """Fit once on the LightGBM arm's fit rows, calibrate on its calibration rows, write the artifact."""
    import torch

    out_dir = Path(out_dir)
    if (out_dir / "config.json").exists():
        raise FileExistsError(f"{out_dir} already holds a frozen artifact; the freeze is one-time")
    train, cal = qw.freeze_panels(df, cfg)
    X, mean, std = design(train)
    net = fit_net(X, train["z"].to_numpy())
    k = {}
    for h in qw.MODEL_HORIZONS:
        ch = cal[cal["h"] == h]
        zl, zh = _predict(net, design(ch, mean, std)[0])
        mid, half = (zl + zh) / 2, np.maximum((zh - zl) / 2, 1e-3)
        k[h] = float(np.quantile(np.abs(ch["z"].to_numpy() - mid) / half, qw.TARGET))
    mult, pooled = qw.multiplier_baseline(cal)
    out_dir.mkdir(parents=True, exist_ok=True)
    torch.save(net.state_dict(), out_dir / "net.pt")
    meta = {
        "arm": "pytorch-mlp",
        "config": {k_: str(v) for k_, v in asdict(cfg).items()},
        "numeric": NUMERIC,
        "mean": mean,
        "std": std,
        "n_in": int(X.shape[1]),
        "k": k,
        "multiplier": mult,
        "multiplier_pooled": pooled,
        "fit_rows": len(train),
        "cal_rows": len(cal),
        "nn_params": {k_: list(v) if isinstance(v, tuple) else v for k_, v in NN_PARAMS.items()},
        "seed": NN_SEED,
        "torch": torch.__version__,
    }
    (out_dir / "config.json").write_text(json.dumps(meta, indent=2, sort_keys=True))
    meta["sha256"] = nn_hash(out_dir)
    meta["weights_sha256"] = weights_hash(out_dir)
    return meta


def weights_hash(art: Path) -> str:
    """Hash of the weight values, independent of how torch serialises the file."""
    import torch

    sd = torch.load(Path(art) / "net.pt", weights_only=True)
    h = hashlib.sha256()
    for name in sorted(sd):
        h.update(name.encode())
        h.update(sd[name].numpy().tobytes())
    return h.hexdigest()


def nn_hash(art: Path) -> str:
    h = hashlib.sha256()
    for name in ("config.json", "net.pt"):
        h.update((Path(art) / name).read_bytes())
    return h.hexdigest()


class NNArtifact(qw.Artifact):
    """Frozen MLP with the LightGBM artifact's interface. Loading never refits."""

    def __init__(self, path: Path):
        import torch

        self.path = Path(path)
        self.meta = json.loads((self.path / "config.json").read_text())
        self.k = {int(h): v for h, v in self.meta["k"].items()}
        self.mult = self.meta["multiplier"]
        self.pooled = {int(h): v for h, v in self.meta["multiplier_pooled"].items()}
        self.net = _net(self.meta["n_in"])
        self.net.load_state_dict(torch.load(self.path / "net.pt", weights_only=True))
        self.net.eval()

    def model_band(self, d: pd.DataFrame, h: int):
        return _predict(self.net, design(d, self.meta["mean"], self.meta["std"])[0])


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--freeze", metavar="DIR", required=True)
    args = ap.parse_args(argv)
    from db import ops_store

    df = qw.prepare(qw.load_frame(ops_store.reader(("forecast_outcomes", "item_forecasts"))))
    meta = freeze_nn(df, Path(args.freeze))
    print(f"frozen: fit {meta['fit_rows']:,} rows, calibration {meta['cal_rows']:,} rows, k={meta['k']}")
    print(f"sha256 {meta['sha256']}\nweights_sha256 {meta['weights_sha256']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
