# Self-improving band loop: design

**Date:** 2027-01-01
**Status:** PROPOSED. Design only: no code, no serving change, and no read is authorized by this file.
**Scope:** the width of the served 80% range at h=3 and h=7, established items, price tiers 1-3 ($1-100).
**Not in scope:** the centre, direction, h=14, h=30, new releases, tiers 4-5, automatic merging.

## Summary

- The loop logs one challenger band per horizon every night, scores it once on 40 fresh forecast dates, and opens a
  PR with the result. A person merges or closes it.
- **The only challenger worth running is the learned width.** Tuning how the current band is rescaled is excluded: even
  with hindsight it gains 3-6%, and every rule that could actually run gained about 1.5% or less. 40 dates cannot
  reliably detect that.
- The first challenger is the h=3 learned band that is already preregistered (#206, read about 2027-01-16). **If that
  read fails, there is no eligible challenger and the loop should not be built.**
- "Learning" here is the weekly refit inside a fixed recipe. A person approves the recipe, not each refit.

## What exists today

| Piece | Today | Gap for this loop |
|---|---|---|
| `models/served_recalibration.py` | Per-(horizon, tier) factor from the last 7 resolved dates, read live every night | Adjusts the level. Cannot change the shape of the band |
| `models/candidate_predictions.py` | Logs the centre that is not served, at the same percentage width | No band challenger |
| `backtest/candidate_resolution.py` | Resolves shadows on the production outcome | Scores only `component = 'centre'` |
| `backtest/candidate_scoring.py` | Paired intervals that resample dates as if independent | Too narrow for overlapping horizons |
| `backtest/promotion.py` | Centre gate on dollar error. Refuses a wider band, and a narrower one unless coverage holds | Cannot judge a width change |
| `price-forecast.yml` | Predict nightly, retrain weekly (#217 fixes skipped weeks) | No challenger step |

## Evidence that sets the design

Exploratory, on forecast dates already seen (2026-10-01..12-03). **No date from 2026-12-04 on was scored**, because open
preregistered reads cover those dates. "Champion" is today's per-tier rule (#185) replayed over the window with only
outcomes resolved by each date. Score is the 80% interval score; below 1 beats the champion. Output and method:
`docs/research/data/2027-01-01-band-loop-power.txt`.

### Rescaling the current band: no room

| Rule | h=3 | h=7 | h=14 |
|---|---|---|---|
| 14-date fit window | 0.996 | 0.996 | 0.997 |
| 28-date fit window | 0.994 | 0.995 | 0.985 |
| Scale that minimised the score over 28 dates | 0.992 | 0.995 | 0.987 |
| Separate factors above and below, 7 dates | 0.999 | 1.037 | 1.015 |
| Separate factors above and below, 14 dates | 0.999 | 1.004 | 1.009 |
| **Hindsight best scale per date and tier (not runnable)** | 0.970 | 0.962 | 0.939 |

This agrees with the 2026-12-22 ceiling check.

### Learned width: room, if it holds up

The #206 recipe on 10-15..12-03 (50 dates, about 812 rows a date):

| | h=3 | h=7 |
|---|---|---|
| Score vs champion | 0.833 | 0.857 |
| Dates won | 50/50 | 50/50 |
| Coverage, learned vs champion | 78.3 vs 79.6% | 79.0 vs 78.9% |
| Coverage in tier 4, learned vs champion (115 rows) | 53.9 vs 99.1% | 61.7 vs 98.3% |

Expect less than this live:

- The h=3 recipe was chosen partly on these dates.
- #206 discloses that simpler variants scored only 0.92-0.95 on 12-04..12-19, after the market turned.
- The earlier frozen learned width scored 0.767 and 0.839 but was killed on coverage, and lost outright at h=14 (1.153).

Tier 4 under-covers badly, so tiers 4-5 keep the current band.

### What 40 dates can detect

Forecast dates overlap, so they are not independent: 40 dates hold about 13 separate 3-day windows or 6 separate 7-day
windows. Simulated chance that the score bars below pass (bars 1 and 6), using the measured date-to-date noise:

| True gain | 0% | 1% | 3% | 5% | 7% | 10% |
|---|---|---|---|---|---|---|
| h=3 | 0.7% | 5% | 46% | 94% | 99.9% | 100% |
| h=7 | 3.2% | 10% | 46% | 86% | 99% | 100% |

- **The loop finds gains of about 5% or more. It will miss most gains under 3%.** That is why rescaling is excluded.
- 20 dates (the centre gate's minimum) is too few: a 5% gain passes the main score bar 84% of the time at h=3 and 80%
  at h=7.
- "Interval below 1" is not enough alone. With 40 dates and no real gain it passes 11% (h=3) and 16% (h=7) of the time,
  not 5%. The fixed 3% margin is what controls false passes.
- The noise comes from 50 mostly calm dates, and the coverage bars lower the pass rates a little. Treat the table as
  optimistic.

## Challengers

One slot per horizon. Nothing enters a slot without a reviewed registry PR.

| Slot | Recipe | Enters when |
|---|---|---|
| h=3 | `learned_band` v1: the #206 features, model, weekly refit, 16-day embargo and per-tier online scale, unchanged | #206 reads PASS |
| h=7 | The same recipe with h=7 labels and a 20-day embargo | #206 reads PASS, and the registry PR is merged as its preregistration |
| h=14, h=30 | Empty | Not before a new argument: 40 dates hold about 3 and 1 separate windows |

Tiers 1-3 of established items take the learned band. All other rows, and any row the recipe cannot price, take the
champion band, so the challenger always has a complete set of rows. This is narrower than #206, which scores every row
at or above $1.

**If #206 reads FAIL or VOID, stop.** Do not refit or retune the recipe to fill the slot.

### Not allowed in a slot

| Idea | Why |
|---|---|
| New fit window, floor, clamp or per-side factor for the tier rule | Table above; band-rescale ceiling, 2026-12-22 |
| ACI, PID, WACI, per-tier ACI | Refuted or void: 09-09, 09-22, 11-09, 12-20 |
| Mondrian or volatility-decile cells, bagged `q_hat` | Closed 09-13 |
| Sigma-shaped, exceedance, anomaly or volume scales | Refuted 08-16 to 09-10; `AGENTS.md` retires the sigma family |
| Item-level or market-wide volatility widening | Refuted 12-17; the market-wide read (#188) is void |
| Chronos width | Lost to the served band 12-17; its later offline win was not on the served band |
| Release features, liquidity and book features | 12-10 and 12-22 |
| The frozen quantile-width models (LightGBM, PyTorch) | Killed at h=3 and h=7, lost at h=14 |

BC-ACI (#175), the tier-windowed rule and the new-release factor (#215) have their own open reads. The loop does not
touch them. A PASS there follows its own preregistration.

A later challenger needs all of: a new source of information or model class, a replay gain of at least 5% against the
champion on dates outside any open read, a placebo that loses, and a search of `experiment_log.csv` cited in the PR.

## Nightly shadow logging

A new step in `price-forecast.yml`, after the forecast and before the archive publish. Like the item-ratings step it has
`continue-on-error` and a 10-minute limit, so it can never block a forecast.

1. Recompute the recipe from the archive: refit at its fixed weekly cut dates, then the online scale from the trailing 28
   resolved dates. Nothing is read back from shadow rows and no model file is cached. The local replay took about 25
   seconds per horizon, including loading; CI time is not measured.
2. Write one row per item and horizon to `forecast_candidates`:

| Column | Value |
|---|---|
| `component` | `interval` (new value, no schema change) |
| `candidate_name` | `learned_band` |
| `candidate_version` | `v1.<recipe hash>.<band era>` |
| `centre_price` | The served centre |
| `predicted_price_low`, `predicted_price_high` | The challenger range, widened if needed to contain the centre |
| `artifact_version` | The refit cut date |
| `config_fingerprint` | As today; unique per night |

- **Recipe hash** covers features, parameters, cadence, embargo, scale rule and cohort. A weekly refit does not change
  it. Any edit does.
- **Band era** is a constant bumped by any PR that changes the served band, centre or price vote at that horizon. A new
  era changes the version, so rows from two different baselines cannot be pooled.
- A missed night stays missing. Backfilling would use prices revised since.
- `candidate_resolution.py` scores `interval` rows like `centre` rows, on the same frozen production outcome.

## Scoring

**Window.** The first 40 scoreable forecast dates on or after the start date in the registry PR. Each date counts once.
The start is the later of the registry merge and **2027-01-25**, after the h=3 reads that use today's band as their
baseline. That gives a first h=3 read in early March 2027 and h=7 a few days later.

**One look.** The nightly report shows only dates collected, missing batches and integrity checks. It does not show the
score until date 40 resolves. The read then runs once and is stored in `ops/band_loop/reads.parquet`; the first write
wins.

**Metric.** Interval (Winkler) score at 80% of the published dollar range against `actual_price`, divided by base price,
as a ratio of sums. 90% moving-block bootstrap over dates, 7-date blocks, 2,000 draws, fixed seed. Do not reuse
`paired_daily_interval`.

**Integrity, checked first.** Any failure gives `DATA_INTEGRITY_FAILURE`, not a verdict:

- one `candidate_version`, and one fingerprint per date;
- 40 dates within 50 forecast nights;
- at least 95% row overlap with production on every date;
- identical outcome prices in both arms.

## Promotion rule

**PASS** needs all of:

1. score vs the served band at most 0.97, with the upper bound below 1;
2. score vs the served band given the same online scale at most 0.98, upper bound below 1 (otherwise the gain is only
   recalibration);
3. score vs the served band below 1 on live-venue prices;
4. coverage no more than 1pp further from 80% than the served band's;
5. no tier 1-3 that is both under 70% and more than 3pp below the served band;
6. score below 1 in both halves of the window.

**VOID** if shuffling the challenger's ranges between items of the same date and tier does not make its score worse.
**FAIL** otherwise.

Coverage within 80% ±3pp is reported, not required. At h=7 even a perfectly calibrated band would miss it about a
quarter of the time over 40 dates. The PR must show it prominently, and a PASS must not be described as "calibrated".

One window per registered version. No extension, second look or changed bar. A FAIL or VOID retires the version and
empties the slot.

### What the loop does with the result

A new workflow, `band-loop.yml`, runs after Backtest Accuracy and opens exactly one PR per read:

| Result | PR contents |
|---|---|
| PASS | One changed entry in `BAND_CHAMPIONS`, a band-era bump, a changelog note with the full read, an `experiment_log.csv` row |
| FAIL or VOID | Changelog note and `experiment_log.csv` row only |
| Integrity failure | No PR; an issue naming the failed check |

It never merges, enables auto-merge, or edits anything else.

## Serving a promoted band

`BAND_CHAMPIONS = {3: "tier_factor", 7: "tier_factor", 14: "tier_factor", 30: "tier_factor"}` sits beside
`CENTRE_CHAMPIONS` and changes only by reviewed code. This extends backend invariant 5 to bands. Before any promotion can
merge, a separate reviewed PR must add the following, with the default output unchanged:

- **Same code for both paths.** The predict path calls the same recipe function the shadow step uses. It never reads
  `forecast_candidates`. A test pins the two outputs equal.
- **Nightly fallback.** If the recipe errors, is missing inputs, or returns a non-finite or inverted range, those rows
  serve the tier-factor band and the run logs an error. Each row records which band it was served.
- **Base band stored separately.** The tier factor is fitted on the stored served range. Once a learned band is served,
  it would be fitted on the wrong range. `item_forecasts` needs `base_band_low` and `base_band_high`, and the factor must
  read those. Without this, rollback would restore a broken band.
- **95% range on the site.** Its factor comes from the last 30 dates of served ranges. Hide it at that horizon until 30
  dates of the new band have resolved.

The displaced tier-factor band then runs in shadow on the same rows.

## Rollback rule

Checked on resolved dates after promotion, served band vs the displaced band:

| Trigger | Checked | Action |
|---|---|---|
| Score ratio at least 1.05 with the lower bound above 1 | Each separate block of 20 dates | Rollback PR |
| Coverage under 65% and at least 5pp below the displaced band | Every night, last 10 dates | Rollback PR and an issue |
| Fallback used on more than 5% of rows, two nights running | Every night | Issue |

- The score trigger fires 0.4% (h=3) or 2.8% (h=7) of the time if the two bands are equal, about 52% if the new one is
  5% worse, and 97-99% if it is 10% worse. Smaller harm will be caught late or not at all.
- The coverage trigger fired in none of the 41 ten-date windows in the replay.
- Outcomes arrive h days late, so the earliest coverage alarm is about two weeks after promotion at h=3, and two and a
  half at h=7.
- The rollback PR reverts the `BAND_CHAMPIONS` entry, bumps the band era and retires the version.
- There is no automatic rollback of a champion. The nightly fallback covers broken output. A band that is merely worse
  waits for a person.

## What a person still approves

1. Building the loop, after the #206 result.
2. Each registry PR: recipe, horizon, start date.
3. The serving-path PR, and every promotion and rollback PR.
4. Any change to a bar, the window length, the cohort or the metric. Only before a window opens.
5. **Repository access.** GitHub Actions is currently not allowed to create PRs in this repo, and PRs opened with the
   default token do not start the required `lint`, `test` and `typecheck` checks. The owner has to create a token limited
   to this repo (contents and pull requests) and store it as a secret used only by `band-loop.yml`. Without it, the loop
   opens an issue with the patch instead.

Automatic without approval: weekly refits, the online scale, nightly logging, the read, and opening PRs or issues.

## Build order

| Step | Done when | Depends on |
|---|---|---|
| 0. Wait for #206 | PASS recorded. Otherwise stop here | About 2027-01-16 |
| 1. Recipe module and shadow step | On the replay dates it reproduces the #206 instrument; rows land nightly; a forced failure leaves the forecast unchanged | 0 |
| 2. Gate and report | Tests cover a true gain, no gain, a broken placebo, mixed versions, an early look (refused) and a repeat read (refused) | 1 |
| 3. Registry PR | Recipe hash and start date merged before the first window date | 1, 2 |
| 4. `band-loop.yml` | A dry run opens a correct PR on a test branch | 2, token |
| 5. Serving path and fallback | Default output identical; shadow and served outputs pinned equal; rollback tested | Before any promotion merges |

The #206 instrument stays frozen until its read is done. Step 1 copies its logic rather than editing it.

## Risks

- **The gain may not survive.** If the live gain is 3%, the gate is close to a coin flip, and a FAIL then means "not
  shown", not "no gain".
- **Another change restarts the window.** The gap (#213) and newest-price (#214) reads could each lead to a serving
  change at h=3 or h=7. That starts a new era and a new 40 dates. Serve those first if they pass.
- **One regime.** Forty dates can sit inside one market mood. The rollback check is the protection after that.
- **False passes add up.** With both slots always full, at most about 7 reads a year each, expect roughly 0.3 false
  passes a year, nearly all at h=7.
- **The recipe learns from quotes that can freeze.** #195 protects the voted price, not the recipe's raw venue quotes.
  Step 1 must log how many venues were live each night.
