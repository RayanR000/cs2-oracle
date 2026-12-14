# The frozen quantile-width MLP exports to ONNX with parity, and runs 30-350x faster than the LightGBM arm

**Date:** 2026-12-13
**Script:** `backend/scripts/nn_export_bench.py` (read-only on the artifacts), tests in `backend/tests/test_nn_export_bench.py`
**Status:** engineering benchmark, **not an experiment and not preregistered**. No window number was computed, no
frozen artifact or prereg was changed, and no serving path uses the export.

## Question

The PyTorch arm of the quantile-width read (`plans/2026-12-09-quantile-width-handoff.md`) is a small MLP. Can it be
exported to a portable format without changing its outputs, and what does inference cost against the LightGBM arm?

## Method

- Loads `quantile-width-nn-clean-2026-12-09/net.pt` through `NNArtifact` and exports the `(lo, hi)` heads to ONNX
  (opset 17, dynamic batch axis) and TorchScript. The test asserts the artifact's weights hash is unchanged.
- **Parity:** 20,000 synthetic feature rows through PyTorch, ONNX Runtime and TorchScript.
- **Benchmark:** CPU, batch sizes 1 / 32 / 1,024 / 16,384, 1 and 4 threads, p50 / p95 per call, against the frozen
  LightGBM arm (`model_band`, which includes selecting the feature columns from a DataFrame).
- Inputs are synthetic rows over plausible ranges (latency does not depend on the values). Machine: Apple M4 Air.
  Not a GPU result.

## Result

- **Parity:** max absolute difference 2.9e-6 for ONNX Runtime (tolerance 1e-5) and 0 for TorchScript.
- **One row, 1 thread, p95:** ONNX Runtime 0.007 ms, TorchScript 0.008 ms, eager PyTorch 0.014 ms, LightGBM 0.232 ms.
- **Batch 32:** ONNX Runtime 0.009 ms, eager PyTorch 0.022 ms, LightGBM 0.464 ms.
- **Batch 16,384:** eager PyTorch 0.565 ms, TorchScript 0.537 ms, ONNX Runtime 0.755 ms (1 thread), LightGBM 188.7 ms.
  ONNX Runtime is **not** faster than PyTorch at large batch; its advantage is at small batch.
- The MLP is about 30x faster than LightGBM at one row and about 350x at batch 16,384.

## Caveats

- The model is tiny (19 inputs, hidden layers 64 and 32), so these ratios say little about larger models.
- The LightGBM timing includes DataFrame column selection, which the MLP path does not pay.
- Torch and LightGBM share one process, so torch is pinned to one thread (the macOS crash in the handoff). The
  4-thread rows therefore change only the ONNX Runtime and eager timings.
- Speed is not accuracy. Whether the MLP beats LightGBM is decided only by the preregistered reads.

## Reproduce

From `backend/`, with the optional extras (`uv sync --extra torch --extra onnx`):

```
OMP_NUM_THREADS=1 venv/bin/python -m scripts.nn_export_bench \
  --artifact ../docs/research/artifacts/quantile-width-nn-clean-2026-12-09 \
  --lgb-artifact ../docs/research/artifacts/quantile-width-clean-2026-12-09 --out /tmp/nn_export_bench
```
