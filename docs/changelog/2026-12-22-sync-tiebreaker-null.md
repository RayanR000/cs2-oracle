# Sync tiebreaker: tried, not shipped

2026-12-22. Spec: `docs/specs/2026-12-22-sync-tiebreaker-design.md`.
Replay: `docs/research/artifacts/sync-tiebreaker-2026-12-22/` (config frozen
before the run). Docs and replay record only; no voting change.

## The idea

After the stale-source guard (#195), 9.4% of >=$100 item-days still have ask
quotes 10x or more apart. 55% of those are decided by exactly two ballots, so
the vote is their mean, and 49% are exactly Buff163 vs csgotrader while
`aggregator_sync` (Steam) stands down. The tiebreaker kept Steam voting when
exactly two other asks vote and disagree by more than 3x, so the existing
median + 2-sigma mask gets three ballots.

## Result

Ship bar: tiebreaker/control interval-score ratio <= 1.00 at h=3 and h=7.

| Yardstick | h | n | Coverage control -> tiebreaker | IS ratio | 95% CI | Verdict |
|---|---|---|---|---|---|---|
| tiebreaker-voted | 3 | 12,684 | 81.0% -> 81.1% | 0.997 | 0.988-1.001 | PASS |
| tiebreaker-voted | 7 | 10,222 | 86.3% -> 86.4% | 1.00017 | 0.9997-1.0004 | FAIL |
| control-voted (secondary) | 3 | 12,684 | 81.1% -> 81.0% | 1.039 | 1.000-1.128 | FAIL |
| control-voted (secondary) | 7 | 10,222 | 86.3% -> 86.4% | 1.00017 | 0.9997-1.0004 | FAIL |

Not shipped. The arms do differ (the vote changes on 6.6% / 8.8% of served
rows at h=3 / h=7), but the effect on forecasts is about nil: the absurd-price
items are mostly outside the served cohort (T4 has 26 rows at h=7).

## What stays open

The absurd >=$100 quotes (sticker slabs, souvenirs) remain in the voted price.
They barely reach served forecasts today. If they matter later (e.g. the site
shows them), the options are dropping two-ballot split item-days from serving
(the approach of closed #194) or a venue-count floor for serving. The code
stays on the unpushed branch `fix/sync-tiebreaker`.
