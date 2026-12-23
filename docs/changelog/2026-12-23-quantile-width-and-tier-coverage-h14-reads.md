# h=14 quantile-width and tier-coverage reads (reported only)

**Date:** 2026-12-23
**Reads:** `scripts/tier_coverage_read.py --horizon 14` and `scripts/quantile_width_read.py --read --horizon 14` with
the frozen clean artifacts. One scored run each.
**Preregistrations:** `docs/research/2026-11-22-tier-conditional-coverage-preregistration.md`,
`docs/research/2026-12-09-quantile-width-preregistration.md` (amendments 1-3).
**Raw output:** `docs/research/data/2026-12-23-tier-coverage-h14-read.txt`,
`docs/research/data/2026-12-23-quantile-width-h14-read.txt`.
**Status:** measured. h=14 is secondary in both designs, so neither has a verdict. Nothing in serving changed.

## Setup

Window = the first 20 scoreable h=14 forecast dates on or after 2026-11-19 (2026-11-19..2026-12-08, all fully
resolved), from `cs2-oracle-data` d82052f with `db.parquet.OPS_DIR` pointed at an extracted copy. Both artifact hashes
were checked against the prereg before scoring. Twenty overlapping 14-day dates hold about two independent windows,
so the intervals are likely too narrow.

**Aborted first attempt.** The width read first segfaulted before printing anything: PyTorch and LightGBM each load an
OpenMP runtime in one process on macOS. No number was seen. It was rerun with `OMP_NUM_THREADS=1`, which on synthetic
rows gave predictions identical to running each model in its own process.

## Tier coverage

| tier | 1 ($1-5) | 2 ($5-20) | 3 ($20-100) | 4 |
|---|---|---|---|---|
| coverage | 69.9% | 73.3% | 84.7% | 65.0% |
| rows | 11,264 | 3,238 | 1,131 | 40 |

- G = +14.8pp, 90% CI [+12.2, +23.6]; width-controlled G_w = +12.0pp [+9.7, +12.6]; placebo G mean +0.05pp [-2.4, +2.4].
- Same shape as h=3 (+20.4pp) and h=7 (+18.7pp). The window predates the per-tier factor (#185, served from 12-16), so
  this describes the old band and says nothing about whether that factor works.

## Quantile width (PyTorch arm)

| | coverage | rel. width |
|---|---|---|
| Learned width | 58.8% | 0.185 |
| Served band | 71.9% | 0.223 |
| Per-tier multiplier | 68.7% | |

- Interval score ratio vs served 1.153 [0.906, 1.260]; vs multiplier 1.182 [0.946, 1.299]. Worse on the point
  estimate, not resolved by the interval.
- Tier gap -20.3pp (tiers 1/2/3: 64.0 / 46.2 / 43.7%). PyTorch vs LightGBM 1.074 [1.038, 1.214], so the simpler arm
  was the better one here.
- Placebo 1.262 (above 1, instrument valid).
- At h=3 and h=7 the frozen model scored better than served but failed coverage. At h=14 it loses the score too.

## Next

The frozen learned width is closed at every horizon it was read at. The separate h=30 read (#162) is due about 12-31.
Do not re-fit on this window.
