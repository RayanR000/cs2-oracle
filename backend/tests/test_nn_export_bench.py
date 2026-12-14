"""The ONNX/TorchScript export of the frozen quantile-width MLP matches PyTorch. Skips without the extras."""

from pathlib import Path

import numpy as np
import pytest

torch = pytest.importorskip("torch")
pytest.importorskip("onnx")
pytest.importorskip("onnxruntime")

from scripts import nn_export_bench as nb  # noqa: E402
from scripts import quantile_width_nn as nn_arm  # noqa: E402

torch.set_num_threads(1)  # same process as LightGBM; more threads segfault on macOS

ART = Path(__file__).resolve().parents[2] / "docs/research/artifacts/quantile-width-nn-clean-2026-12-09"


def test_export_matches_pytorch(tmp_path):
    art = nn_arm.NNArtifact(ART)
    before = nn_arm.weights_hash(ART)
    onnx_path, ts_path = nb.export(art.net, art.meta["n_in"], tmp_path)
    df = nb.synthetic_frame(2000)
    X, _, _ = nn_arm.design(df, art.meta["mean"], art.meta["std"])
    res = nb.parity(art.net, onnx_path, ts_path, X)
    assert res["pass"], res
    assert nn_arm.weights_hash(ART) == before  # the frozen artifact is never written


def test_export_handles_any_batch_size(tmp_path):
    import onnxruntime as ort

    art = nn_arm.NNArtifact(ART)
    onnx_path, _ = nb.export(art.net, art.meta["n_in"], tmp_path)
    sess = ort.InferenceSession(str(onnx_path), providers=["CPUExecutionProvider"])
    for b in (1, 7, 513):
        lo, hi = sess.run(None, {"x": np.zeros((b, art.meta["n_in"]), dtype=np.float32)})
        assert lo.shape == hi.shape == (b,)
        assert (hi >= lo).all()
