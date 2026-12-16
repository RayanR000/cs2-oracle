# h=7 quantile-width read: KILL

**Date:** 2026-12-15
**Read:** `scripts/quantile_width_read.py --read --horizon 7` with the frozen clean artifacts, one run, no re-run.
**Preregistration:** `docs/research/2026-12-09-quantile-width-preregistration.md` (amendments 1-3).
**Raw output:** `docs/research/data/2026-12-15-quantile-width-h7-read.txt`.
**Status:** measured. Nothing in serving changed.

## Setup

First 20 scoreable h=7 forecast dates on or after 2026-11-19, from a fresh sparse clone of `cs2-oracle-data`
(HEAD bfaaec2). Frozen artifacts: `quantile-width-clean-2026-12-09` (LightGBM), `quantile-width-nn-clean-2026-12-09` (PyTorch).

## Result (PyTorch arm; verdict KILL, challenger verdict KILL)

| | coverage | rel. width |
|---|---|---|
| Learned width | 72.8% | 0.145 |
| Served band | 70.1% | 0.149 |
| Per-tier multiplier | 63.0% | |

- Interval score ratio vs served 0.839 [0.759, 0.921]; vs multiplier 0.867 [0.743, 1.001]. The multiplier bound reaches 1.
- Coverage 72.8% is outside 80% +-3pp, and the tier gap G = -8.5pp (tiers 1/2/3: 75.1 / 67.0 / 66.7%) is outside +-5pp.
- Placebo 1.041 (above 1, so the instrument is valid). PyTorch vs LightGBM 0.975 [0.934, 0.999].
- Same verdict as h=3: the model is narrower than served and scores better, but does not hold coverage.
  Both primary horizons are KILL. Do not re-fit on this window.
