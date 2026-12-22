# Pre-registration: is the cross-market gap gain concentrated in cheap items?

**Date:** 2026-12-12, written and committed **before the #163 window is read and before any band-level number on it is computed.**
**Status:** PROPOSED. A secondary read on the **same frozen window and frozen betas** as `2026-12-11-cross-market-gap-preregistration.md`. No refit, no serving, band or model change. It does not change the #163 bars or verdict.
**Context:** the #163 read asks whether the gap helps at all. Exploration suggests the help is not uniform, which matters for scope: a correction applied to every item may dilute or damage the part that works.

## What was seen before writing this (disclosure)

Exploratory, Buff163 `mean_price` as base, forecast dates 2026-08-01 .. 2026-12-11, forward 7-day log return, every third date, items ≥ $0.50. Gap here is the mean log price of Skinport, CSFloat, Youpin and CSMoney minus Buff163 log price, **not** the #163 feature (median ask of market_csgo, waxpeer, lis_skins) and **not** scored against the served mid.

- Per-date Spearman IC by Buff163 median-price quartile: +0.18 / +0.17 / +0.03 / +0.01 (cheapest to dearest). Pooled +0.08.
- By rarity: restricted +0.20, classified +0.18, milspec +0.17; covert +0.09, high_grade +0.05, extraordinary +0.04.
- Cutoffs at the latest day: quartiles of Buff163 price are about $3.7 / $13 / $65.
- Not run: any band-level score on the #163 window (forecast dates ≥ 2026-12-04), any score on served centres, any stale-quote filter.

**Caveats carried into the design:** one regime, ~38 sampled dates, overlapping 7-day windows; price band and rarity are correlated, so the band is the only stratifier here. **Stale-quote reversion is a live alternative explanation:** cheap items have thin, old books, and a quote that is simply out of date shows up as a gap that "predicts" the move back. The design below tests that directly.

## The one question

On the #163 window, is the shifted-vs-served error ratio better in cheap items (`base_price` < $5) than in dear items (`base_price` ≥ $25), and does the cheap-band gain survive restricting to liquid books?

## Frozen before the first read

- **Betas:** exactly those in the #163 `config.json` (SHA recorded in that freeze commit). No per-band refit.
- **Centre, feature, cohort, window:** as #163 (first 20 scoreable forecast dates on or after 2026-12-04; `base_price` ≥ $1; gap from market_csgo, waxpeer, lis_skins). Reads happen when #163 reads: h=7 about 2026-12-30, h=14 about 2027-01-06.
- **Bands (on `base_price`):** cheap < $5; mid $5-$25; dear ≥ $25. Fixed now; not tuned.
- **Liquid-book filter:** a row is liquid if every market that contributes to its gap has `listing_count` ≥ 10 on the snapshot day. Fixed now.
- **Metric:** relative absolute error `|actual − centre| / base_price`; ratio shifted / served, per band.
- **Interval:** moving-block bootstrap over forecast dates, block = 7, 2,000 resamples, 90%.
- **Placebo:** shuffle the gap across items **within band and forecast date**, 200 permutations. The shuffled ratio must be ≥ 1 in the cheap band or the read is VOID.

## Bars (per horizon, independently)

**PASS (concentrated):** all of
1. cheap-band ratio ≤ 0.97 with the 90% upper bound < 1;
2. (cheap ratio − dear ratio) < 0 with the 90% interval excluding 0;
3. liquid-only cheap-band ratio ≤ 0.985 (the gain is not a thin-book artifact);
4. cheap placebo ratio ≥ 1; at least 100 cheap-band rows per date on average.

Otherwise FAIL or VOID. A failed bar does not license new bands, a different filter or a refit on this window. If #163 itself FAILS, this read is reported but authorizes nothing.

## What a PASS authorizes

Only a second preregistration: an offline replay of the shift **scoped to cheap items** on a fresh window, then a reviewed promotion PR. If #163 PASSES and this FAILS, the shift stays all-items. Nothing here touches serving.

## Instrument

`backend/scripts/cross_market_gap_bands_read.py` (+ `tests/test_cross_market_gap_bands_read.py`): a separate read-only module that imports the frozen #163 instrument, loads its `config.json` and writes nothing. Tests: band assignment at the cutoffs, liquid filter, within-band shuffle, recovered ratio on a planted cheap-only signal, no-signal fails, every bar, refusal on a short window.


## Amendment 2026-12-21 (disclosed): voting changed mid-window

The stale-source guard (`docs/changelog/2026-12-21-stale-source-guard.md`) changes the served mid and the scored actuals from its first nightly run after merge (the switch date). The gap feature itself comes from the supply files and is unchanged. The read proceeds as frozen, but it must report the switch date and give the ratio separately for window dates resolved before and after it. A PASS that holds only on one side is INCONCLUSIVE. Chosen by the user on 2026-12-21 over holding the guard until 01-16.
