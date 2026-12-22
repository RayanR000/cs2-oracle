# Pre-registration: does widening the served band on a market-wide volatility jump fix post-shift coverage?

**Date:** 2026-12-17, drafted **before any forward-window number is computed**.
**Status:** DRAFT. Frozen when merged to `main`; edits after that are disclosed amendments. Authorizes one frozen shadow replay per horizon on a forward window and nothing else. No serving, band or model change.
**Source of the idea:** exploratory reads of 2026-12-17 (`changelog/2026-12-17-chronos-band-and-vol-band-nulls.md` and the two follow-ups below). All were exploratory and not preregistered.

## What was seen before writing this (disclosure)

On served rows (`lgbm-v3`, base price ≥ $1, 09-07 to 12-13, 600-row weekly-spaced samples), before the #185 tier factor:

- An **item-level** EWMA volatility band, and an item-level fast/slow widening of the served band, did not help (interval-score ratio 1.03-1.13, and ≤ 0.4% effect widen-only).
- A **market-wide** signal did. The signal is the cross-item median of fast/slow EWMA volatility, divided by its own trailing 60-day median. It sat at about 1.7-1.8 from **2026-11-22 to at least 12-09**. (The exploratory series used every item. The instrument reads prices through `prices_relation` with the universe filter, as the repo requires, and on that series the same dates read about 2.2-2.5. Both sit above the 1.3 threshold and the 1.6 cap, so the scale is identical; the frozen definition is the filtered one.)
- Scaling the served half-width by `clip(signal, 0.8, 1.6)` moved served coverage in the signal-high bucket (> 1.3) from 72.1% to 83.8% at h=3 and from 71.4% to 85.8% at h=7, at interval-score ratios 1.010 and 1.021. In calm buckets the **two-sided** floor narrowed the band and cost 3-5pp of coverage, so this prereg uses **widen-only**.
- Served h=7 coverage correlated negatively with the signal across 115-117 dates (Spearman -0.28 h=7, -0.38 h=3).
- The signal **did not fire** in the 2026-08-01..08-09 collapse (h=7 coverage 10-52%, signal about 0.8). That week predates the Aug-13 fixes and is treated as a pipeline failure, not a market shift. It is a known miss of this signal.
- The evidence is **one sustained regime** (11-22 to about 12-09). The cap, baseline length and clip were chosen after seeing it. Expect the real effect to be smaller than the exploratory numbers.

The dates 2026-11-22 to 2026-12-16 and every earlier date are **excluded** from the read below. No forward number has been computed.

## The one question

Does the served band, widened by a market-wide volatility signal known at the forecast date, hold coverage closer to 80% on signal-high dates, at no material interval-score cost on the other dates, than the band served today?

## Frozen before the read

- **Challenger (shadow only, never served):** for forecast date `t`, take the served band as recorded in `forecast_outcomes` (`predicted_price_low/high`, which includes the #185 tier factor). Scale its half-width around its midpoint by `s_t = clip(rel_t, 1.0, 1.6)`. Never narrower than served.
- **Signal:**
  1. Daily series per item: the median across spot sources excluding `aggregator_sync`, read through `prices_relation` with the universe filter, forward-filled at most 3 days.
  2. `v_fast` and `v_slow` = square root of the EWMA of squared daily log returns, `alpha` 0.06 and 0.015, `ignore_na`, min periods 20 and 40.
  3. `M_t` = median across items with price ≥ $1 of `v_fast / v_slow`, using data on or before `t` only.
  4. `rel_t = M_t / median(M_{t-60..t-1})`, minimum 30 prior days.
- **Signal-high date:** `rel_t > 1.3`. A date is signal-high for all horizons.
- **No parameter is tuned.** The EWMA alphas, 60-day baseline, cap 1.6, floor 1.0 and 1.3 threshold are fixed now. A failed bar does not license changing them.
- **Known design property (not a bug):** because the baseline is a trailing 60-day median, a regime that stays volatile for more than about 30 days pulls `rel_t` back toward 1 while the market is still volatile. This is accepted.

## Panel and statistics

- **Window:** the first 20 scoreable forecast dates per horizon on or after **2026-12-18**, chosen as the first date certain to carry the #185 band. #185 merged 2026-12-16 14:43 -0500, and the Price Forecast run of 2026-12-16 23:21 UTC (run 49930648939, commit `cd67852`, which contains #185) succeeded, so every forecast date from 12-18 on is produced by a build with the tier factor. The start may be moved later, never earlier.
- **Cohort:** all served rows with base price ≥ $1, `excluded_forecast_date` applied, **no sampling** (the exploratory reads sampled 600 rows per date and horizon).
- **Basis:** dollars against `actual_price`, the published band as comparator.
- **Horizons:** h=3 and h=7 primary. h=14 secondary, reported. h=30 not tested.
- **Read timing:** h=3 about 01-12 and h=7 about 01-16 (window plus resolution lag). The instrument refuses to run early.
- **Interval score:** Winkler alpha 0.2, divided by base price. Per-date means; ratio challenger / served; 90% moving-block bootstrap over forecast dates, block length = h, 2,000 resamples.
- **Minimum signal-high dates:** the read needs at least **7 signal-high dates** in the window per horizon. With fewer, the verdict is INCONCLUSIVE regardless of the numbers, and the window may be extended by up to 20 further dates, once.

## Bars

**PASS (per primary horizon), all of:**
1. on signal-high dates, challenger coverage is within 80% ±3pp, **or** at least 4pp closer to 80% than served;
2. on all dates, interval-score ratio challenger / served has a 90% upper bound ≤ 1.02 (no material cost);
3. on signal-low dates (`rel_t ≤ 1.3`), the ratio's point estimate is ≤ 1.01.

**Overall PASS** requires both primary horizons. One passing and one failing is UNDERPOWERED, not promoted.

**KILL:** at either primary horizon, signal-high coverage is not closer to 80% than served, **or** the all-date ratio's 90% lower bound is above 1.02.

## What a PASS authorizes

A PASS authorizes one further preregistered decision: whether to ship the signal as a serving layer, and how it interacts with #185. It does not ship anything.

## What a KILL or INCONCLUSIVE means

KILL: the signal is dropped; the exploratory result is recorded as in-sample. INCONCLUSIVE (too few signal-high dates): no verdict; log as `inconclusive`. A calm market gives no information about this idea.

## Instrument

To be built before the window opens: a read-only script that recomputes the signal from `prices_relation`, scores the challenger and served bands on `forecast_outcomes`, and refuses to run before the read dates. A test must fail if any price or outcome after `t` enters `rel_t`. The exploratory scripts (`backend/scripts/archive/vol_scaled_band_vs_served.py` and the inline widening reads) are not the instrument.


## Amendment 2026-12-21 (disclosed): void by design change

The stale-source guard (`docs/changelog/2026-12-21-stale-source-guard.md`) changes the voted price this read's signal and outcomes are computed from, mid-window. Its own premise is also mostly an artifact: the "market-wide volatility" rise from 11-22 coincides with `aggregator_sync` and `aggregator_csgotrader` unfreezing, and the four live venues show flat volatility across it. The user chose to ship the guard before this read (2026-12-21). **This preregistration is VOID by design change. Do not run the read.** #190 (the serving layer, flag off) should be closed or re-justified against post-guard data.
