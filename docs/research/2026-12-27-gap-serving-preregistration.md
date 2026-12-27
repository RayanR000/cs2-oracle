# Pre-registration: would serving the cross-market ask gap improve the h=7 and h=14 forecast?

**Date:** 2026-12-27, written before the #163 reads (h=7 about 12-30, h=14 about 01-06) and before any
window date had a forecast.
**Status:** PROPOSED; frozen when merged. **Conditional:** each horizon is valid only if #163 passes at
that horizon. If #163 fails there (or is INCONCLUSIVE under its 12-21 amendment), this test is void at
that horizon and is never run.
**Instrument:** `backend/scripts/gap_serving_read.py` (+ `tests/test_gap_serving_read.py`).

## Why now

#163 scores the centre only, and a PASS there authorizes one thing: a replay of the shift as the
served forecast on a fresh window. Fixing that replay now keeps its design blind to the #163 result
and lets the window start on 12-28 instead of after the reads (about 3 days saved at h=7, 10 at h=14).

## What was seen first (disclosure)

All exploratory, 2026-12-27, data commit fcd0f4c, forecast dates 10-01..12-03, rows ≥ $1. No forecast
date from 12-04 on was scored here. An interim look at #163 on 2026-12-17 did see its first 6 h=7 window dates
(ratio 0.978); none is in this window.

**This instrument, `--replay`** (64 dates, ratios vs served):

| | h=7 | h=14 |
|---|---|---|
| centre error | 0.980 [0.975, 0.983] | 0.984 [0.978, 0.986] |
| interval score | 0.977 [0.970, 0.980] | 0.983 [0.978, 0.987] |
| **centre error, live-venue prices** | **0.995 [0.990, 0.998]** | **0.996 [0.991, 0.999]** |
| dates won | 58/64 | 59/64 |
| coverage, shifted vs served | 78.2 vs 78.7% | 78.2 vs 78.4% |

- **Most of the gain is in the voted price, not the market.** Scored on the median of buff163, csfloat,
  csmoney and skinport, it is about 0.5%. The shift mostly predicts the base price catching up with other
  venues. The stale-source guard (#195, live 12-22) removed one cause of that lag, so the gain in this
  window may be much smaller than above.
- The frozen coefficients were fitted on dates through 11-26, so most of the replay is in sample. On
  the 7 dates after that, centre error was 0.985 (h=7) and 0.991 (h=14).
- **Centre choice.** `HANDOFF_2026-12-23.md` suggested shifting the last price. On these dates that is
  worse: 0.991 / 1.012 vs served. The served centre is shifted instead.
- **Bids** (walk-forward) made centre error slightly worse and interval score slightly better, so they are
  reported and decide nothing.

## Frozen procedure

- **Gap:** as in #163, `log(median min_ask of market_csgo, waxpeer, lis_skins / base_price)` minus the
  day's mean. One change: a quote collected more than 30 h after its day's 00:00 UTC is dropped, because it
  may postdate the forecast (6 of 112 days had some). No quote means no shift.
- **Shift:** served low, mid and high are all multiplied by `exp(beta_h * gap)`, with the #163 betas
  (0.170 / 0.195, `artifacts/cross-market-gap-2026-12-11/config.json`). Nothing is refitted.
- **Bids arm (reported):** adds `a * bid gap + b * 3-day bid change`, both minus the day's mean, with
  (a, b) = (0.0577, 0.0659) at h=7 and (0.0827, 0.0634) at h=14, fitted by `--fit-bids` on dates ≤ 11-26.
- **Rows:** `base_price` ≥ $1, resolved, `excluded_forecast_date` applied.
- **Window:** the first 20 scoreable forecast dates on or after **2026-12-28**. Reads about **2027-01-23**
  (h=7) and **2027-01-30** (h=14). One run each; later dates never enter; a refusal does not use up a read.

## Metric and bars (per horizon)

Losses are per dollar of base price, as a ratio of sums to the unshifted served forecast. 90%
moving-block bootstrap over dates (block 7, 2,000 draws).

**PASS**, all of:

1. centre error ≤ 0.99, upper bound < 1;
2. dollar error < 1;
3. at least 13 of 20 dates won;
4. interval (Winkler, 80%) score ≤ 0.99, upper bound < 1;
5. centre error < 1 on live-venue prices;
6. coverage no further from 80% than the served band's, within 1pp;
7. no tier 1-3 loses more than 3pp of coverage.

**VOID** if shuffling the gap between the day's items also lowers centre error. Otherwise **FAIL**. A
failed bar does not license a new bar, coefficient or feature on this window.

Bar 1 is looser than #163's 0.985. #163 asks whether the signal is real; this asks whether serving it
is worth it, and adds four bars #163 does not have (4-7). It was set after seeing the table above.

## What a PASS authorizes

A reviewed PR that applies the shift nightly behind a flag that is off. Turning it on is a separate
decision by the user. A PASS is not evidence for the bids arm, which would need its own test.

## Known risks

- One regime: 20 dates hold about 3 independent 7-day windows and 1-2 14-day ones. h=14 is weak evidence.
- The first window dates overlap in calendar time with the last #163 outcomes (through 12-30 at h=7,
  01-06 at h=14), so the two tests are not fully independent. No forecast date is in both.
- If serving at h=7 or h=14 changes inside the window, the read reports the switch date and the ratio on
  each side; a PASS that holds on only one side is INCONCLUSIVE.

## Running it

Save the #163 output first; the instrument checks that it says PASS at the same horizon. The #163 script
takes outcomes from the checkout's own `price-archive/ops`, whatever `--archive-dir` says, and the local
copy is stale. Run both from a fresh worktree with `price-archive` linked to an extract of the data repo's
origin/main (as CI does):

    ln -s DATA/price-archive price-archive && cd backend
    venv/bin/python -m scripts.cross_market_gap_read --read --horizon 7 --artifact ../docs/research/artifacts/cross-market-gap-2026-12-11 > FILE
    venv/bin/python -m scripts.gap_serving_read --read --horizon 7 --first-read FILE --archive-dir ../price-archive

## Amendment 2026-12-27 (disclosed, before any window date; no bar, window or number changes)

"Centre error on live-venue prices" (bar 5 and the 0.995 / 0.996 above) compares the forecast's return
with the live venues' **return from the forecast day**, not with their price. It asks whether the shift
predicts the market's move. Against the live **price level** at the target, the same replay gives 0.972
(h=7) and 0.979 (h=14). So the reading above that most of the gain is "in the voted price, not the market"
holds for moves only: the published price also lands closer to the live price. Bar 5 stays on the move.
