# Pre-registration: does a learned band-width correction beat the served band and a per-tier multiplier?

**Date:** 2026-12-09, written and committed **before the model is frozen and before any confirmatory number is computed.**
**Status:** PROPOSED. Authorizes one frozen fit and one read per primary horizon (below) and nothing else. No serving, band or model change.
**Context:** the centre has no skill against last price (`2026-08-25-gbm-retirement-decision.md`; Chronos, shrinkage, ranking refuted). The project stays an ML project by pointing ML at the part that is measurably off: interval width. Coverage rises with price tier (see `2026-11-22-tier-conditional-coverage-preregistration.md`), and overall coverage is above target at h=14 and h=30.

## What was seen before writing this (disclosure)

On 2026-12-09 I ran two exploratory replays (`scratchpad/qwidth.py`, `qwidth2.py`) on the served cohort (≥$1, `forecast_outcomes` partitions). Fit on forecast dates ≤ 2026-09-24, calibrated 09-25..10-14, validated 2026-10-15..2026-11-18. Findings:

- A LightGBM quantile model (q10, q90) on the normalised return `z = (actual/base − 1) / half-width` cut the interval score (Winkler, α=0.2, normalised by base) by 13% / 9% / 9% at h=3 / 7 / 14.
- Coverage was **~75%** against the 80% target at all three horizons. The calibration slice did not carry over: a regime shift.
- Tier gap changed from −0.146 / −0.120 / −0.103 (served) to +0.023 / −0.074 / +0.096 at h=3 / 7 / 14. h=14 got worse, not flatter.
- h=30 had no matured calibration rows and was not scored.

All of that is **exploratory and excluded from the confirmatory read.** No forecast date ≥ 2026-11-19 has been looked at with this model, and the tier-coverage read has not been run.

## Amendment, 2026-12-09, same day, before the freeze and before any confirmatory number

- **Basis.** Every band is scored in **dollars against `actual_price`**, with the served band as published (`predicted_price_low/high`, not rebased by `base_price / current_price`). The model and the multiplier are anchored on `base_price`. So the served comparator is the *published* band and its coverage is the dollar-basis figure, not the calibrated `in_interval` one (`backtest-scoring` rule). The anchor wedge is a feature (`anchor_wedge_pct`).
- **Not a new sigma denominator.** `AGENTS.md` retires sigma-shaped band-width scales. This model does not define a width: it multiplies the already-served half-width by a learned factor, with the climatology-scaled `hw` as an input. If this fails, that does not reopen the sigma family.
- **Missing features are allowed.** `band_multiplier` is null on about a third of historical rows and `anchor_wedge_pct` on about 10%; LightGBM takes NaN as-is, and nothing is imputed.
- **Instrument checked on real data, no read.** `prepare()` over the partitions yields 355,692 rows (forecast dates 2026-07-17..12-05). Window dates available today: h=3 17, h=7 13, h=14 6. No window metric was computed.

## The one question

Out of sample, does a frozen quantile-GBM width correction (centre = last price) deliver ~80% coverage at a lower interval score than **both** (a) the served band and (b) a per-tier multiplier fit on the same pre-window data?

(b) is the honest simple baseline. Without it, the model would take credit for what a one-parameter-per-tier rescale already gets.

## Frozen before the first read

All of this is fixed by the freeze commit `cbd2604`, which adds the `backend/scripts/quantile_width_read.py --freeze` output (model files + config) under `docs/research/artifacts/quantile-width-2026-12-09/` in this repo. SHA256 `154952e867f154fd0fae41148cb4566c0fa02a7803f8c6a934ef731809cdb786`; 182,327 fit rows, 24,354 calibration rows; k = 1.063 / 1.019 / 1.189 at h = 3 / 7 / 14. A trial freeze before the commit gave the identical hash, so the fit is deterministic. Nothing below changes after that commit.

- **Fit rows:** served cohort ≥$1, `excluded_forecast_date` applied, forecast dates 2026-07-17..2026-10-31, `resolved_at` ≤ 2026-11-01.
- **Calibration rows:** forecast dates 2026-11-01..2026-11-18 with `resolved_at` ≤ 2026-11-19. Per-horizon scale `k_h` = the 0.80 quantile of `|z − mid| / half` on these rows, applied to the model's [q10, q90] half-width.
- **Target:** `z = (actual/base − 1) / ((price_high − price_low)/(2·base))`. Band = `base·(1 + zlo·hw), base·(1 + zhi·hw)`, centre-free (last-price basis).
- **Features:** horizon, log base price, `price_tier`, `hw`, `band_multiplier`, `anchor_wedge_pct`, and the item's trailing 20-row mean `|z|` and miss rate, each from outcomes resolved ≥ h days earlier.
- **Model:** LightGBM quantile, α ∈ {0.10, 0.90}, 300 trees, lr 0.05, 15 leaves, `min_child_samples` 500, subsample 0.8, colsample 0.8, seed 20261209. One model pair pooled over horizons.
- **Baseline (b):** per (horizon, tier ∈ {1,2,3}) multiplier on the served half-width, fit on the same calibration rows to hit 0.80. Tiers 4–5 use their horizon's pooled multiplier.
- **Horizons:** h=3 and h=7 primary. h=14 secondary, reported. h=30 descriptive only (not scored).

## Panel and statistics

- **Window:** the **first 20 scoreable forecast dates on or after 2026-11-19**, per horizon. Later dates never enter, so a re-run returns the same answer.
- **Read timing:** one read per horizon at ≥ 20 dates (`MIN_HEADLINE_DATES`). Expected: h=3 ~12-11, h=7 ~12-15, h=14 ~12-22. The instrument refuses to run earlier. This is the same window as the tier-coverage read; that read's bars are unaffected, because the model is frozen and the reads share no fitted state.
- **Interval score:** Winkler α=0.2, divided by base price, mean over rows.
- **Intervals:** moving-block bootstrap over forecast dates, block length = h, 2,000 resamples, 90% intervals.
- **Reported:** marginal coverage; per-tier coverage (tiers 1–3); gap G = cov(tier 3) − cov(tier 1); interval-score ratios model/served and model/multiplier; mean relative width.
- **Placebo:** shuffle the model's per-row z-offsets within forecast date, 200 permutations. The shuffled band must lose to the multiplier baseline or the run is **void.**

## Bars

**PASS (per primary horizon), all of:**
1. marginal coverage within ±3pp of 0.80 (the bar is on calibration, not just score);
2. interval-score ratio vs served ≤ 0.95 with the 90% upper bound < 1;
3. interval-score ratio vs the per-tier multiplier ≤ 0.98 with the 90% upper bound < 1;
4. |G| ≤ 5pp.

**Overall PASS** requires both primary horizons to pass.

**KILL (either):** at h=3 or h=7, coverage is outside ±3pp, **or** the ratio vs the multiplier has its 90% interval spanning 1. Then the learned width has no case over a per-tier rescale, and the multiplier (if the tier read passes) is the serving candidate.

One passing and one failing is reported as UNDERPOWERED, not promoted. A failed bar does not license revising the bar, refitting, or retuning, and no second fit is run on the window.

## What a PASS authorizes

Only a second preregistration for an offline replay of the frozen model as the served width on a fresh window. Nothing here touches serving.

## Standing constraints

This is a range forecaster. The design adds no directional claim and no centre model: the centre is last price. The GBM that would serve the centre today is not changed by this.

## Instrument

`backend/scripts/quantile_width_read.py` (+ `tests/test_quantile_width_read.py`), written and tested on synthetic panels (known tilt, known null, regime shift, placebo) **before the freeze commit.** `--freeze` writes the artifact and prints its hash; `--read --horizon H` refuses to run before 20 dates in the window, loads only the frozen artifact, and writes nothing.

## Amendment 2, 2026-12-09: a PyTorch challenger arm, frozen before any confirmatory number

Added before any window row was scored by either arm. The LightGBM arm, its artifact (`cbd2604`), its bars and its verdict are unchanged; the refactor that shares the fit/calibration panels was checked by re-freezing and reproducing the same SHA256.

**What was seen first (disclosure).** On the exploratory split above (fit ≤ 09-24, calibrate 09-25..10-14, validate 10-15..11-18) an MLP trained with pinball loss gave, over three seeds, interval-score ratios vs served of 0.774-0.787 / 0.846-0.880 / 0.907-0.970 at h = 3 / 7 / 14 (LightGBM on the same split: 0.871 / 0.911 / 0.906), coverage 0.77-0.78 / 0.77-0.81 / 0.79-0.84, and h=7 tier gap −0.019..+0.026. The h=14 tier gap was +0.19..+0.31, worse than served. This is why the arm exists; none of it is confirmatory.

**Arm (fixed now).** `backend/scripts/quantile_width_nn.py`. Same fit rows, calibration rows, target `z`, band construction, per-horizon scale `k_h` and multiplier baseline as the LightGBM arm. Inputs: standardised `logb`, `log(hw)`, `band_multiplier`, `anchor_wedge_pct`, trailing `|z|` and miss rate (NaN → 0 plus a missing flag), one-hot horizon and tier (5 folded into 4). MLP 64-32, ReLU, dropout 0.1, two heads with q90 = q10 + softplus(·), pinball loss at 0.10 and 0.90, AdamW lr 2e-3, weight decay 1e-4, 12 epochs, batch 2048, `z` clipped to ±8, seed 20261209, one thread, deterministic algorithms. One fit, no refit, no seed sweep.

**Bars.** The arm is scored by the same instrument (`quantile_width_read.py --read --horizon H --artifact <lgbm> --nn-artifact <nn>`) against the same served band and multiplier, on the same window, with the same four bars. It additionally reports its interval-score ratio against the frozen LightGBM arm with the same block bootstrap.

- **Challenger PASS (per primary horizon):** the four bars above pass **and** the ratio vs LightGBM is ≤ 1.00 with its 90% upper bound < 1.
- **NO_GAIN_OVER_LGBM:** the four bars pass but the ratio vs LightGBM does not clear. The arm is recorded as not better than the simpler learner.
- Otherwise the arm takes the base verdict (KILL / UNDERPOWERED / VOID) with the same meaning.
- **Overall** as before: both primary horizons must reach challenger PASS. h=14 is reported, never promoted.

**Two arms, one window.** Both arms are read once per horizon, in the same run. Neither verdict can change the other's, and neither licenses a third arm on this window.

**Freeze.** `docs/research/artifacts/quantile-width-nn-2026-12-09/` (config + `net.pt`, 20 KB). File SHA256 `cc18422646bb9f1d0deb6b4571a397f3f09e5bd6b3575591d17c65237c251a2e`; weights SHA256 `788ca62aed161c1a259a1da0df6900c43efe27858bdafd3217bff18c3abf3ef7` (the value to check: it is independent of torch's file format). Same 182,327 fit and 24,354 calibration rows; k = 0.947 / 0.911 / 0.815 at h = 3 / 7 / 14. Two trial freezes gave identical weights.

## Amendment 3, 2026-12-09: both arms refit on the climatology-band era only, before any confirmatory number

**Why.** 28% of the fit rows (51,595 of 182,327; 19 of 74 dates) predate 2026-08-20, when the served width switched from the GBM sigma band to climatology. The target `z` divides by the served half-width, so those rows teach the model how wrong a band is that no longer exists: before 08-20 the median h=7 half-width was 0.127 at 0.74 coverage, after it 0.083 at 0.86. The per-horizon `k` corrects only the level. No window row had been scored by either arm when this was found.

**Change.** `Config.fit_start` = **2026-08-20**. Everything else (calibration rows, features, hyperparameters, seeds, bars, window, two-arm rule) is unchanged. Trailing features (`t_az`, `t_miss`) are still computed over each item's full history, so for the first ~20 rows per item after 08-20 they partly reflect the old band. That is disclosed, not fixed.

**Superseded artifacts.** `quantile-width-2026-12-09/` (`cbd2604`) and `quantile-width-nn-2026-12-09/` (`fe6f6dc`) each carry a `SUPERSEDED.md` and are never read. The bars above that name them now refer to the artifacts below.

**Frozen artifacts (the ones read).**

| Arm | Directory | SHA256 | k at h = 3 / 7 / 14 |
|---|---|---|---|
| LightGBM | `quantile-width-clean-2026-12-09/` | `e365bcd7a7c18a7e9a381292c2f00062a0149114c4a22be9eeb9b9a4fc825fd6` | 1.060 / 1.051 / 1.232 |
| PyTorch | `quantile-width-nn-clean-2026-12-09/` | weights `74abbc0145f6be50d37aadffe5ebdb1e1f997aa6ac5eac17811e7f5a08d9a10a` (file `70dc424b…a4c08d`) | 1.003 / 1.016 / 0.879 |

130,732 fit rows (forecast dates 08-20..10-31), 24,354 calibration rows. The PyTorch weights were reproduced exactly by a second freeze. **This is the last change before the read.** A further amendment after any window number is computed is not allowed.
