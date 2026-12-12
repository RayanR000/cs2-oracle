# Pre-registration: does online bias correction (BC-ACI) improve the served band?

**Date:** 2026-12-12, written and committed **before any BC-ACI number is computed** (no replay, no fit, no exploratory read).
**Status:** PROPOSED. Authorizes one frozen offline replay per horizon on a forward window and nothing else. No serving, band or model change.
**Source:** Bias-Corrected Adaptive Conformal Inference for Multi-Horizon Time Series Forecasting, arXiv 2604.13253. Plain ACI adapts only the quantile threshold; BC-ACI adds an online EWM estimate of forecast bias, corrects nonconformity scores before the quantile, re-centres the interval, and suppresses the correction inside an adaptive dead zone. The paper reports 13-17% lower Winkler score under mean and compound shift on synthetic and three real datasets, and 1.002x on stationary data. I have read the abstract only; the method details below are what the freeze commit must pin from the full text. I have not checked for official code.

## Why this might help, and why it might not (disclosure)

- **For:** the served band's centre and scale are fit on matured rows and go stale after a regime change (h=30: the factor needs ~0.80 for September forecasts and ~0.55 since October; the centre beats last price in September and loses on all 41 dates since 10-01). BC-ACI targets a persistent bias that makes plain ACI over-widen.
- **Against, stated before the read:** an online update can only use outcomes that have **resolved**. At horizon h the newest usable label is h days old. The daily-refit replay already tested this at h=30 and found no gain for exactly that reason. The expected result is therefore **NULL at h=30**, a possible gain at h=3/7, and an open question at h=14. h=30 is included as the pre-announced hard case, not as the target.
- **Existing conformal work** (ACI, PID, Mondrian, CQR, EnbPI) has been read and refuted or not promoted in `docs/experiment_log.csv`. This prereg does not reopen any of it; the comparator below is the lag-aware plain-ACI arm so that any BC-ACI gain is attributable to the bias term.
- **Not seen:** no BC-ACI statistic of any kind, on any date.

## The one question

On the first 20 scoreable forecast dates on or after the window start, does a frozen, lag-aware BC-ACI correction applied to the served band deliver coverage within bar and a lower interval score than **both** (a) the served band as published and (b) lag-aware plain ACI with the same parameters minus the bias term?

## Frozen before the read

Fixed by the freeze commit, which records a hash of the parameter file under `docs/research/artifacts/bc-aci-2026-12-12/`. Nothing below changes afterwards.

- **Lag rule (the core constraint):** at forecast date `t`, horizon `h`, the update may use only rows with `resolved_at ≤ t`. This is enforced by the instrument, with a test that fails if a row with a later `resolved_at` enters any update.
- **Parameters:** ACI step size, EWM span and dead-zone rule are taken from the paper's stated defaults, written to the parameter file before the window opens, and **not tuned on any panel**. If the paper states no default for one, it is set to a single stated value in the freeze commit, with the reason.
- **Cohort and basis:** served rows ≥ $1, `excluded_forecast_date` applied, scored in dollars against `actual_price`, per `backtest-scoring.md`. The served comparator is the published band (`predicted_price_low/high`).
- **Warm-up:** the first 30 forecast dates before the window start are used only to initialise state (EWM, ACI threshold). They are never scored.
- **Window:** the first **20 scoreable forecast dates on or after 2026-12-20** per horizon. Later dates never enter, so a re-run returns the same answer. The instrument refuses to run before 20 dates exist for that horizon; expected reads about early January (h=3, h=7), mid January (h=14) and early February (h=30).
- **Arms:** served; lag-aware ACI; lag-aware BC-ACI. Three arms, one parameter set each. No other arm on this window.

## Statistics

- **Interval score:** Winkler α=0.2 divided by base price, mean over rows.
- **Intervals:** moving-block bootstrap over forecast dates, block = 7 dates, 2,000 resamples, 90% interval. At h=14 and h=30 labels overlap heavily, so those reads have one or two effective windows and are reported as UNDERPOWERED unless every bar clears with margin.
- **Reported:** marginal coverage per arm; per-tier coverage (tiers 1-3) and G = cov(tier 3) − cov(tier 1); interval-score ratios BC-ACI/served and BC-ACI/ACI; mean relative width; mean centre shift; the number of the 20 dates on which BC-ACI beats served.
- **Placebo:** permute the bias estimate across forecast dates within horizon, 200 permutations. The permuted arm must not beat lag-aware ACI, or the run is **void**.

## Bars (per horizon)

**PASS**, all of:
1. marginal BC-ACI coverage within **±3pp** of 0.80 at h ≤ 14, **±5pp** at h=30;
2. interval-score ratio vs served ≤ 0.97 with the 90% upper bound < 1;
3. interval-score ratio vs lag-aware ACI ≤ 0.99 with the 90% upper bound < 1;
4. |G| ≤ 5pp, and no worse than the served band's |G|;
5. BC-ACI beats served on at least 14 of the 20 dates.

**KILL (either):** coverage outside bar, or the ratio vs lag-aware ACI has its 90% interval spanning 1.

Otherwise UNDERPOWERED, reported, not promoted. A failed bar does not license revising the bar, refitting, retuning or a second arm on this window. One horizon's PASS does not promote another.

## What a PASS authorizes

Only a second preregistration for serving the correction at that horizon on a fresh window. Nothing here touches serving. A KILL at h=3 and h=7 closes the BC-ACI line; do not retry with other EWM or dead-zone settings.

## Standing constraints

A range forecaster: no directional claim, no centre model. The correction re-centres the interval, not the point forecast, and the h=3 centre stays last price. `AGENTS.md` retires sigma-shaped width scales; this arm adjusts the already-served band and does not define one.

## Instrument (not yet written)

`backend/scripts/bc_aci_read.py` plus synthetic-panel tests (hidden bias shift, calibrated null, refusal before 20 dates, lag-rule violation, verdict logic), written and committed **before** the window opens, reusing the existing scoring helpers without modifying them.
