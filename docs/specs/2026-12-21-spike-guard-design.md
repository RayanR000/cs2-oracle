# Spike guard in price voting: design (small change)

**Status: refuted, not shipped** (`docs/changelog/2026-12-21-spike-guard-refuted.md`).

2026-12-21. Approach chosen by the user (option A). Stacked on the stale-source
guard (`docs/specs/2026-12-21-stale-source-guard-design.md`).

## Why

With the stale guard on, about 0.26% of >=$1 item-days since 2026-10-01
(5,818 of 2.2M) still move more than 3x against the item's trailing 7-day
voted median and return within 1.5x of it 4-10 days later.

- 78% of these come from 1- or 2-source groups.
- They cluster on feed-hiccup dates: 11-11..13 (about 640) and 10-20..22
  (about 385).
- Each one books two fake jumps, into training labels and into scored
  outcomes. Seen on the $100+ panel:
  - A $0.41 sticker slab quoted at $7,441.60 (frozen youpin at $14,883).
  - csfloat at $8,397 against buff at $298.
  - A lone frozen csfloat quote at $102.07 pricing a $15 FAMAS from 12-12 to
    12-15. This one comes through the stale guard's all-stale fallback.

All counts were seen before this design was written (disclosed).

## Rule

For each ask ballot (item, source, date), after the source exclusion and the
stale guard:

- **Reference** = the median of every live ask ballot for that item over the
  7 calendar days before `date`, today excluded. Live means not stale, not
  excluded and not NULL-source; the NULL series has no venue redundancy and is
  exempt.
- **No reference** (fewer than 3 prior ballots): the ballot is kept. New items
  are never judged.
- **Spike**: `|ln(price / reference)| > ln(3)`.
- **Agreement**: a spike is kept when at least 2 distinct sources that day
  spike in the same direction. A real repricing, such as the 12-17 collection
  doubling, moves every venue together.
- Spikes without agreement are dropped. If that empties a group, the
  item-day has no price. The resolver already tolerates gaps (+/-3 days), and
  a missing day is better than a fabricated one.

The constants `SPIKE_RATIO = 3.0`, `SPIKE_LOOKBACK_DAYS = 7` and
`SPIKE_MIN_REF_BALLOTS = 3` are fixed now, before any replay. The env
`SPIKE_GUARD=0` disables the guard, for the control arm only.

## Where

- Same structure as the stale guard: a pandas reference in
  `models/item_parser.py` (`spike_ballot_mask`) plus SQL CTEs in
  `_multi_source_voting_sql`, held equal by parity tests.
- Readers widen their raw window by `SPIKE_LOOKBACK_DAYS` more days.
- Bump `VOTED_CACHE_VERSION`, and put the flag in the voted cache key.

## Acceptance

Same protocol and instrument as the stale-guard replay. The arms are:

- control: stale guard only.
- guarded: stale guard + spike guard.

Both arms are scored on spike-guarded outcomes. The config is frozen before
the run. The bar: interval-score ratio <= 1.00 at both h=3 and h=7. Report
T4 relative MAE and the item-days dropped.

## Non-goals

- Changing the 2-sigma mask, #194's two-source guard or the stale run length.
