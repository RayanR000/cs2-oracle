# Pre-registration: does a CNN on the raw price window beat the tabular PyTorch width arm?

**Date:** 2026-12-10, written and committed **before the arm is fit and before any confirmatory number is computed.**
**Status:** PROPOSED. Authorizes one frozen fit (three seeds, averaged) and one read per primary horizon (below) and nothing else. No serving, band or model change.
**Context:** the centre has no skill against last price (`2026-08-25-gbm-retirement-decision.md`; Chronos, shrinkage, ranking, release features refuted: `changelog/2026-12-10-release-features-do-not-improve-width.md`). The project stays an ML project by pointing ML at interval width (`2026-12-09-quantile-width-preregistration.md`). That prereg's PyTorch arm sees only tabular features. This tests whether the item's own recent price path adds information beyond them.

## What was seen before writing this (disclosure)

On 2026-12-10 I ran exploratory walk-forward tests on the 2016-2025 Steam archive (`source IS NULL`, 900 liquid items, one date in three; fit ≤ 2022-12-31, calibrate 2023H1, test 2023-07-15..2025-12; `backend/scripts/archive/event_width_historical_ab.py` for the harness family). The width target there is `z = log(P[t+h]/anchor) / (1.2816 * vol20 * sqrt(h))`, **not** the served half-width. Interval score (Winkler α=0.2), ratio, 90% block-bootstrap intervals, 3-seed averages:

| h | CNN / LightGBM | MLP / LightGBM | CNN / per-tier multiplier |
|---|---|---|---|
| 3 | 0.933 [0.922, 0.945] | 1.010 | 0.799 |
| 7 | 0.940 [0.929, 0.949] | 1.008 | 0.748 |
| 14 | 0.961 [0.951, 0.969] | 1.007 | 0.714 |

The CNN is a 1D conv stack over a 60-day window (two channels: price relative to the anchor in units of vol20, and an observed-mask) concatenated with five tabular features. The MLP on the tabular features alone tied LightGBM, so the gain is from the window. CNN coverage ran 1-1.5pp below LightGBM's, so part of the score gain is a narrower band at slightly lower coverage; this was not matched. A LoRA-fine-tuned Chronos-Bolt arm tied its zero-shot version and was 5-7% worse than the CNN at h=7 and h=14 on a 300-item subset, so no foundation-model arm is proposed.

This is **exploratory, on a different era, series and width denominator than the served panel, and is excluded from every bar below.**

**Live-era check, same day, before any freeze or window number.** The same harness (MLP, CNN, LightGBM, per-tier multiplier; `hw` from vol20, not the served band) was run on the voted composite the pipeline serves: 1,422 served items, 2026 only, rows within 25 days before or h days after a composition-break day excluded, windows masked before the latest break. Fit through 2026-09-30 (purged by h), calibration 10-01..10-14, test forecast dates 2026-10-15..11-18 (every second day, ~17k rows per horizon). It stops before 2026-11-19, so it touches no date of the 12-09 window or of this prereg's window. Interval-score ratios, 90% block-bootstrap intervals:

| h | CNN / LightGBM | CNN / MLP | CNN / multiplier | LightGBM / multiplier |
|---|---|---|---|---|
| 3 | 1.000 [0.970, 1.013] | 0.921 [0.901, 0.949] | 0.917 | 0.918 |
| 7 | 1.008 [0.992, 1.037] | 0.955 [0.928, 1.008] | 0.897 | 0.890 |
| 14 | 1.008 [0.987, 1.019] | 0.951 [0.938, 0.981] | 0.891 | 0.884 |

On live-era data the CNN ties LightGBM (no edge) and beats the plain MLP by 5-8%, and both beat the multiplier by 8-11%. So the 4-7% advantage over LightGBM seen on 2016-2025 Steam data did **not** reproduce here. CNN coverage ran 86-88% against LightGBM's 84-86%, so it is not a narrower band either. The test is short (about 17 dates) and small-fit, so it is low-powered. **No design change is made because of it**; the expected outcome of bar 5 (beat the tabular PyTorch arm) is now NO_GAIN_OVER_TABULAR_NN or UNDERPOWERED, and this prereg exists to find out on frozen, unseen dates.

## The one question

Out of sample on the served panel, does a frozen window-CNN (arm W) deliver ~80% coverage at a lower interval score than **all three** of: the served band, the per-tier multiplier, and the frozen tabular PyTorch arm?

The tabular arm is the honest comparator. Without it, W would take credit for what the 12-09 arm already gets.

## Arms (fixed now)

- **W:** same fit rows, calibration rows, target `z`, band construction and per-horizon scale `k_h` as the amendment-3 PyTorch arm of the 12-09 prereg, plus a window branch. Tabular inputs: standardised `logb`, `log(hw)`, `band_multiplier`, `anchor_wedge_pct`, trailing `|z|` and miss rate (NaN → 0 plus a missing flag), one-hot horizon and tier, **plus `log(vol20)`**. The window is scaled by `vol20`, so without that input the net cannot see how volatile the item is; the tabular arm has no such input, so a W win over it could come from `log(vol20)` alone. The shuffled-window placebo keeps each row's own `log(vol20)` and tabular inputs, so bar 6 is the test of whether the path adds anything beyond them. Window input: the item's voted daily prices (`backtest.price_resolution.load_voted_prices`, the same series `resolve_anchors` uses) for the 60 calendar days ending on the forecast date, forward-filled up to 5 days, expressed as `(price − base_price) / (vol20 · base_price)` clipped to ±30, with a second channel that is 1 where the cell is an observation and 0 where it is filled or missing. `vol20` is the standard deviation of daily log returns over the last 20 observations (at least 10). Rows with fewer than 10 observations are excluded from fit, calibration and window and counted in the freeze log.
- **Composition breaks:** window cells dated before the latest composition-break day inside the window are masked (value 0, mask 0), using the seven days the 2026-10-05 break-aware A/B logged (`changelog/2026-10-05-break-aware-lookbacks-ab-inconclusive.md`): 2026-01-01, 03-22, 04-16 and 07-09..07-12. The list is frozen in the instrument; the repo's own calendar is derived from data at train time and is not used. This matters because a 60-day window ending before ~2026-09-10 spans the 07-09..07-12 break.
- **Network:** Conv1d(2→16, k5) → ReLU → Conv1d(16→32, k5, stride 2) → ReLU → mean and max pool over time → concatenated with the tabular vector → 64-32 MLP with dropout 0.1 → two heads (q10, and q90 = q10 + softplus). Pinball loss at 0.10 and 0.90, AdamW lr 2e-3, weight decay 1e-4, 8 epochs, batch 4,096, `z` clipped to ±8, **three seeds (20261210, 20261211, 20261212) averaged in `z` space**, one thread, deterministic algorithms.
- **Placebo (P):** W scored with its window channel permuted across rows within the same forecast date and horizon (200 permutations; tabular inputs unchanged). Breaks the link between an item and its own path while keeping the marginal distribution.
- **Comparators on the same window rows:** the served band as published, the per-tier multiplier (fit on the same calibration rows), and the frozen amendment-3 PyTorch artifact `quantile-width-nn-clean-2026-12-09/` and LightGBM artifact `quantile-width-clean-2026-12-09/`. Both are loaded, never refit.

## Frozen before the first read

Fixed by a freeze commit that adds `backend/scripts/window_cnn_width_read.py --freeze` output under `docs/research/artifacts/window-cnn-width-2026-12-10/` (weights for the three seeds, config, per-horizon `k_h`, SHA256 of the weights).

- **Fit rows:** served cohort ≥ $1, `excluded_forecast_date` applied, forecast dates 2026-08-20..2026-10-31, `resolved_at` ≤ 2026-11-01. **Calibration rows:** forecast dates 2026-11-01..2026-11-18 with `resolved_at` ≤ 2026-11-19. Identical to the clean arms of the 12-09 prereg, so the comparison is paired on data.
- **Horizons:** h=3 and h=7 primary. h=14 secondary, reported, never promoted. h=30 not scored.
- **Instrument:** a new script (+ tests on synthetic panels with a known path-dependent width, a known null, the shuffled-window placebo, masked cells and a deterministic freeze) **written and tested before the freeze commit.** It reuses the 12-09 instrument's scoring, bootstrap and verdict code.

## Panel and statistics

- **Window:** the first 20 scoreable forecast dates on or after **2026-12-10**, per horizon. The 12-09 prereg's window (first 20 dates ≥ 2026-11-19) ends before 2026-12-10 at every primary horizon, so the two windows share no forecast dates. **Read timing: not before the 12-09 prereg's read at the same horizon.** Expected: h=3 ~01-02, h=7 ~01-06, h=14 ~01-13. The instrument refuses to run earlier.
- **Interval score:** Winkler α=0.2, divided by base price, mean over rows, in dollars against `actual_price` (same basis as the 12-09 prereg).
- **Intervals:** moving-block bootstrap over forecast dates, block = h, 2,000 resamples, 90% intervals.
- **Reported:** marginal coverage of W, the tabular PyTorch arm, LightGBM, the multiplier and the served band; per-tier coverage (tiers 1-3) and gap G = cov(tier 3) − cov(tier 1); mean relative width; ratios W/served, W/multiplier, W/tabular-NN, W/P; **the interval score of W and of the tabular arm after rescaling both to exactly 80% window coverage** (descriptive; it answers the matched-coverage question the exploratory run left open).

## Bars

**PASS (per primary horizon), all of:**
1. W marginal coverage within ±3pp of 0.80;
2. interval-score ratio vs served ≤ 0.95 with the 90% upper bound < 1;
3. ratio vs the per-tier multiplier ≤ 0.98 with the 90% upper bound < 1;
4. |G| ≤ 5pp;
5. ratio vs the frozen tabular PyTorch arm ≤ 1.00 with the 90% upper bound < 1;
6. ratio W/P < 1 with the 90% upper bound < 1 (the item's own path is what helps).

**Overall PASS** requires both primary horizons to pass.

**KILL (either):** at h=3 or h=7, coverage is outside ±3pp, **or** the ratio vs the multiplier has its 90% interval spanning 1. Then the window adds no case over a per-tier rescale.

**NO_GAIN_OVER_TABULAR_NN:** bars 1-4 and 6 pass but bar 5 does not. W is recorded as not better than the simpler arm.

One passing and one failing is **UNDERPOWERED**, not promoted. A failed bar does not license revising the bar, refitting, adding seeds or arms, or running a second fit on the window.

## What a PASS authorizes

Only a second preregistration for an offline replay of W as the served width on a fresh window. Nothing here touches serving.

## Standing constraints

Range forecaster only: no directional claim and no centre model; the centre is last price. W multiplies the already-served half-width by a learned factor; it defines no sigma-shaped scale (`AGENTS.md`). The torch + LightGBM deadlock on macOS applies if both load in one process: set `OMP_NUM_THREADS=1` and `torch.set_num_threads(1)`.

## Known weaknesses (disclosed)

- **Small fit relative to the exploratory run.** About 130k fit rows over ~50 dates, against ~470k rows over ~780 dates. The CNN may not train as well here. If it fails for that reason, the next step would be a pretrain-on-archive-then-fine-tune design, which is a separate prereg and is **not** authorized here.
- **Different width denominator.** The exploratory z divides by a volatility-scaled half-width; here it divides by the served climatology half-width.
- **Break-masked windows.** Early fit rows lose part of their window to the 07-09..07-12 mask, so those rows carry less path information than later ones.
- **Coverage trade.** In the exploratory run the CNN's band was slightly narrower at slightly lower coverage; bar 1 and the matched-coverage report exist to catch exactly that.
- **Windows are date-level evidence.** 20 dates is a short panel; the block bootstrap handles inference, it cannot create power. UNDERPOWERED is a likely outcome and is reported as such.
