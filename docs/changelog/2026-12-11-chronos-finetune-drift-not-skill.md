# Fine-tuned Chronos-Bolt learned the market's drift, not item-level skill

**Date:** 2026-12-11
**Scripts:** `backend/scripts/archive/chronos_finetune.py` (train + score), `backend/scripts/archive/chronos_finetune_diag.py` (diagnostics)
**Status:** exploratory and **not preregistered**; capped at 30 min wall clock (a full run takes ~4 min on an M4, MPS). No serving change.

## Question

The zero-shot Chronos-Bolt centre was a random walk plus noise (`2026-12-07-chronos-zeroshot-null.md`).
Does fine-tuning `amazon/chronos-bolt-small` on this archive give a centre that beats last price?

## Method

- **Panel and scoring:** the 12-07 panel (328 stratified items, last 25 scoreable forecast dates per
  horizon, relative error on the served rows' `r_actual`, skill vs last price). Zero-shot and fine-tuned
  are scored on identical contexts.
- **Series:** the daily **median across the seven spot sources**, through `prices_relation` and
  `archive_universe_sql_filter()`. The first launch used `aggregator_sync`; it is exactly flat on 87%
  of consecutive days (the median series: 38%), validation returns were all zero (`-inf` skill), and the
  run was killed. The 12-07 zero-shot test used that flat series, so its null was weaker than it read;
  zero-shot on the better series is still negative (below).
- **Split:** cutoff = the earliest test forecast date (2026-10-18). Training targets end by 10-01,
  validation contexts end 10-02 or later with targets before the cutoff, test contexts end at or after the
  cutoff. 12,989 training windows (stride 2), 2,885 validation windows. Full fine-tune, AdamW, lr 1e-5,
  batch 64, up to 4 epochs. Epoch chosen on validation h=7 skill only; the test is read once.
- **Epochs:** validation skill +0.0053 (zero-shot), **+0.0125 after epoch 1**, then +0.0026, +0.0003,
  -0.0004. Best epoch 1. It overfits within an epoch.

## Result

Skill vs last price, 90% date-bootstrap CI:

| h | zero-shot | fine-tuned | served GBM |
|---|---|---|---|
| 3 | -1.424 | -1.841 [-4.290, -0.280] | -0.070 |
| 7 | -0.059 | -0.093 [-0.116, -0.073] | +0.011 |
| 14 | -0.043 | +0.037 [-0.004, +0.074] | +0.054 |
| 30 | -0.064 | **+0.187 [+0.157, +0.213]** | -0.119 |

The h=30 figure is a market-wide call, not item skill (`chronos_finetune_diag.py`):

| h | share of centres > 0 | mean centre vs mean actual | cross-sectional skill, fine-tuned | zero-shot |
|---|---|---|---|---|
| 3 | 57% | +9.0 vs +0.3 pp | -2.89 | -2.22 |
| 7 | 45% | -0.2 vs -1.8 pp | -0.12 | -0.10 |
| 14 | 16% | -2.1 vs -3.7 pp | -0.09 | -0.08 |
| 30 | **2%** | -6.7 vs -6.3 pp | -0.13 | -0.08 |

Cross-sectional skill removes each forecast date's mean from both centre and actual. At h=30 the model
called a fall for 98% of items and the market fell ~6.3%. The 25 h=30 test dates have almost fully
overlapping targets, so a block bootstrap (block = h dates) has a single block and its interval
collapses to [+0.187, +0.187]: one market episode. A constant centre fitted on the test rows would score
+0.29. The h=3 mean centre of +9 pp against a median |centre| of 1.6% means a few contexts blow up.

## Verdict

`refuted` as an item-level signal. Fine-tuning taught the model that prices drift down, which was true
in its training months and again in the test months; it learned nothing about which items move. This
matches `AGENTS.md` (no idiosyncratic per-item signal once the market factor is removed) and the
2026-08-06 and 2026-08-11 market-wide nulls. It is also exactly what a one-regime panel rewards, so a
drift call would look good until the market turns.

## Not done, and why

- **Chronos-2 with covariates:** the one variant that could use the cross-market gap. Not run; the gap
  preregistration (`research/2026-12-11-cross-market-gap-preregistration.md`) tests that input directly with
  one frozen parameter, and a pretrained model has to beat that to be worth anything.
- **Other univariate foundation models (TimesFM, Moirai, Lag-Llama):** same price-only input, same ~157
  days of one regime. No reason to expect a different outcome.
