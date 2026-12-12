# Zero-shot Chronos-Bolt does not beat last price

**Date:** 2026-12-07
**Script:** `backend/scripts/archive/chronos_zeroshot.py` (read-only, no training, 15 s on an M4)
**Status:** exploratory and **not preregistered**; capped at 30 min wall clock. No fine-tune follows.

## Question

The GBM centre lost to a random walk (`research/2026-08-25-gbm-retirement-decision.md`). Does a
pretrained time-series foundation model, used zero-shot, do better?

## Method

`amazon/chronos-bolt-small`, context = last 256 days of `aggregator_sync` daily price up to the
forecast date, centre `r_chr = median_forecast[h-1] / last_context - 1`. Scored on the served
rows' own `r_actual` (same panel as `centre_vs_lastprice.py`, ≥$1, documented date exclusions).
316 items stratified by price tier, last 25 scoreable forecast dates per horizon, 12,510
contexts. Skill = 1 − MAE_model / MAE_lastprice, 90% date-bootstrap CI.

## Result

| h | rows | Chronos skill | served GBM skill (same rows) |
|---|---|---|---|
| 3 | 6,584 | −0.516 [−0.782, −0.261] | −0.065 [−0.080, −0.050] |
| 7 | 5,432 | −0.789 [−1.252, −0.381] | +0.039 [+0.021, +0.055] |
| 14 | 5,473 | −0.275 [−0.598, −0.004] | +0.083 [+0.071, +0.092] |
| 30 | 5,490 | +0.002 [+0.001, +0.002] | −0.125 [−0.131, −0.120] |

The Chronos centre is near zero at the median (0.3% at h=3/7), so it mostly quotes last price,
but its tail calls (p90 8–16% at h=3/7) are wrong and expensive. At h=14/30 it is a random walk.

## Caveats

- Many `aggregator_sync` series looked flat or forward-filled (last value vs 7-day median
  deviated by exactly 0 on every context checked), so the model may have seen thin data. Not
  investigated; a different source or a gap-aware context could change the h=3/7 tails.
- The GBM is mixed on this sample (positive at h=7/14, negative at h=3/30), unlike the "worse
  everywhere" reading of the August memo; the sample is a tier-stratified subset.

## Action

Verdict `refuted` for zero-shot Chronos at h=3/7/14. Fine-tuning was not run: with a zero-shot
centre that is a random walk plus noise, there is no signal to amplify.

## Update 2026-12-11

The caveat above held: `aggregator_sync` is exactly flat on 87% of consecutive days. A rerun on the median
across the seven spot sources, plus a fine-tune, is in `2026-12-11-chronos-finetune-drift-not-skill.md`.
Zero-shot stays negative (skill -1.42 / -0.06 / -0.04 / -0.06 at h=3/7/14/30 on the 25-date test panel).
