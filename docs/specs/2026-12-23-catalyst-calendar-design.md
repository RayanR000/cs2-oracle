# Catalyst calendar: tag the items a Valve announcement touches

> Built, validation failed, not merged: the code is on the branch `research/catalyst-calendar-code`. See `docs/changelog/2026-12-23-catalyst-calendar.md`.

**Date:** 2026-12-23
**Status:** design, awaiting approval. No serving, band or model change.

## Why

With today's data the product is close to its accuracy limit
(`docs/changelog/2026-12-22-accuracy-ceiling-and-unused-data-screen.md`). What is left is
mostly news that price history cannot see coming. 12-16 23:09 UTC, Valve's update post: "Armory
Collections have been marked as last chance in-game and will be replaced in January." The two
Armory collections released 2026-07-08 (Arabesque, Spy Tech) were flat to +6% through 12-16, then
+64% on 12-17 and 2.2× by 12-20. Their h=3 served coverage fell to 17-20%.

The goal is a per-item record of "a Valve announcement touched this item on day D", built so that
a later, preregistered test can widen the range on those items for a few days.

## Goals

1. Parse every Valve CS2 announcement (Steam news, 2012 to now) into **events**, each with the
   items it touches.
2. Backfill the whole history once, then add new posts nightly.
3. **Validate the tagger against history before anything reads it** (see Validation).
4. Produce a feature table keyed `(item_slug, day)` that a later width test can join.

## Non-goals

- **Direction.** The user chose widen-only: no classification of up vs down, no centre shift.
- No LLM and no hand-curated calendar (options B and C, below).
- No serving change. Widening the served band is a separate preregistration after this exists.
- No press or community posts: Valve announcements only (`feed_type == 1`, as today).

## Anti-goals (would make this a failure even if it runs)

- **Lookahead.** A tag must only use posts published before that night's forecast was made.
- **Market-wide flags.** If one rule tags a large share of the universe (for example "all
  stickers"), widening becomes a market-wide scale, which `AGENTS.md` retires. Report the
  tagged share per event and per day.
- **A silent dead collector.** It must return row counts so `run_task.py`'s zero-row guard sees
  it (`AGENTS.md` gotcha).

## Constraints

- Free, runs in CI with no API key, deterministic (same input, same output).
- Only CI writes the data repo (orphan commit + force-push in `aggregator-update.yml`).
- Price reads in validation go through `db/archive.py::prices_relation` with
  `archive_universe_sql_filter()` (backend invariants 1 and 2).
- Reuse `scripts/ingest_steam_news.py`'s fetch: it already pages the Steam news API back to
  2012 in about 2 s and caches the raw items. It keeps no text classification, on purpose: a
  case-*release* regex found 14 of 42 cases. This design matches **names and group phrases**,
  a different and narrower task, and is validated before use for the same reason.

## Approaches considered

- **A. Name matching plus group rules (chosen by the user).** Dictionary of collection, case,
  capsule and Major names from ByMykel. Plus a short hand-written table of group phrases Valve
  uses instead of names ("Armory Collections", "Major stickers", "drop pool"). Free,
  deterministic, backfills in one pass. Risk: new phrasing; the 12-16 post is caught only by a
  group rule.
- **B. LLM reads each post.** Handles new phrasing; about $1 to backfill, needs an API key in CI,
  output must be frozen. Fallback if A fails validation.
- **C. Hand-curated YAML calendar.** Most accurate; every new event waits on the user, and the
  history would be tagged by hand. Rejected.

## Design

### Inputs

- Steam news items (the existing fetch and cache), Valve announcements only, with `gid`,
  `published_at`, `title` and full `contents`.
- ByMykel `collections.json` and `crates.json` (the same base URL the existing script uses):
  collection and crate names, `release_date` / `first_sale_date`, crate type, and `contains`
  (the skins in each). Fetched each run; the fetch date is stored with the output.

### Dictionary

One entry per collection, case and capsule. For each name, also match the forms Valve uses:
without a leading "The" and without a trailing "Collection" / "Case" / "Capsule" (for example,
"Gallery Case", "the Gallery", "Arabesque Collection"). Whole-word, case-insensitive. Each
entry resolves to its items. Skins expand to every `item_slug` with that name: all wears, plus
StatTrak and Souvenir variants. The case or capsule item itself is included.

**Map-name collisions (my call).** Patch notes name maps in almost every post ("Cache: fixed a
pixel gap..."), and many collections are named after maps (Dust, Train 2025, Vertigo, Overpass
2024). A shortened form is used only if it is not a map name and not a common word. Otherwise
the entry matches only its full form ("Train 2025 Collection", "The Dust Collection"). The map
list comes from collection names that match CS map names. The list of common words is
hand-kept beside the group rules.

### Group rules

A hand-edited table, `backend/config/catalyst_group_rules.yaml`. Each rule is a phrase pattern
plus a selector computed **as of the post date**:

| selector | meaning |
|---|---|
| `armory_current` | the Armory collections live at that date |
| `major_current` | the sticker, autograph and patch capsules of the most recent Major, and their items |
| `active_drop_pool` | the cases in the active drop pool |

ByMykel has no Armory or drop-pool flag. Derive them:
- **Armory:** case-less weapon collections. Exclude sticker, charm, graffiti and `timed-drops`
  sets; take those sharing the latest `release_date` ≤ the post date.
- **Drop pool:** the derivation is left to the builder.

Both selectors read an override file, `backend/config/catalyst_selector_overrides.yaml`, where a
wrong derivation can be pinned by date. The first rules come from reading past posts. The table
is data, so adding a phrase is a reviewed one-line change.

### Timing rule

A post is effective for forecast date `t` if `published_at` is earlier than that night's
Aggregator start; otherwise it is effective from `t + 1`. For the backfill, use a fixed
**23:17 UTC on `t`** (the Railway dispatch time; earlier runs started near 23:00 or late, and the
fixed time is my call, not a measured start per night). Nightly, it is whatever the collector sees when
it runs inside the Aggregator. The 12-16 post (23:09) is effective for the 12-16 forecast under
this rule.

Expected consequence, stated up front: often the post and the first price jump land the same
night, so the flag will usually arrive with or after the first move. It can still catch the
continuation (12-17 to 12-20 was a further +25%) and the volatility after it. Validation
measures how often each case happens.

### Outputs (data repo, `price-archive/`)

- `catalyst-events.parquet`: one row per (post, matched target). Columns: `gid`,
  `published_at`, `effective_day`, `title`, `match_kind` (`name` | `group`), `matched_text`,
  `target_type` (collection | crate | major | armory | drop_pool), `target_id`, `n_items`,
  `bymykel_fetched_at`.
- `catalyst-tags.parquet`: one row per (item_slug, effective_day, gid). Columns: `item_slug`,
  `effective_day`, `gid`, `match_kind`, `target_id`.

Item-day features (`days_since_catalyst`, `catalysts_7d`, ...) are built by whoever reads the
tags, as the window test needs them. No window length is fixed here.

### Code

- `backend/collectors/catalyst_calendar.py`: pure functions. Parse, match, resolve to items, apply
  the timing rule, build the two frames.
- `backend/scripts/ingest_catalysts.py`: backfill and nightly entry point, reusing
  `ingest_steam_news.py`'s fetch and cache. Returns row counts.
- `backend/scripts/catalyst_validate.py`: the validation below; read-only.
- Tests: name variants, whole-word matching, each group selector on known dates (the 12-16 post
  must tag Arabesque and Spy Tech), the timing rule both sides of 23:17, and a truncation
  invariant: adding posts after day D changes no tag before D (like
  `test_event_calendar.py::test_truncating_the_future_changes_nothing`).
- **Nightly wiring is the last step, and only after validation passes:** a step in the
  `aggregator-update.yml` collection block, writing into the same orphan commit.

### Validation (before anything reads the tags)

On the price archive, 2016-01-01 to 2026-12-21. The daily price per item is the median of
`mean_price` across sources from `prices_relation` with the universe filter; before 2021 that
is the Steam series alone (my call). "Served universe" for breadth means items with a price
that day:

- **Collection jumps:** for each collection and day, the median one-day log return of its items
  minus the market's median that day. A jump is an absolute residual of at least `log(1.3)`
  across at least 3 items. The threshold is fixed here, before running.
- **Recall:** the share of jumps on a collection with a tag effective from day `d − 3` to day `d`.
- **Precision:** the share of tagged (collection, day) pairs followed within 7 days by an
  absolute residual of at least `log(1.1)`.
- **Breadth:** the tagged share of the served universe per day (median, p95, max).
- Also report every jump with no tag. That list is how new group rules get found.

**Bar, set now:** recall at least 25% and p95 tagged share at most 5% of items. Below the recall
bar, report it and propose option B. Do not tune rules on the same history until the bar is met.
The group-rule table may be filled from reading posts, never from the jump list. That list is
for the report.

## Left to the builder

- The exact name normalisation beyond the forms above.
- The `active_drop_pool` derivation.
- How Souvenir packages map to their items (ByMykel `contains` vs name).
- File layout inside the two modules.
- Output partitioning: a single file is fine at this size.

## After this

A separate preregistration: widen the served (or replayed) range on tagged item-days by a factor
fit on pre-window data. It would be scored on the 2016-2025 walk-forward archive harness (as in
the 12-10 event-width test) and on the live window. That test decides whether any of this ever
serves.
