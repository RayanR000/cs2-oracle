# Cross-market gap h=7: fails by 0.001. Learned width h=30: killed. Two reads void

**Date:** 2027-01-01
**Data:** `cs2-oracle-data` ac8ab4b, code a9d899c. Both frozen artifact hashes were checked first. Nothing in serving changed.
**Raw output:** `docs/research/data/2027-01-01-cross-market-gap-h7-read.txt`,
`docs/research/data/2027-01-01-quantile-width-h30-read.txt`.

## Cross-market gap, h=7 (one run, spent)

Prereg: `docs/research/2026-12-11-cross-market-gap-preregistration.md` (#163). Window 2026-12-04..12-23, 20 dates, 15,486 rows.

| | value | bar |
|---|---|---|
| relative error, shifted / served | **0.9860**, 90% CI [0.9761, 0.9895] | ≤ 0.985, upper bound < 1 |
| dollar error | 0.9903 | < 1 |
| dates won | 19 of 20 | ≥ 13 |
| placebo | 1.0117 | ≥ 1 |

**FAIL**, on the first bar only, by 0.001. The bar is not revised.

The 12-21 amendment asks for the ratio either side of the stale-source guard (#195, first nightly run 2026-12-23 03:32 UTC):

| resolved | dates | relative | dollar |
|---|---|---|---|
| before | 12-04..12-14 (11) | 0.979 | 0.981 |
| after | 12-15..12-23 (9) | 0.992 | 0.997 |

The gain was smaller after the guard. That fits the earlier finding that the gap mostly predicts the voted price catching
up with other venues, but the two sides are also different weeks, so the split does not prove it.

**Consequence:** the h=7 half of the gap serving read (#213) is conditional on a PASS here, so it is void and never run.
h=14 is separate and still due about 01-06.

## Gap by price band, h=7 (one run, spent)

Prereg: `docs/research/2026-12-12-gap-by-price-band-preregistration.md` (#165), same window.

| band | cheap < $5 | mid | dear ≥ $25 | cheap, liquid |
|---|---|---|---|---|
| ratio | 0.9838 | 0.9923 | 0.9833 | 0.9858 |

**FAIL.** Cheap minus dear is +0.0005 [+0.0003, +0.0029]: the gain is not concentrated in cheap items. Cheap placebo 1.0161.
Cheap items resolved before / after the guard: 0.978 / 0.989.

## Learned width, h=30 (one run, spent)

Prereg: `docs/research/2026-12-11-quantile-width-h30-preregistration.md` (#162). Window 2026-11-11..11-30, 20 dates, 15,926 rows.

| | learned | served | per-tier multiplier |
|---|---|---|---|
| coverage | **52.9%** | 68.2% | 56.0% |
| relative width | 0.188 | 0.287 | |

- Interval score ratio vs served 1.219 [0.944, 1.328]; vs multiplier 1.157 [0.966, 1.240]. Worse on the point estimate, not
  resolved by the intervals.
- It beat served on 8 of 20 dates. Tier gap -22.6pp. Placebo 1.160 (instrument valid).

**KILL**, on both conditions: coverage is outside 80% ± 5pp, and the interval against the multiplier spans 1. With #207, the
learned width is now closed at every horizon. The served-coverage factor stays as it is.

The guard also switched inside this window's resolution dates. This prereg has no amendment for that, so the verdict stands
as frozen. Before / after: score ratio vs served 0.944 (11 dates) / 1.386 (9 dates).

**Served h=30 coverage fell through the window** (post hoc): 86.7% on forecast date 11-11, 39.1% on 11-30, while the
median 30-day move went from -7% to +16%. For the learned band, 39% of rows resolved above it and 8% below. The dates overlap
heavily, so this is about one market rise, not 20 separate failures.

## Void, not scored

- **Lag centre** (`docs/research/2026-12-07-lag-centre-preregistration.md`), all horizons. It is void if the aggregator's
  source set changes inside the window (12-08..12-27). #195 stopped youpin, one of its eight feature sources, from voting
  on 12-22. No number was computed. The newest-price read (#214) covers the same idea on dates from 12-28.
- **Market-vol widening** (#188). Void since its own 12-21 amendment, which says not to run it. The handoff still listed it
  as pending; corrected. #190, its serving layer, should be closed or re-justified on post-guard data.
