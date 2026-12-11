# h=30 learned width: preregistered and frozen, read ~2026-12-31

**Date:** 2026-12-11
**Prereg:** `docs/research/2026-12-11-quantile-width-h30-preregistration.md`
**Artifact:** `docs/research/artifacts/quantile-width-h30-2026-12-11/`, SHA256 `47b06b0526f9554ffea1c9f455583de75d598ef26728e18e1e1aa7a7879666e0` (33,366 fit rows 08-20..10-10, 25,342 calibration rows 10-11..11-10, k = 1.282). A second freeze reproduced the hash.

## Why

h=30 coverage is 94-97% every week against an 80% target. The served-coverage factor is fit on matured rows and lags a regime shift by ~31 days (scale needed 0.80 for September forecasts, 0.55 since October); windowing the factor does not help in a replay. A learned width is the remaining lever. The 2016-2025 walk-forward gains 31% on interval score over the per-tier multiplier at h=30; the live-era split gains single digits.

## What this changes

Nothing served. One frozen LightGBM arm, one read on the first 20 forecast dates ≥ 2026-11-11, five bars (coverage ±5pp, ratios vs served and multiplier, tier gap, date wins). `quantile_width_h30.py --read --artifact docs/research/artifacts/quantile-width-h30-2026-12-11` refuses before 20 dates exist.
