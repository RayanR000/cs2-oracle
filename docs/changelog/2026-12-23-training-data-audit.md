# Training-data audit: CSFloat backfill is in cents until 2025-09-08

Plan frozen before any number was computed: `docs/plans/2026-12-23-training-data-audit.md`.
Data: `docs/research/data/2026-12-23-training-data-audit.json`, from
`backend/scripts/training_data_audit.py`, on `cs2-oracle-data` origin/main `d82052f`. Ran once. One
script bug (a dtype error in the collection count) crashed the first attempt before any number
was produced.

## Preregistered read: MATERIAL

The frame is the one `train()` builds: voted prices, 1,460 days, dead-item filter, $1 median
floor, corrupt items dropped. That is 681,924 item-days on 693 items.

| flip threshold | flip days | items | target-contaminated rows h=3 / 7 / 14 / 30 | 60d lookback |
|---|---|---|---|---|
| ≥2× (primary) | 801 (0.12%) | 181 | 0.37% / 0.65% / **1.07%** / **1.81%** | 3.26% |
| ≥3× | 330 | 85 | 0.16% / 0.29% / 0.48% / 0.83% | 1.51% |
| ≥e^5 | 13 | 7 | ≤ 0.02% | 0.07% |

h=14 and h=30 clear the 1% bar, so the verdict is **material**. Flip days by year: 2022 10, 2023 117,
2024 277, 2025 333, 2026 64.

Served context (descriptive, from 12-01 on; does not decide anything): items with a training-window
flip have a higher median % error in 10 of 12 (horizon, tier) cells. Coverage is mixed: it is
higher for flip items in T1 and lower in T2-T4, where the flip-item cells hold 1 to 11 items.

## What the audit found beyond the plan (diagnosed after the read)

The surviving flips are the tail of a much larger break. **`_flag_corrupt_items` (>10 jumps >500%)
drops 750 of the 1,443 items above the $1 floor**, so the model trains on 693 items, not about
1,400. In those 750 items there are 136,914 day-to-day moves of 5× or more, a median of 176 per
item, running 2022-Q4 to 2025-Q3 and then stopping. They are ordinary liquid skins (StatTrak™
AK-47 | Blue Laminate FN, AWP | Wildfire FN, M4A4 | Buzz Kill FN). 297 of them were served in
December with no training history of their own.

**Root cause: `csmarketapi_csfloat` is quoted in cents through 2025-09-08.** Against the backfill
series (`source IS NULL`) on the same item-day:

| source | before 2025-09-09 | from 2025-09-09 |
|---|---|---|
| csmarketapi_csfloat | **91.4×** (p90 193×) | 0.97× |
| the other six csmarketapi sources | 0.78-0.95× | 0.81-1.00× |

Against the other csmarketapi sources, the daily median ratio is 95-103× through 2025-09-08 and
1.0-1.1× from 09-09. That is about 516k CSFloat rows on 930 items. About 486k of them fall inside
the current 1,460-day training window. The voted price takes the CSFloat quote on some days and
not others, which gives the ×100 flip-flop. Neither `collectors/csmarketapi_backfill.py` nor
`scripts/publish_csmarketapi_to_archive.py` handles units. The import landed 2026-09-20
(`2026-09-20-csmarketapi-backfill-and-retrain.md`), so every model since that retrain has trained
on it.

This probably explains much of the catalyst instrument's broken jumps (#202), which fall in the same
years. That is not checked: ×100 is ±4.6 in log terms, and #202 reported residuals near ±7, so
something else may be stacked on top.

## Next (the user's call)

Per the plan, material means a guard design plus a replay preregistration, like #195. The data
repo is CI-only and append-only, so the fix belongs in the read path: divide
`csmarketapi_csfloat` by 100 for `day <= 2025-09-08` (or drop those rows), then retrain with
`mode=full`. It changes the training cohort a lot, since most of the 750 items should stop
being flagged, so it gets a preregistered replay before it ships.
