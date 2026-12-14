# h=3 reads: learned width KILLED on coverage, tier gradient PASS

**Date:** 2026-12-13
**Reads:** `scripts/quantile_width_read.py --read --horizon 3` and `scripts/tier_coverage_read.py --horizon 3`, one run each, no re-run.
**Preregistrations:** `docs/research/2026-12-09-quantile-width-preregistration.md` (amendments 1-3), `docs/research/2026-11-22-tier-conditional-coverage-preregistration.md`.
**Raw output:** `docs/research/data/2026-12-13-quantile-width-h3-read.txt`, `docs/research/data/2026-12-13-tier-coverage-h3-read.txt`.
**Status:** measured. Nothing in serving changed.

## Setup

Window = the first 20 scoreable h=3 forecast dates on or after 2026-11-19, from a fresh sparse clone of
`cs2-oracle-data` (the local `price-archive/ops` stops at 11-22). Frozen artifacts:
`quantile-width-clean-2026-12-09` (LightGBM) and `quantile-width-nn-clean-2026-12-09` (PyTorch).

## Result 1: quantile-width, h=3 (KILL)

| | coverage | rel. width | interval score vs served | vs per-tier multiplier |
|---|---|---|---|---|
| PyTorch arm | 73.1% | 0.092 | 0.767 [0.725, 0.798] | 0.826 [0.786, 0.856] |
| Served band | 71.1% | 0.106 | 1.00 | |
| Per-tier multiplier | 69.7% | | | 1.00 |

- PyTorch vs LightGBM: 0.944 [0.927, 0.962]. PyTorch wins, but a challenger inherits the base verdict.
- Placebo (shuffled offsets / multiplier score) = 1.069, above 1 as required, so the instrument is valid.
- **KILL** by the prereg's own rule: coverage 73.1% is outside 80% ±3pp. The score bars (ratio vs
  served ≤ 0.95, vs multiplier ≤ 0.98, upper bounds < 1) would have passed. The model scores well
  because it is narrower, not because it is better calibrated. The KILL clause covers either primary
  horizon, so the overall verdict is KILL whatever h=7 reads.
- Tier gap inside the model band: G = -5.7pp (tiers 1/2/3 cover 75.0/70.0/69.3%), outside the |G| ≤ 5pp bar too.

## Result 2: tier-conditional coverage of the served band, h=3 (PASS)

| tier | 1 ($1-5) | 2 ($5-20) | 3 ($20-100) | 4 | 5 |
|---|---|---|---|---|---|
| coverage | 67.8% | 73.4% | 88.2% | 81.9% | 81.9% |
| rows | 12,869 | 4,217 | 1,574 | 486 | 94 |

- G = +20.4pp, 90% CI [+18.2, +23.4]; width-controlled G_w = +9.9pp [+7.5, +11.8]; placebo G mean -0.17pp [-2.0, +1.7].
- Bars (G ≥ +8, lower bound > +3, G_w ≥ +4, lower bound > 0) all pass. The gradient is not the known
  sigma tilt (G_w holds), so it is new.
- **Per-horizon PASS at h=3. The overall verdict needs h=7 (~12-15)**; one passing horizon is UNDERPOWERED
  by the prereg, not promoted.

## What this says, and one correction to what I said before the read

1. **The served band under-covers at h=3 now** (71.1% against an 80% nominal), after over-covering at
   86-92% in August. The scalar feedback factor (`served_recalibration.py`) is a level correction
   only and is lagging a level shift.
2. **It is uneven by price tier.** Cheap items (tier 1, two-thirds of rows) cover 67.8%, tier 3 covers 88.2%.
3. **A static per-tier multiplier is not the fix.** The prereg named it the serving candidate after a tier
   PASS plus a width KILL; it was fit on 11-01..11-18 and covered 69.7% in the window, worse than served.
   The drift between the fit window and the read window is the problem, so the remedy has to be
   **online** (refit on resolved served outcomes), which is the route the tier prereg authorizes.
4. The learned width remains the only arm that beat a baseline on score (23% vs served), but it does
   not hold coverage either. Do not re-fit it on this window.

## Next

- h=7 reads ~12-15 (width + tier); h=14 ~12-22 (reported only).
- A per-(horizon, tier) feedback factor replay is preregistered separately:
  `docs/research/2026-12-13-tier-feedback-factor-preregistration.md` (PROPOSED, not committed).
