# Centre promotion gate: two fixes

**Date:** 2026-12-09
**Files:** `backend/backtest/promotion.py`, `backend/scripts/centre_promotion_report.py`

## 1. The fingerprint check could never pass (bug)

`evaluate_centre_promotion` failed any panel with more than one `config_fingerprint`. The
fingerprint hashes each run's `feature_cutoff_at` and that night's feedback factor
(`models/candidate_predictions.py::apply_centre_policy`), so it is unique per nightly batch by
construction. On 2026-12-09 every horizon returned `DATA_INTEGRITY_FAILURE` ("80 distinct" over 80
dates at h=3), so no centre could ever be promoted.

The check now asks for one fingerprint **per forecast date** (a retry with a different config inside
one batch), plus one candidate version and one `artifact_version` across the window. The data had 83
dates, 83 fingerprints, 1 artifact and 1 candidate version per horizon.

## 2. A narrower band that covers no less is allowed (rule change, user-approved)

The pass condition required `|median width_last − median width_gbm| ≤ 0.001 pp`. That was meant to
stop a challenger winning by changing the band. But `width_pct` divides by each arm's own centre,
so the same dollar band reads differently whenever the centres differ. On the same basis, dollar
widths still differ on 13% of h=3 rows (rounding and clipping). The new rule:

- wider by more than 0.001 pp: never passes;
- narrower by more than 0.001 pp: passes only if the coverage delta's CI lower bound is ≥ 0;
- within tolerance: the existing `MAX_COVERAGE_REGRESSION` bar applies.

## Report after both fixes (partitions to 2026-12-09)

| h | verdict | dates | ΔMAE last − gbm, 90% CI | Δcoverage lower | width Δ (pp) |
|---|---|---|---|---|---|
| 3 | **PASS_FOR_MANUAL_PROMOTION** | 80 | −0.0073 [−0.0098, −0.0049] | +0.003 | −0.053 |
| 7 | REJECTED | 76 | +0.0096 [+0.0039, +0.0150] | −0.021 | −0.046 |
| 14 | REJECTED | 69 | +0.0432 [+0.0373, +0.0494] | −0.024 | −0.079 |
| 30 | UNRESOLVED | 53 | −0.0160 [−0.0329, +0.0014] | +0.004 | −0.047 |

h=3 would have failed only on the old width rule. 7 and 14 are rejected whatever the width rule says.
Under invariant 5, promotion is a separate PR.
