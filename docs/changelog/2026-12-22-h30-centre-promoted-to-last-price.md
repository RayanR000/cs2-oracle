# h=30 centre promoted to last price

**Date:** 2026-12-22
**Change:** `CENTRE_CHAMPIONS[30]`: `gbm_q50` → `last_price` (`backend/models/candidate_predictions.py`).
**Evidence:** `scripts/centre_promotion_report.py --horizon all` with the paired width check
(`2026-12-22-gate-paired-width-and-h30-promotion.md`), partitions to 2026-12-21 (data commit
590a8e1). Full output: `docs/research/data/2026-12-22-centre-promotion-report.json`.

## Why

At h=30 the GBM centre loses to last price:

- gate, 65 shared dates, 54,136 paired rows: ΔMAE (last − gbm) −0.025 [90% CI −0.040, −0.009],
  coverage +0.9pp [+0.7, +1.2], paired width delta 0.0 pp → `PASS_FOR_MANUAL_PROMOTION`;
- served rows ≥ $1, relative error: the GBM centre is 13-16% worse than last price in every month
  from October (exploratory, 2026-12-22 accuracy-ceiling analysis);
- the 12-11 h=30 width prereg already recorded that last price beat the model on all 41 dates
  from 10-01.

On 12-09 the same gate was UNRESOLVED at h=30 (CI [−0.0329, +0.0014], 53 dates). With 12 more
dates the CI clears zero.

## What does not change

- h=7 (UNRESOLVED) and h=14 (REJECTED: the GBM is significantly better) keep the GBM centre.
- The band is untouched. `apply_centre_policy` puts the same percentage band on the last-price
  centre.
- The GBM h=30 model keeps running. Its centre is recorded every night as the shadow challenger,
  so the same gate can reverse this.

## Frozen reads this touches

- **BC-ACI (`2026-12-12-bias-corrected-aci-preregistration.md`)** scores the served band at
  h=30 on the first 20 forecast dates from 2026-12-20. From this PR's first nightly run, those
  dates are served with the new centre. The read must report the switch date, as the stale-guard
  amendment to the gap prereg does. The prereg already expects h=30 to be NULL there (lagged
  labels).
- The h=30 learned-width read (`2026-12-11-quantile-width-h30-preregistration.md`) scores
  forecast dates 11-11..11-30, which were already served, so it is unaffected.
