# Sync tiebreaker (2026-12-22)

**Status: refuted, not shipped** (replay FAIL at h=7; see `docs/changelog/2026-12-22-sync-tiebreaker-null.md`).

## Problem

After the stale-source guard (#195), the absurd $100+ voted prices remain. Measured on
2026-10-01..12-21 with the production DuckDB vote, guard on:

- 9.4% of >=$100 item-days have ask quotes >=10x apart (45,069 rows, 1,520 items, 18.8% of
  >=$100 items); sticker slabs 748 items, souvenirs 447. The guard moved this from 9.0% to 9.4%.
- 55% of those rows are decided by exactly **two** ballots. The 2-sigma mask needs >=3 rows,
  so the median of two is their mean: Buff163 $745.33 vs csgotrader $0.62 votes $373.
  The vote sits near the max ask (median log position 0.92).
- 49% of all of them are exactly `aggregator_buff163 | aggregator_csgotrader`. `aggregator_sync`
  (Steam) was present but stood down, because csgotrader counts as the second "other" ask
  (`MIN_ASKS_TO_DROP_SYNC = 2`).
- Buff163 quotes >=10x Steam on 24% of sticker slabs (<=4% for other kinds): thin listings,
  not a mapping bug (median ratio 1.68).

## Rule

When exactly `MIN_ASKS_TO_DROP_SYNC` other ask sources vote and the max of their quotes is
more than `SYNC_TIEBREAK_RATIO` (3.0) times the min, `aggregator_sync` keeps voting. Three
ballots then get the existing median + 2-sigma mask. Every other case is unchanged.

This restores a ballot; it filters nothing. It is not the refuted spike guard (#196), which
dropped ballots against a trailing median. The stand-down's measured cost (sync's time-basis
defect, `item_parser.CONDITIONAL_STEAM_SOURCES`) is paid only on the split item-days, where the
alternative is a mean of two quotes orders of magnitude apart.

Not addressed: single-ballot item-days (8% of the >=10x rows) and splits with >=3 other asks.

## Acceptance

Replay, frozen before any run: `docs/research/artifacts/sync-tiebreaker-2026-12-22/config.json`,
on the `scripts/stale_guard_replay.py` instrument and the v3 stale-guard archive snapshot.
Ship bar: tiebreaker/control interval-score ratio <= 1.00 at both h=3 and h=7. Secondary,
reported either way: the control-yardstick read and per-tier cells. A merge needs
`price-forecast.yml mode=full` right after (VOTED_CACHE_VERSION 14).
