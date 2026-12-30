# GBM centre at h=14: refuted. h=3 coverage: new releases are the hole

**Date:** 2026-12-30
**Data:** `cs2-oracle-data` 906fd10, code 94489ef. Nothing in serving changed.
**Raw output:** `docs/research/data/2026-12-30-gbm-centre-h14-read.txt`,
`docs/research/data/2026-12-30-h3-coverage-recheck.txt`.

## GBM centre, h=14 (one run, spent)

Prereg: `docs/research/2026-12-09-gbm-centre-h14-preregistration.md` (#156). Window 2026-11-26..12-15, 20 dates,
15,376 rows, one model version, centre nonzero on 95.5%.

| | value | bar |
|---|---|---|
| skill vs last price | **−0.106**, 90% CI [−0.113, −0.099] | ≥ +0.005, lower bound > 0 |
| halves | −0.092 / −0.114 | both > 0 |
| placebo mean / p95 | −0.096 / −0.094 | skill above p95 |

**REFUTED.** The centre's error was 10.6% larger than last price's. Shuffling the centre between items did about as
well, so on this window it carried no item-level information.

After the read, by date: the median centre stayed between −0.9% and −2.0% while the median 14-day move went from
0% to +13%. The loss is mostly a downward call in a rising market. Twenty overlapping 14-day dates hold about two
independent windows, all in one regime, so this does not say the centre loses in every market.

`CENTRE_CHAMPIONS[14]` is still `gbm_q50`. The prereg authorizes no serving change; a switch to last price needs its
own reviewed PR, and it would move the baseline of the h=14 reads still open (#163, #175, #213, #214).

## h=3 coverage re-check, forecast dates 12-22..12-26

Rule written on 12-23 (`docs/HANDOFF_2026-12-23.md`): tier 3 under 70% means proposing a higher floor for that tier.

| tier | 1 | 2 | 3 | 4 | 5 | all |
|---|---|---|---|---|---|---|
| coverage | 68.9% | 67.7% | **61.7%** | 55.3% | 65.1% | 67.3% |
| rows | 3,150 | 1,141 | 533 | 208 | 43 | 5,075 |

By date: 57.8, 55.9, 61.7, 76.3, 83.9%. Coverage recovered as the tier factor widened.

The rule fires, but the split (post hoc) shows a floor would widen the wrong items:

| | established | new releases |
|---|---|---|
| all tiers | 71.9% (3,986 rows) | **50.2%** (1,089) |
| tier 3 | 75.2% (306) | **43.6%** (227) |

- "New releases" are the items served at h=3 only (`models/serve_universe.py`), mostly the July 2026 release. In
  tiers 1-3 their median 3-day move was 6-10%, against 3-4% for established items, on nearly the same width.
- The tier factor is fitted on established items only, so it cannot see this.
- It is new: from 11-19 to 12-14 new releases covered 73.6% and established items 72.5%.
- A tier 3 floor of 0.8 (now 0.4) would lift the tier to 76.2%, but put its established items at 93.5% with a 9% worse
  interval score.

**No floor change is recommended.** A separate factor for new releases is preregistered in
`docs/research/2026-12-30-new-release-width-preregistration.md`. The README live-site link stays hidden: no tier is
near 80%.
