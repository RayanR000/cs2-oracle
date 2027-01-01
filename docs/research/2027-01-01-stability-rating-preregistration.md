# Preregistration: do skins rated stable hold their price for 3 days?

**Date:** 2027-01-01, written before any forecast dated on or after 2027-01-02 exists.
**Status:** LIVE. The rating is published with this note. The read decides whether it stays the site's headline.
**Why:** the site leads with ranges that have been under their 80% target since November. The exceedance head
(`exceed_p`, stored with every h=3 forecast since August) already separates calm items from jumpy ones, and the site
never showed it.

## What a rating is

A rank within the day on the served h=3 `exceed_p`, among items with an h=3 forecast and a price of $1 or more:

- **stable:** fewer than 20% of the day's items have a lower score;
- **jumpy:** at least 80% have a lower score;
- **typical:** everything else.

Tied items always share a label. The calibration layer ties 5-37% of a day's items at the lowest score, so "stable" can
be more than a fifth of the day.

The claim: a stable item's price 3 days later is within 10% of today's. Both prices are the official voted ones that score
the ranges. It says nothing about direction.

## Frozen

`backend/scripts/stability.py`: the score, the cuts (0.20 and 0.80), the 10% limit, the horizon and the universe. Changing
any of them starts a new window. The nightly model keeps retraining as usual, because the claim is about the live system.

## Seen before writing this

Forecast dates 2026-10-01 to 2026-12-28 (89 dates, about 88,000 rows), stored scores, rule chosen afterwards:

| | within 10% | within 5% |
|---|---|---|
| stable | 98.2% | 88.8% |
| typical | 94.9% | 79.6% |
| jumpy | 76.7% | 57.5% |

- It is not frozen quotes: exact zero moves are 10.6% of stable rows, 9.0% of typical and 9.9% of jumpy. Without them stable is 98.0%.
- By price group stable is 98.1 / 98.3 / 98.8% at $1-5, $5-20 and $20-100. Above $100 it is 94-96% on under 300 rows.
- The weakest 20-date stretch was 95.5%, 3.6pp above all items. Since the 2026-12-23 price change: 95.3%.
- Ranking by each item's own past 30-day volatility gives 96.6% against 98.1% for `exceed_p` on the same rows.
- It does not extend. At h=7 past volatility does slightly better (92.4% against 91.5%). At h=30 the score has no skill.
- The horizon, limit and cut were picked after looking at several. That is why this read exists.

These used average ranks for ties. The frozen rule, averaged over dates (`--seen`): stable 98.1%, all 92.0%, jumpy 76.6%,
stable minus past volatility +1.5pp, worst day 87.6%.

## The read

`venv/bin/python -m scripts.stability --read --archive-dir DATA`, once.

- **Window:** the first 20 scoreable forecast dates on or after 2027-01-02. A date counts once 80% of
  its rated items have an outcome and it is not on the excluded list. The script refuses until there are 20. With no missed nights that is about 2027-01-25.
- **Unit:** the forecast date. Rates are means over dates. Intervals are 90%, moving blocks of 3 dates, 2,000 draws.
- **Rival:** each item's mean absolute daily log change of its own h=3 base price over the 30 days before the forecast
  date (at least 15 changes), cut the same way. The comparison uses only rows where both exist.

**PASS needs all of these:**

1. stable items stay within 10% at least 95% of the time;
2. stable beats all items by at least 3pp, and the lower bound of that gap is above zero;
3. stable beats the rival's calmest group;
4. jumpy items do worse than all items.

Anything else is FAIL. Price groups, the 5% limit, the worst day and the rate without exact zero moves are reported and
do not decide it.

## What each outcome authorizes

- **PASS:** the rating stays the headline, and the site may say it passed a test fixed in advance.
- **FAIL:** a PR that takes it out of the home page headline. Its record stays on the accuracy page, including the
  failed test. If only bar 3 fails, serve the past-volatility rank instead: it is simpler.

## Known weaknesses

- Most skins barely move in 3 days, so the page must always show the rate for all items beside the stable one.
- Twenty dates with 3-day windows are about seven independent ones.
- "Stable" means compared with that day's other skins. On a day the whole market jumps, more of them will miss: the worst
  seen day was 87%.
- These are asking prices, not sales.
