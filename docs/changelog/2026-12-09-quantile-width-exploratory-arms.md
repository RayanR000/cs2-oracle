# Quantile-width side tests: PyTorch leads LightGBM at h=3; no hybrid or other learner beats it

**Date:** 2026-12-09
**Scripts:** `backend/scripts/archive/quantile_width_explore_{rolling,why,hybrid,next}.py`
**Status:** exploratory, **not preregistered**, and **not part of the confirmatory read** in
`docs/research/2026-12-09-quantile-width-preregistration.md`. Nothing here amends that prereg or
adds an arm to it. Every script drops all rows with forecast date ≥ 2026-11-19 right after
loading and asserts it, so the confirmatory window was never loaded.

## Question

Before the h=3 read (~12-12): on clean-era data only, does the PyTorch arm beat the LightGBM
arm out of sample, why, and does any hybrid or other learner do better?

## Method

Rolling origin, three cuts inside 2026-08-20..11-18. Each cut fits on 08-20..fit end, calibrates
`k_h` on the next 18 days (as in the real freeze), and scores the next 14 forecast dates. Same
fit/cal panels (`qw.freeze_panels`), target `z`, features and band construction as the frozen
arms; only the learner or the combination changes. Score = Winkler interval score (α = 0.2) per
dollar of base price, reported as a ratio to the served band. Data: sparse clone of
`cs2-oracle-data` at e842988 (2026-12-08).

| Cut | Fit | Calibrate | Test |
|---|---|---|---|
| 0 | 08-20..09-15 (15,471 rows) | 09-16..10-03 | 10-04..10-17 |
| 1 | 08-20..09-29 (45,712) | 09-30..10-17 | 10-18..10-31 |
| 2 | 08-20..10-13 (82,835) | 10-14..10-31 | 11-01..11-14 |

The test windows overlap the validation split already disclosed in the prereg (10-15..11-18),
which informed the arm design, so these are not independent of it.

## Results

**PyTorch vs LightGBM** (score ratio, 90% block-bootstrap CI over dates):

| h | Cut 0 | Cut 1 | Cut 2 |
|---|---|---|---|
| 3 | 0.946 [0.876, 1.022] | 0.936 [0.887, 0.954] | 0.935 [0.916, 0.973] |
| 7 | 1.004 [0.985, 1.025] | 0.958 [0.947, 0.956] | 1.007 [0.992, 1.030] |

At h=3 PyTorch is about 6% better in every cut. h=7 is a tie. No cut reached the prereg's PASS
for either arm (KILL / UNDERPOWERED / VOID on coverage tolerance or the per-tier-multiplier bars),
so the realistic risk at the read is both arms failing against the multiplier, not PyTorch losing.

**Where the h=3 lead comes from** (mean over cuts):

| Arm | Coverage | Width | Miss penalty | Score / served |
|---|---|---|---|---|
| Served | 81.3% | 0.111 | 0.184 | 1.000 |
| LightGBM | 80.4% | 0.089 | 0.155 | 0.828 |
| PyTorch | 79.4% | 0.101 | 0.128 | 0.777 |

PyTorch's ranges are *wider*; its misses are smaller. The lead is in tier 1 ($1–5, about
two-thirds of rows): 0.234 vs 0.261 at near-equal width. LightGBM wins tier 2 ($5–20), 0.222 vs
0.234, where PyTorch widens (0.121 vs 0.076) without more coverage.

**Explanations tested** (all h=3, mean score / served):

| Hypothesis | Test | Result |
|---|---|---|
| LightGBM buckets too coarse | `min_child_samples` 500 → 50, 63 leaves, 600 trees | 0.828 → 0.824: refuted |
| PyTorch's z clip at 8 helps | clip removed | 0.777 → 0.766: refuted (no clip is, if anything, better) |
| Joint edges help | CatBoost MultiQuantile vs two separate CatBoost quantile models | 0.829 vs 0.821: refuted |

Three tree learners land at 0.82–0.83 and the MLP at 0.78, so the difference is trees vs a smooth
network, not any single setting.

**Hybrids and other learners** (score / served; every choice made on calibration rows):

| Arm | h=3 | h=7 |
|---|---|---|
| PyTorch (single) | 0.777 | 0.944 |
| Routed per tier (pick arm on cal) | 0.767 | 0.941 |
| PyTorch, 5-seed average | 0.774 | 0.939 |
| Blend (average of both arms' z edges) | 0.787 | 0.941 |
| Per-tier `k` (Mondrian) on either arm | ±0.001 | ±0.002 |
| CatBoost MultiQuantile | 0.829 | 0.951 |

Routing is the only gain over a single PyTorch net (~1%), and its per-tier picks flip between
cuts, so it is noise. The 5-seed average is worse than one seed in one of the three h=3 cuts. A
retrained single seed reproduced the frozen arm's scores exactly (pipeline check).

## Decision

The single PyTorch MLP stays the challenger; no new arm is added. Four rounds of side tests moved
the score by ≤1% each, so tuning stops here and the 12-12 / 12-15 reads decide. Not retried:
NGBoost (a modelled-sigma family, see root `AGENTS.md`) and MAPIE (duplicates the existing `k_h`
calibration). Untested leads if the read passes and a second prereg is written: TabM /
FT-Transformer, TabPFN (needs subsampling to ~10k rows).

CatBoost 1.2.10 was installed in the local venv only; it is not a project dependency.
