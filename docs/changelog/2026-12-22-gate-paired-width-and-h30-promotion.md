# Centre promotion gate: the width check is paired

**Date:** 2026-12-22
**Files:** `backend/backtest/promotion.py`, `backend/tests/test_centre_promotion.py`
**Decided after seeing the result.** This is a post-hoc rule change, approved by the user on
2026-12-22 after the h=30 report below. It is disclosed here for that reason.

## What changed

`evaluate_centre_promotion` compared band width as the **difference of the two arms' median
widths**. It now uses the **median of the per-row paired differences** (last-price row minus GBM
row, in pp). The error and coverage deltas were already paired by row and date. The two
marginal medians are still reported (`median_width_last_pp`, `median_width_gbm_pp`). The
tolerance (`MAX_WIDTH_DELTA_PP = 0.001`) and the three width cases from 2026-12-09 are unchanged.

## Why

`apply_centre_policy` puts the same percentage band on whichever centre is served, so the two
arms' widths agree row by row up to cent rounding and clipping. A difference of marginal medians
still moves whenever the centres differ, because each width is a percentage of its own centre and
rounding changes which row sits at the median.

Report run on the partitions to 2026-12-21 (data commit 590a8e1), h=30, 65 shared dates, 54,136
paired rows:

| | before (marginal) | after (paired) |
|---|---|---|
| width delta (pp) | +0.0034 (fails the 0.001 tolerance) | 0.0 |
| verdict | UNRESOLVED | PASS_FOR_MANUAL_PROMOTION |

98.2% of the h=30 pairs agree within the cent-rounding bound (`1 / min(mid)` pp). The
error delta (last − gbm) is −0.025 [90% CI −0.040, −0.009] and the coverage delta is
+0.009 [+0.007, +0.012]. Neither depends on the width rule.

Other horizons keep their verdicts: h=3 INSUFFICIENT_EVIDENCE (8 shared dates since its
promotion), h=7 UNRESOLVED (paired width −0.021 pp), h=14 REJECTED (GBM significantly better).

## Not changed

No champion changes in this PR. The h=30 promotion is a separate PR (invariant 5).

## Known, not fixed here

Two runs of the same code on the same data gave slightly different CIs (h=30 error delta
lower bound −0.0401 vs −0.0398, upper −0.0089 vs −0.0100). The bootstrap seed is fixed, so
the row order feeding it probably depends on Python hash ordering. Both runs return the same
verdict at every horizon. This was already true before this change.
