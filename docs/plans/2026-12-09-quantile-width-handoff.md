# Handoff: quantile-width reads (2026-12-09)

Branch `docs/quantile-width-prereg`, **PR #154** (open, not merged). Nothing here changes serving.

## Where this came from

The user asked how to make cs2-oracle more accurate. Point/centre accuracy is closed: every centre test was refuted (shrinkage, ranking, TFT, clean-era, archive-basis, Chronos #152). The GBM centre loses to last price at h=3/7/30 on the mature panel. **The user declined to retire the GBM because they want it to stay an ML project**, so ML was pointed at band width, where the error is measurable: coverage rises with price tier (h=3: 76.6% at $1–2 vs 94% at $25–100, target 80%).

## What exists

- **Prereg:** `docs/research/2026-12-09-quantile-width-preregistration.md`. Read it before any output. It has three amendments. Amendment 3 is final: **no further changes once a window number has been computed.**
- **Instrument:** `backend/scripts/quantile_width_read.py` (LightGBM arm, `--freeze` / `--read`). PyTorch arm: `backend/scripts/quantile_width_nn.py`. Tests: `backend/tests/test_quantile_width_read.py` (13 tests; the torch ones skip in CI, which installs only `dev`).
- **What the models do:** predict q10/q90 of `z = (actual/base − 1) / served half-width`. Centre = last price. The band is the served half-width times learned offsets, with a per-horizon scale `k_h` fit on 11-01..11-18.
- **Frozen artifacts (the ones to read)**, under `docs/research/artifacts/`, fit on 2026-08-20..10-31 (130,732 rows):

  | Arm | Dir | Hash |
  |---|---|---|
  | LightGBM | `quantile-width-clean-2026-12-09/` | sha256 `e365bcd7…825fd6` |
  | PyTorch MLP | `quantile-width-nn-clean-2026-12-09/` | weights sha256 `74abbc01…a9d10a` |

  `quantile-width-2026-12-09/` and `quantile-width-nn-2026-12-09/` are **SUPERSEDED** (trained with pre-08-20 rows). Never read them.

## Next actions, in order

1. **~2026-12-12: h=3 read.** The window is the first 20 forecast dates ≥ 2026-11-19. On 12-09 h=3 had 17 dates, h=7 13, h=14 6. Run the **tier-coverage read the same day** (`scripts/tier_coverage_read.py --horizon 3`, PR #146, also one run only).
2. **~12-15: h=7.** **~12-22: h=14** (reported only, never promoted).
3. **After each read:**
   - add a `docs/changelog/` note;
   - add a `docs/experiment_log.csv` row (verdict + link; `test_experiment_log.py` checks the schema);
   - report the overall verdict once both h=3 and h=7 are in.
4. **If both arms reach PASS**, the PyTorch arm counts only with `challenger verdict: PASS`, meaning it also beats LightGBM. A PASS authorizes **only** a second prereg for a serving replay on a fresh window. It is not a serving change.

**Read command** (from `backend/`; one run per horizon, never re-run after seeing a number):

```
venv/bin/python -m scripts.quantile_width_read --read --horizon 3 \
  --artifact ../docs/research/artifacts/quantile-width-clean-2026-12-09 \
  --nn-artifact ../docs/research/artifacts/quantile-width-nn-clean-2026-12-09
```

It refuses with exit code 2 and computes nothing if fewer than 20 window dates exist. A refusal is safe and doesn't use up the read.

## Data: the local copy is stale

`cs2-oracle/price-archive/ops` stops at 11-22, and the local `cs2-oracle-data` checkout is diverged (09-20). For a read, make a fresh sparse clone and point `db.parquet.OPS_DIR` at it:

```
git clone --depth 1 --filter=blob:none --sparse https://github.com/RayanR000/cs2-oracle-data.git <dir>
cd <dir> && git sparse-checkout set price-archive/ops
```

Then, from `backend/`:

```
PYTHONPATH=. venv/bin/python -c "
from pathlib import Path; import sys, runpy
from db import parquet; parquet.OPS_DIR = Path('<dir>/price-archive/ops')
sys.argv = ['x', '--read', '--horizon', '3', '--artifact', '../docs/research/artifacts/quantile-width-clean-2026-12-09',
            '--nn-artifact', '../docs/research/artifacts/quantile-width-nn-clean-2026-12-09']
runpy.run_module('scripts.quantile_width_read', run_name='__main__')"
```

Use the same `OPS_DIR` patch for `scripts.tier_coverage_read`. The newest resolved forecast date trails the calendar by about h + 1 days. The nightly chain lands about 23:00–02:00 UTC.

## Gotchas

- **Scoring basis:** dollars against `actual_price`, and the served band is the *published* one (not rebased by `base_price / current_price`). Its coverage is the dollar-basis figure, not `in_interval`.
- **Not a sigma denominator.** `AGENTS.md` retires sigma-shaped scales. This is a learned correction of the served band; the prereg argues that explicitly.
- **Deterministic freezes:** the torch fit uses 1 thread and deterministic algorithms. Re-freezing the LightGBM arm reproduced its hash after the refactor. `freeze` refuses to overwrite an artifact dir.
- **Trailing features** look back across 08-20, so an item's first ~20 rows after the switch partly reflect the old band. This is disclosed and not fixed.

## Exploratory nulls from 12-09 (don't retry)

- **Weekday effect:** Sunday forecast dates cover least (~0.77) at every horizon, but each weekday mean has a standard error of about 4pp. Noise.
- **Regime signal:** date-level coverage persists (lag-1 autocorrelation 0.62–0.81), but neither 3- or 7-day market realised vol from prices nor h-lagged outcomes predicts it out of sample (test R² ≤ 0.06, mostly negative).
- **Validation split (fit ≤ 09-24, test 10-15..11-18):** LightGBM interval score was 0.87 / 0.91 / 0.91× served at h = 3 / 7 / 14, but coverage was about 75%. The PyTorch MLP was 0.77–0.79 / 0.85–0.88 / 0.91–0.97× over 3 seeds, with coverage 0.77–0.84. These results are disclosed in the prereg and are not confirmatory.

## Side tests from 12-09 (exploratory, pre-11-19 only)

See `docs/changelog/2026-12-09-quantile-width-exploratory-arms.md`. In 3 rolling cuts PyTorch beat
LightGBM by about 6% at h=3 and tied at h=7. No hybrid or other learner beat it (CatBoost, blend,
tier routing, per-tier `k`, 5-seed average). No cut reached PASS against the multiplier bars, so
the risk at the read is that both arms fail, not that PyTorch loses. Tuning stopped; nothing was
added to the prereg. If LightGBM and torch run in one process, set `torch.set_num_threads(1)` and
`OMP_NUM_THREADS=1`, or it deadlocks on macOS.

Delete this handoff in the PR that records the h=14 read (~12-22).

## Other open items (not part of this PR)

- **Lag-centre read** (#153 prereg, `docs/research/2026-12-07-lag-centre-preregistration.md`): check its read date.
- **h=30 band factor re-read:** live since 10-15, and should have 20 post-factor dates by now.
- **GBM retirement:** the centre loses to last price, but the user wants to keep ML. Don't push retirement again unless they reopen it.
- **Supabase Phase 4 PR 7** (human: final backup, pause Supabase).
