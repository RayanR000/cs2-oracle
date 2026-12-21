# Served coverage honesty — design (DRAFT, awaiting approval)

Date: 2026-12-20. Status: draft; nothing built. Spec only; no model, band, or forecast-chain change.

## Why
The product promises an 80% range. Measured h=3 coverage (cohort >= $1, `forecast_outcomes`, origin/main 17a406d):
Dec by tier T1 72.8 / T2 74.5 / T3 83.2 / T4 69.8; first two post-#185 dates T3 60.7, T4 44.0 (n=178, 91; two dates, not a verdict).
Realised median |move| rose 1.4-4.5x Sep->Dec (T4 0.6% -> 2.7%) while band half-widths stayed flat (~10% for T4).
The miss is item-level dispersion, not a market-wide shift (date-level median signed error SD ~0.9% at h=3, persistence ~0.2).
Replays (ACI per tier; regime-scaled) did not pass their preregistered bars. Accuracy is not being claimed here; the aim is that
the stated 80% is not misleading.

## Goals
1. Each served forecast row carries a measured-coverage context: the trailing realised coverage for its (horizon, tier), and its n.
2. A volatility flag per (horizon, tier, date): realised median |move| over the trailing 14 resolved dates vs the same statistic
   over the window the band was calibrated on; flag when the ratio exceeds a fixed threshold.
3. A one-line honest label in the forecast record / any future surface: "80% target; measured X% over last N dates (tier T)".

## Non-goals / anti-goals
- No change to band width, centre, conformal factors, or training. No new scale (AGENTS.md: no more sigma-shaped scales).
- Never imply the flag improves accuracy. Never quote directional accuracy.
- Do not hide a low number: if measured coverage < 70%, the label says so.

## Design (proposed, my calls marked)
- New read-only module `backend/forecast_context.py`: computes per (horizon, tier) trailing coverage and the volatility ratio from
  resolved `forecast_outcomes` via `db/ops_store.py` (universe filter on, price floor $1). Pure function; no writes to training state.
- Tiers: T1 [1,5) T2 [5,20) T3 [20,100) T4 [100,inf) by `current_price` (matches existing reads).
- Trailing coverage: pooled over the last 14 RESOLVED forecast dates; refuse to report (null) if < 7 dates or < 200 rows. [my call]
- Volatility ratio: median |ln(actual/current)| last 14 resolved dates / median over the 56 resolved dates before them. Flag if >= 1.5. [my call; threshold fixed here, not tuned]
- Output: new nullable columns on the daily forecast record: `tier`, `measured_coverage_14d`, `coverage_n`, `vol_ratio`, `vol_flag`.
  Additive only; the predict path must not read them (so no feature-flag/retrain coupling).
- Tests: targeted pytest for the pure function (known coverage, refusal thresholds, tier edges, no lookahead: only outcomes with
  target_date < forecast_date).

## Approaches considered
A. Columns on the forecast record (recommended): cheapest, additive, auditable, survives the frontend rebuild.
B. Separate daily `coverage_context` partition: cleaner schema, but a new ops table and writer for little gain.
C. Docs-only report: no product effect; does not meet the goal.

## Open for you
- Threshold 1.5 and 14/56-day windows are my defaults; say if you want different ones (fixed before any scoring).
- Whether the label should also appear in `docs/` exports, or only in the forecast record.
