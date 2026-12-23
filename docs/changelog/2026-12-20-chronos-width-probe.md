# Zero-shot Chronos-Bolt width beats a served-style climatology band offline; not yet tested in the pipeline (2026-12-20)

Instrument: `backend/scripts/chronos_width_probe.py` (read-only, offline). Not preregistered: an exploratory probe, so nothing here is promoted.

## Result

At h=7 and h=14 on 2025 weekly origins (1,826 Steam items with history since 2021), a band whose width comes from `amazon/chronos-bolt-small` (zero-shot, 120-day context, p10/p90) scores better on the 80% interval score than a replica of the served climatology scale (per-item h-day return std, shrunk to its price-tier pool, K=320, 1,460-day window).

| h | level-matched to 80% on eval | calibrated on first half, scored on second | origins won |
|---|---|---|---|
| 7d | -10.0% (width 0.104 vs 0.159) | -16.7% | 18 of 20 |
| 14d | -6.9% (width 0.142 vs 0.222) | -14.6% | 16 of 19 |

Realised coverage on the second half: Chronos 74% vs climatology 67% at h=7 (both under 80%: the second half was more volatile than the calibration half). By forward-volatility tercile at h=7, Chronos covers 70% / 53% on normal / spike dates against 56% / 45%.

The gain is entirely the width. Chronos's centre adds nothing: putting it on the climatology width moves the score -0.3% / +0.7%, and its rank IC (0.161 / 0.135) is close to plain reversal (0.129 / 0.170).

## What this does not show

- **It is not the served band.** Bands here are symmetric around zero, calibrated by one scalar. No signed conformal, no `q_hat` fold structure, no served-outcome feedback factors, no exceedance head.
- **2025 only, Steam series only, survivors only.** The panel keeps items present since 2021. The 2026 serving regime (source composition, frozen quotes, three band-geometry eras) is untested.
- **Probably the recent-volatility effect**, the family of the shelved `CLIMATOLOGY_REACTIVE` arm. Unlike that arm it does not show a calm-date penalty here, but the "calming" tercile is contaminated by frozen quotes (forward move exactly zero, covered trivially) and says nothing.
- **Coverage is not solved.** Both bands undercover out of sample; Chronos is closer, not at nominal.
- An earlier version of this probe mixed archive sources and was invalid: in 2025, `csmarketapi_steam` carries volume only (`mean_price` is NULL) and `csmarketapi_csfloat` quotes in a different unit (mean ~14,848 vs ~92 for other sources). Neither enters the voted price via this probe; the Kalman label-denoise probe run earlier the same day silently omitted Steam and is weaker evidence than it looked.

## Next step, if pursued

A shadow arm under invariant 5: pass the Chronos half-width to conformal as a `learned_scale` array behind a default-off flag (mutually exclusive with the other scales), and score it on 2026 served-regime anchors against the live climatology band through a model-diagnostics dispatch, reading coverage and WIDTH, never `q_hat`. Costs one CI dependency (torch + chronos on the ARM runner); the forecast pass took about 40 s for 3,400 items locally, unmeasured in CI.
