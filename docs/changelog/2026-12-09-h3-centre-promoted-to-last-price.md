# h=3 centre promoted to last price

**Date:** 2026-12-09
**Change:** `CENTRE_CHAMPIONS[3]`: `gbm_q50` → `last_price` (`backend/models/candidate_predictions.py`).
**Evidence:** `scripts/centre_promotion_report.py --horizon all` after the gate fixes
(`2026-12-09-centre-promotion-gate-fixes.md`). Full output:
`docs/research/data/2026-12-09-centre-promotion-report.json`.

## Why

At h=3 the GBM centre loses to last price, and this is now quotable:

- gate, 80 shared dates: ΔMAE (last − gbm) −0.0073 [−0.0098, −0.0049], coverage no worse
  (Δ lower bound +0.003), band 0.053 pp narrower → `PASS_FOR_MANUAL_PROMOTION`;
- `centre_vs_lastprice.py`, 107 dates: GBM skill −0.066 [−0.073, −0.058]. Average relative miss
  is 3.88% with the GBM centre and 3.64% with last price.

## What does not change

- h=7 and h=14 keep the GBM centre. The gate REJECTS last price at both: the model is
  significantly better there.
- h=30 keeps the GBM centre. The gate is UNRESOLVED (CI [−0.0329, +0.0014]).
- The band (climatology scale + signed conformal) is untouched. `apply_centre_policy` moves the
  same percentage geometry onto the last-price centre.
- The GBM h=3 model keeps running. Its centre is recorded as the shadow challenger every night, so
  the swap can be reversed by the same gate.

## Merge timing

The tier-coverage and quantile-width h=3 reads score the **served** band on the first 20
forecast dates ≥ 2026-11-19. Merge only after both h=3 reads have run (~12-11/12), so no window
date is served by the new centre.
