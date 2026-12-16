# h=7 tier-conditional coverage read: PASS

**Date:** 2026-12-15
**Read:** `scripts/tier_coverage_read.py --horizon 7`, one run, no re-run.
**Preregistration:** `docs/research/2026-11-22-tier-conditional-coverage-preregistration.md`.
**Raw output:** `docs/research/data/2026-12-15-tier-coverage-h7-read.txt`.
**Status:** measured. Nothing in serving changed.

## Setup

Window = the first 20 scoreable h=7 forecast dates on or after 2026-11-19, from a fresh sparse clone of
`cs2-oracle-data` (HEAD bfaaec2, 2026-12-15 23:36 UTC). The local `price-archive/ops` is stale, so the read
patched `db.parquet.OPS_DIR` to the clone.

## Result

| tier | 1 ($1-5) | 2 ($5-20) | 3 ($20-100) | 4 |
|---|---|---|---|---|
| coverage | 67.6% | 73.1% | 86.3% | 82.5% |
| rows | 11,264 | 3,238 | 1,131 | 40 |

- G = +18.7pp, 90% CI [+12.9, +26.0]; width-controlled G_w = +14.0pp [+8.7, +16.0]; placebo G mean +0.08pp [-1.9, +2.3].
- Bars (G >= +8, lower bound > +3, G_w >= +4, lower bound > 0) all pass. The placebo reads null, so the instrument is valid.
- Same shape as h=3 (G +20.4pp, G_w +9.9pp). Both primary horizons now pass.

## Next

- Per-(horizon, tier) feedback-factor replay:
  `docs/research/2026-12-13-tier-feedback-factor-preregistration.md` (PROPOSED, not committed).
- h=14 tier read (reported only) ~12-22.
