# Spike guard in price voting: refuted (not shipped)

2026-12-21. Spec: `docs/specs/2026-12-21-spike-guard-design.md`. Replay:
`docs/research/artifacts/spike-guard-2026-12-21/` (config frozen before the run
in its own commit; instrument `scripts/stale_guard_replay.py` with
`REPLAY_CONFIG`). The code stays on the unmerged branch `fix/spike-guard`.

## What was tried

Drop an ask ballot more than 3x from the median of the item's live ballots over
the previous 7 days (at least 3 ballots), unless 2 or more live sources spike
the same way that day. Stacked on the stale-source guard (#195).

## Result (run once, 13 anchors 11-02..12-08, items >= $1 served by both arms)

Interval-score ratio guarded/control; the bar was <= 1.00 at both h=3 and h=7.

| h | spike-guarded yardstick (the bar) | stale-only yardstick (declared secondary) |
|---|---|---|
| 3 | 1.009 [0.921, 1.095], coverage 80.2% -> 81.5% | 1.119 [1.048, 1.210] |
| 7 | 1.081 [1.064, 1.110], coverage 86.3% -> 87.2% | 1.083 [1.068, 1.108] |

**Verdict: FAIL at both horizons on both yardsticks.**

- Bands widen without buying coverage. At h=7 the ratio is 1.17 in T2 and 1.47
  in T3, where coverage was already 88-94%.
- Relative MAE rises in T1/T2 (h=3 T1 0.135 -> 0.182).
- **It misses the target case.** T4 relative MAE is about 1,069 in both arms.
  The worst rows are unchanged, e.g. `Sticker Slab | Sand Dune Baja Tour` quoted
  at $7,441-$14,883 against a $0.03-$0.41 resolution. The absurd quote is
  persistent in a 1-2 source item, so the trailing reference is itself absurd
  and nothing looks like a spike. A filter cannot fix a single wrong source.

## What follows

The bad $100+ prices are a source-depth problem: thin items with one or two
ask sources. The next step is a live source to replace the frozen youpin feed,
so thin items gain a real ballot, not another filter on the ballots they have.
