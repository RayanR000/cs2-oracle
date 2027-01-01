# The site leads with a 3-day stability rating

The ranges have been under their 80% target since November, so they make a weak headline. The
exceedance head does one thing well that the site never showed: it tells calm items from jumpy ones
over 3 days. The site now shows that.

Every item with an h=3 forecast and a price of $1 or more is rated **stable**, **typical** or
**jumpy** by its rank within the day on the served h=3 `exceed_p`. The claim is that a stable item's
price is within 10% of today's after 3 days. It says nothing about direction. No model, forecast or
stored table changed: `export_site.py` computes the labels and the record each night from rows that
already exist.

## Measured

Share within 10% after 3 days, mean over forecast dates:

| | stable | all items | jumpy |
|---|---|---|---|
| 2026-10-01 to 12-28 (89 dates) | 98.1% [97.5, 98.7] | 92.0% | 76.6% |
| last 30 scored dates (11-29 to 12-28), as published | 96.4% | 86.3% | 65.2% |

- Ranking by past volatility is a close rival: stable beats its calmest group by 1.5pp [1.0, 2.1].
- It works at 3 days only. At 7 days past volatility is slightly better, and at 30 days the score has no skill.
- These dates were seen before the rule was chosen, so they are not a test.

## The test

`docs/research/2027-01-01-stability-rating-preregistration.md` fixes the bars for the first 20 scored
dates from 2027-01-02 (about 2027-01-25). If it fails, the rating leaves the home page headline. The
accuracy page says the past record was computed after the fact.

## On the site

- Home: headline, last-30-date record beside the all-items rate, "Stable only" filter.
- Item page: the label with its record.
- Accuracy page: rates by label and price group, the worst day, a weekly chart. The range coverage table stays below it, unchanged.

Code: `backend/scripts/stability.py`, `site/src/stability.ts`.
