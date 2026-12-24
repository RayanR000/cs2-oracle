# Preregistration: do daily 7-day ratings pick items that beat the market?

**Date:** 2026-12-23, written before any rating on or after 2026-12-24 exists.
**Status:** PROPOSED. Authorizes a private nightly log and one read. No page, band, centre or forecast changes.
**Why:** a range gives a reader little to act on. On seen dates the served h=3 band scored about 11% worse than one flat
percentage per price tier (Oct 15 to Dec 3) and tied it in December. A rank against the market looked like the stronger
signal. If it holds, the site gets ratings as the headline and keeps the ranges underneath.

## What a rating is

A rank within the day: "strong" is the top 10% of rated items by expected move against the median item. It is not a price
direction. A strong item can fall, and in the replay it usually did.

## Frozen

- **Code:** `backend/scripts/item_ratings.py`, `VERSION = "ratings-v1"`. A change to the features, label, parameters or universe
  needs a new version, and a new version starts a new window.
- **Universe:** items with a served h=7 forecast, current price >= $1, and at least 3 of 4 live venues quoting that day
  (buff163, csfloat, csmoney, skinport).
- **Features:** those of `learned_band_h3_read.build`, from that day and earlier.
- **Label:** live-venue log move from day d+1 to d+8, minus that day's median, clipped at 0.7. It starts a day late because a
  reader acts after publication, and because part of a same-day move is venue noise.
- **Model:** LightGBM L1, 250 trees, seed 0, refit nightly on every move already finished, from 2026-08-13.
- **Log:** `price-archive/ops/item_ratings/YYYY-MM.parquet` in the private data repo. First write wins. Only the newest day can
  be logged, at most one day old, so a missed day stays missing. Three rival rankings are frozen beside each rating: the
  served centre, the raw ask gap, and 7-day reversal.

## Seen before writing this

- **Fall predictions scored as picks** (another model, Oct 15 to Dec 3, h=3/7/14, buying a day late). At h=7 top picks beat
  the market 65% (official) and 61% (live). h=7 was chosen after seeing all three.
- **This code replayed on the same 50 dates**, one configuration, run once:

| h=7, buy a day late | official | live venues |
|---|---|---|
| top 10% beats the median item | 67.7% [66.6, 71.7] | 62.6% [60.9, 67.3] |
| top minus bottom, medians | +3.32pp [+2.74, +4.78] | +2.55pp [+2.22, +3.86] |
| rival: served centre | 57.3%, +1.12pp | 54.6%, +0.34pp |
| rival: raw ask gap | 60.5%, +2.74pp | 59.3%, +2.40pp |
| rival: 7-day reversal | 55.1%, +1.89pp | 55.3%, +2.10pp |
| top picks, mean after a 2% fee | -1.44% | -2.25% |

- **Within price groups, same replay.** Picks re-ranked inside their group and compared with that group's median item. "Lags" is
  the share of bottom picks below it. The lag figure was added after seeing the negative $20-100 spread.

| group (items a day) | top beats it, official / live | bottom lags it, official / live | top minus bottom, official / live |
|---|---|---|---|
| $1-5 (570) | 66.0% / 61.8% | 63.1% / 60.5% | +3.97 / +3.20pp |
| $5-20 (172) | 66.9% / 62.0% | 56.0% [49.3, 66.4] / 53.3% [47.1, 64.0] | +1.78 / +0.89pp |
| $20-100 (59) | 70.7% / 60.8% | 42.5% [28.8, 55.1] / 42.5% [29.5, 57.5] | -2.32 / -2.88pp |

  Strong picks held up in all three groups. Weak picks held up only in $1-5; in $20-100 they beat the strong ones.
- **Most of the edge is the ask gap.** On live venues the model adds about 3pp of beat rate and little spread over sorting by
  the gap alone.
- **It did not make money.** The market fell in the replay and top picks fell less.
- No rating accuracy has been computed for any forecast date after 12-03. A dry run rated 2026-12-22 to test the log; its
  outcomes do not exist yet and it is outside the window.
- The nightly fit trains on dates inside the #163 gap window (from 12-04). No score or coefficient from those dates is printed,
  and this does not change that read.

## The read

`backend/scripts/item_ratings_read.py --read --archive-dir DATA`, once.

- **Window:** the first 20 days logged on time by `ratings-v1` on or after 2026-12-24. The script refuses until the last one has
  finished. With no missed nights that is about 2027-01-20.
- **Yardsticks:** the official voted price and the live-venue median, both from d+1 to d+8.
- **Intervals:** 90%, moving blocks of 8 days, 2,000 draws.

**PASS needs all of these on both yardsticks:**

1. top picks beat the day's median item at least 55% of the time;
2. the lower bound of that rate is above 50%;
3. top minus bottom (daily medians) has a lower bound above zero;
4. the beat rate is above the 95th percentile of ranks shuffled within the day;
5. the beat rate is above the served centre's.

Anything else is FAIL. The gap and reversal rivals, the after-fee return and the price groups are reported and do not decide it.

**Price groups** ($1-5, $5-20, $20-100 at the logged price; days with under 20 items in a group are skipped) only decide which
lists the home page's price filter shows, and only after a PASS:

- a group's "strongest" list needs the lower bound of its top beat rate above 50% on both yardsticks;
- a group's "weakest" list needs the lower bound of its bottom lag rate above 50% on both yardsticks.

A list that misses its bar is not shown. A group good enough on its own does not rescue a FAIL.

## What each outcome authorizes

- **PASS:** a PR that turns the rating pages on, with the full pick record including losers, wording that a rating is relative,
  and no "buy" or "sell" label. If the raw gap matches the model, serve the gap instead: it is simpler.
- **FAIL:** the site stays as it is. The log can go on, but no second read on this window.

## Known weaknesses

- Twenty overlapping 7-day windows are about three independent ones. A PASS is early evidence, and the pages should say so.
- The training history is mostly one falling market. A rising one is untested.
- These are asking prices, not sales. The ask gap can reflect stale listings, and some picks may not be buyable at the quote.
