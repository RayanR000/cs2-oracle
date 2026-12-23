# Catalyst calendar: tagger built, validation FAILED, not wired nightly

**Date:** 2026-12-23
**Design:** `docs/specs/2026-12-23-catalyst-calendar-design.md` · **Plan:** `docs/plans/2026-12-23-catalyst-calendar.md`
**Status:** record only. The code is on the branch `research/catalyst-calendar-code` (`86b1da3`), not in `main`; every
`backend/` path below refers to that branch. Nothing reads the tags. No serving change.

## What was built

- `backend/collectors/catalyst_calendar.py`. Name dictionary from ByMykel (collections, cases,
  capsules), BBCode-safe whole-word matching, map and generic words blocked from short forms,
  group rules with as-of selectors (Armory, current Major, drop pool), the 23:17 UTC timing
  rule, and the two frames.
- `backend/collectors/catalyst_group_rules.json` and `catalyst_selector_overrides.json`.
- `backend/scripts/ingest_catalysts.py` (backfill and nightly entry point; zero-tag exit 1) and
  `backend/scripts/catalyst_validate.py` (read-only).
- Backfill, 2026-12-23: 1,789 news items, 466 Valve posts, 267 events, 25,657 tags on 8,758
  items. The 12-16 "Armory Collections … last chance" post tags Arabesque (148 items) and Spy
  Tech (137) for the 12-16 forecast date.

## Validation (run once, bar fixed in the design)

`docs/research/data/2026-12-23-catalyst-validate.json`, 2016-01-01..2026-12-21:

| | result | bar |
|---|---|---|
| recall (collection jumps with a tag d−3..d) | **0.27%** (7 of 2,575) | ≥ 25% |
| p95 daily tagged share (days with a tag) | **32%** (median 9.9%, max 49%) | ≤ 5% |
| precision (tagged pairs followed by ≥10% within 7 days) | 17% (16 of 95) | reported |

**FAIL** on both bars. Per the design: not wired nightly, no rule tuning on this history.

## Why, diagnosed after the read (the instrument, not the tagger)

- **The jump list is mostly price-data breaks, not catalysts.** The largest "jumps" are
  residuals near ±7 in log terms (about 1,000× moves) that reverse within days, 643 of them in
  one collection (eSports II). 38% reverse by at least half within 3 days. Of the 1,594 that do
  not, 1,421 fall in 2022-2024 and in a few thin, old collections (eSports II, Weapons II,
  Bravo, Mirage, Weapons I). That matches the archive's source-composition changes in those
  years, not Valve events. No tagger fed from Valve posts could reach 25% recall on this list,
  option B (an LLM reader) included.
- **Breadth fails on Major posts, and that is real.** A Major post ("Major stickers", "Major
  Shop") legitimately touches the Major's ~1,200 sticker items, about a third of what is priced
  on those days. A widening keyed on it would act close to a market-wide scale, which
  `AGENTS.md` retires.

## Calls made during the build (ledgered)

JSON rules in `backend/collectors/` (pyyaml is not a dependency; `backend/data/*.json` is
gitignored). A Major is dated by its earliest dated capsule (ByMykel leaves most main Sticker
Capsules undated). The drop pool is cases from the last 730 days. A jump counts as caught when
≥ 50% of the collection's items are tagged. Breadth is measured over days with a tag. Generic
short forms (Revolver, Sticker, Chicken, weapon and knife names) were blocked after reading the
backfill's match counts, before the validation ran.

## Open

Any revised yardstick is a disclosed post-hoc amendment and the user's call: for example, a
hand-listed set of known catalyst events, or jumps that persist and fall outside source breaks.
The tagger stays frozen while one is chosen.

## Decision (user, 2026-12-23)

Recorded, not wired nightly. The code was first going to stay in `main`; later the same day it was moved to
`research/catalyst-calendar-code` to keep unused code out. Nothing is lost by waiting:
`ingest_catalysts.py` rebuilds both files from the full Steam news history on every run.
Revisit by re-running it and scoring a widening on the **live** forecast outcomes (clean prices,
August 2026 onward) once about 10 real catalyst events have accrued, probably mid-2027.
The 32% breadth of Major posts must be addressed before any widening could serve.
