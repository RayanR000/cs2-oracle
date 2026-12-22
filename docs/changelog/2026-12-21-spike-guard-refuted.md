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
  at $7,441-$14,883 against a $0.03-$0.41 resolution. A persistent absurd quote
  makes the trailing reference itself absurd, so nothing looks like a spike.
- **Correction (2026-12-22):** many of those absurd quotes were made by the
  stale guard's first, per-item rule, which this replay ran on. It dropped
  honest flat quotes on cheap items and left a lone outlier as the price.
  #195's feed condition removes them (cheap items pushed to >= $1: 821
  item-days -> 0). So the cause was a voting bug, not item thinness. The
  refutation stands as measured: the spike guard did not improve bands and did
  not catch persistent bad quotes.

## What follows

Re-measure the remaining absurd $100+ prices on the feed-condition vote
before building anything. A live source replacing youpin is not the obvious
next step: Skinport and CSFloat already arrive through the same csgotrader
dumps.
