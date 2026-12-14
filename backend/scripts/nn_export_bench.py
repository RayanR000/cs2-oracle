"""Export the frozen PyTorch quantile-width MLP to ONNX and TorchScript, check parity, benchmark inference.

Read-only with respect to the frozen artifacts: it loads `net.pt` and never writes into the artifact directory.
It changes no serving path and computes no preregistered window number. Inputs are synthetic feature rows (latency
does not depend on the values, and parity is checked over a wide range of them), so no price archive is needed.

    venv/bin/python -m scripts.nn_export_bench \
        --artifact ../docs/research/artifacts/quantile-width-nn-clean-2026-12-09 \
        --lgb-artifact ../docs/research/artifacts/quantile-width-clean-2026-12-09 \
        --out /tmp/nn_export_bench

Needs the optional extras: `torch`, `onnx`, `onnxruntime`.
"""

from __future__ import annotations

import argparse
import json
import platform
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent.parent))

from scripts import quantile_width_nn as nn_arm
from scripts import quantile_width_read as qw

BATCHES = (1, 32, 1024, 16384)
PARITY_ROWS = 20000
PARITY_TOL = 1e-5
SEED = 20261213


def synthetic_frame(n: int, seed: int = SEED) -> pd.DataFrame:
    """Feature rows with the columns both arms read, spread over plausible ranges, with some NaNs."""
    rng = np.random.default_rng(seed)
    d = pd.DataFrame(
        {
            "h": rng.choice([3, 7, 14], n),
            "tier": rng.integers(1, 6, n),
            "logb": rng.normal(1.0, 1.3, n),
            "hw": rng.uniform(0.03, 0.6, n),
            "bm": rng.normal(0.0, 0.5, n),
            "wedge": rng.normal(0.0, 0.3, n),
            "t_az": rng.normal(0.0, 1.0, n),
            "t_miss": rng.normal(0.0, 1.0, n),
        }
    )
    for c in ("bm", "wedge", "t_az", "t_miss"):
        d.loc[rng.random(n) < 0.05, c] = np.nan
    return d


class Heads:
    """Wraps the frozen net so the exported graph returns (lo, hi) like `_predict` does before its floor."""

    @staticmethod
    def module(net):
        import torch

        class M(torch.nn.Module):
            def __init__(self, inner):
                super().__init__()
                self.inner = inner

            def forward(self, x):
                lo, hi = nn_arm._heads(self.inner(x))
                return lo, hi

        m = M(net)
        m.eval()
        return m


def export(net, n_in: int, out_dir: Path) -> tuple[Path, Path]:
    import torch

    out_dir.mkdir(parents=True, exist_ok=True)
    m = Heads.module(net)
    example = torch.zeros(4, n_in)
    onnx_path = out_dir / "quantile_width_mlp.onnx"
    torch.onnx.export(
        m,
        (example,),
        str(onnx_path),
        input_names=["x"],
        output_names=["lo", "hi"],
        dynamic_axes={"x": {0: "batch"}, "lo": {0: "batch"}, "hi": {0: "batch"}},
        opset_version=17,
        dynamo=False,
    )
    ts_path = out_dir / "quantile_width_mlp.pt"
    torch.jit.trace(m, example).save(str(ts_path))
    return onnx_path, ts_path


def parity(net, onnx_path: Path, ts_path: Path, X: np.ndarray) -> dict:
    import onnxruntime as ort
    import torch

    torch.set_num_threads(1)  # torch and LightGBM share one process; more threads deadlock or segfault on macOS
    m = Heads.module(net)
    with torch.no_grad():
        ref_lo, ref_hi = (t.numpy() for t in m(torch.tensor(X)))
    sess = ort.InferenceSession(str(onnx_path), providers=["CPUExecutionProvider"])
    o_lo, o_hi = sess.run(None, {"x": X})
    ts = torch.jit.load(str(ts_path))
    with torch.no_grad():
        t_lo, t_hi = (t.numpy() for t in ts(torch.tensor(X)))
    out = {
        "rows": len(X),
        "onnx_max_abs_diff": float(max(np.abs(o_lo - ref_lo).max(), np.abs(o_hi - ref_hi).max())),
        "torchscript_max_abs_diff": float(max(np.abs(t_lo - ref_lo).max(), np.abs(t_hi - ref_hi).max())),
        "tolerance": PARITY_TOL,
    }
    out["pass"] = bool(out["onnx_max_abs_diff"] <= PARITY_TOL and out["torchscript_max_abs_diff"] <= PARITY_TOL)
    return out


def _time(fn, repeats: int, warmup: int = 20) -> dict:
    for _ in range(warmup):
        fn()
    t = np.empty(repeats)
    for i in range(repeats):
        s = time.perf_counter()
        fn()
        t[i] = time.perf_counter() - s
    return {
        "p50_ms": float(np.percentile(t, 50) * 1e3),
        "p95_ms": float(np.percentile(t, 95) * 1e3),
        "p99_ms": float(np.percentile(t, 99) * 1e3),
        "mean_ms": float(t.mean() * 1e3),
    }


def bench(
    net, onnx_path: Path, ts_path: Path, X_all: np.ndarray, df: pd.DataFrame, lgb_art, threads: int
) -> list[dict]:
    import onnxruntime as ort
    import torch

    torch.set_num_threads(threads)
    so = ort.SessionOptions()
    so.intra_op_num_threads = threads
    so.inter_op_num_threads = 1
    sess = ort.InferenceSession(str(onnx_path), sess_options=so, providers=["CPUExecutionProvider"])
    m = Heads.module(net)
    ts = torch.jit.load(str(ts_path))
    rows = []
    for b in BATCHES:
        X = np.ascontiguousarray(X_all[:b])
        Xt = torch.tensor(X)
        d = df.iloc[:b]
        repeats = 400 if b <= 1024 else 80
        runners = {
            "pytorch_eager": lambda Xt=Xt: _no_grad(m, Xt),
            "torchscript": lambda Xt=Xt: _no_grad(ts, Xt),
            "onnxruntime": lambda X=X: sess.run(None, {"x": X}),
        }
        if lgb_art is not None:
            runners["lightgbm"] = lambda d=d: lgb_art.model_band(d, 3)
        for name, fn in runners.items():
            r = _time(fn, repeats)
            r.update(
                backend=name,
                batch=b,
                threads=threads,
                rows_per_sec=float(b / (r["mean_ms"] / 1e3)),
            )
            rows.append(r)
    return rows


def _no_grad(m, x):
    import torch

    with torch.no_grad():
        return m(x)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--artifact", required=True, help="frozen PyTorch artifact directory (read only)")
    ap.add_argument("--lgb-artifact", help="frozen LightGBM artifact directory, for the comparison rows")
    ap.add_argument("--out", required=True, help="directory for the .onnx, .pt and results.json")
    ap.add_argument("--threads", type=int, nargs="+", default=[1, 4])
    args = ap.parse_args(argv)

    import torch

    art = nn_arm.NNArtifact(Path(args.artifact))
    meta = art.meta
    out_dir = Path(args.out)
    onnx_path, ts_path = export(art.net, meta["n_in"], out_dir)

    df = synthetic_frame(max(PARITY_ROWS, max(BATCHES)))
    X, _, _ = nn_arm.design(df, meta["mean"], meta["std"])
    par = parity(art.net, onnx_path, ts_path, X[:PARITY_ROWS])
    lgb_art = qw.Artifact(Path(args.lgb_artifact)) if args.lgb_artifact else None

    results = []
    for th in args.threads:
        results += bench(art.net, onnx_path, ts_path, X, df, lgb_art, th)

    report = {
        "machine": {
            "platform": platform.platform(),
            "processor": platform.processor(),
            "python": platform.python_version(),
        },
        "versions": {"torch": torch.__version__},
        "artifact_weights_sha256": nn_arm.weights_hash(Path(args.artifact)),
        "model": {"n_in": meta["n_in"], "hidden": list(nn_arm.NN_PARAMS["hidden"])},
        "onnx_bytes": onnx_path.stat().st_size,
        "parity": par,
        "bench": results,
        "inputs": f"synthetic feature rows (values do not affect latency); parity checked on {PARITY_ROWS} rows",
    }
    try:
        import onnx
        import onnxruntime

        report["versions"].update(onnx=onnx.__version__, onnxruntime=onnxruntime.__version__)
    except ImportError:
        pass
    (out_dir / "results.json").write_text(json.dumps(report, indent=2))

    print(
        f"parity: onnx {par['onnx_max_abs_diff']:.2e}, torchscript {par['torchscript_max_abs_diff']:.2e}, pass={par['pass']}"
    )
    print(f"{'backend':<14}{'threads':>8}{'batch':>8}{'p50 ms':>10}{'p95 ms':>10}{'rows/s':>14}")
    for r in results:
        print(
            f"{r['backend']:<14}{r['threads']:>8}{r['batch']:>8}{r['p50_ms']:>10.3f}{r['p95_ms']:>10.3f}{r['rows_per_sec']:>14,.0f}"
        )
    return 0 if par["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
