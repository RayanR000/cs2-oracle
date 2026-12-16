# Per-(horizon, tier) feedback factor is served

**Date:** 2026-12-16
**Status:** shipped on merge. Decision: the user chose to serve it now rather than wait for the preregistered forward read.
**Rule:** `docs/research/2026-12-13-tier-feedback-factor-preregistration.md` (Amendments 1 and 2), unchanged.

## What changed

`models/served_recalibration.py::served_tier_factors` computes, per horizon and price tier, the 0.80 split-conformal
quantile of the base-band score over the most recent 7 forecast dates of RESOLVED rows. Tiers 1-3 are clamped to
[0.4, 2.0], a cell under 200 rows and tiers 4-5 take the horizon's pooled recent-window factor (floor 0.5), and
sub-$1 rows keep the scalar factor. `ItemForecaster` reads it live at every predict (never baked into the
artifact: a 7-date window would be a week stale) and scales each row's signed offsets by its own tier's
factor. If the read fails or a horizon is thin, the scalar band serves, byte-identical to before.
`conformal.band_signed` now accepts per-row offsets (scalar behaviour unchanged).

## Evidence

- Tier read: h=3 G +20.4pp, h=7 G +18.7pp (changelog 2026-12-15). Exploratory walk-forward (seen data, optimistic):
  tiers 1-3 within ~1-2pp of 80% before the November shift, 74-76% overall during it; interval score within ~1% of served.
- Real partitions on 2026-12-16 give tier-ordered factors (h=3: 0.78 / 0.72 / 0.42 for tiers 1-3, against a pooled 0.58).
- `tests/test_served_tier_factor.py` pins the live estimator to the replay's `factor_map` on every window date.

## What this gives up

The preregistered forward read (h=3 ~01-06, h=7 ~01-10) compares against "the band as published". Once this serves, that
comparator is the tiered band itself, so the frozen read can no longer say whether the tier dimension helps. It is
replaced by a post-deploy check: live coverage by tier (`tier_coverage_read` on dates after deploy) should sit within
+-3pp of 80% in tiers 1-3. Expected limit: the factor learns from resolved outcomes, so a sudden level shift still
lags by about a week.

## Two follow-up checks (2026-12-16, exploratory, seen data)

- **Liquidity cells refused.** Splitting tiers 1-2 by listing count (rare / normal / popular) evened coverage in calm weeks
  (h=3 cell miss 3.5 -> 1.0pp) but not after the late-November shift, where the thinner cells were noisier. It failed all
  three pre-stated conditions (cell miss down only 0.7pp, tier miss worse, interval score worse in 2 of 5 periods). Not shipped.
- **Tier floor 0.2 -> 0.4.** In the first 3 h=7 dates after 12-06 the 0.2 floor let tier 3 fall to 45% coverage (served 72%):
  the factor was still narrowing on the calm week before the jump. No floor kept every tier above 70% there (the market
  moved for everyone), so the pre-stated rule picked none; 0.4 was chosen as the best average (mean tier miss 6.24pp vs
  6.57) with a less bad worst case (49%). Scripts: session scratchpad, not committed.
