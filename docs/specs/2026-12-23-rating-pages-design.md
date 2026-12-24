# Rating pages: design

**Date:** 2026-12-23 · **Status:** built, switched off · **Extends:** `2026-12-16-public-site-design.md`

## Intent

A range alone gives a reader little to act on. The user wants the site to feel like a stock predictor. Ratings become the headline,
and the ranges stay underneath as each item's low and high case.

## Switch

`RATINGS_PUBLIC = False` in `backend/scripts/export_site.py`. The exported files are public and the ratings log is private, so while it
is off the export never opens the log and writes nothing about ratings. The pages show rating elements only when `meta.json` says
`"ratings": true`. Local preview: `python -m scripts.export_site --out ../site/public/data --preview-ratings`. A test keeps that flag out of
`site.yml`.

Turning it on is a one-line PR, allowed only after the read in `docs/research/2026-12-23-skin-ratings-preregistration.md` passes.

## Pages

- **Home:** search, then the ten strongest and ten weakest skins, then one sentence on how past strong picks did.
  A price filter (all, $1-5, $5-20, $20-100) re-ranks each group on its own, because about 90% of overall strong picks are $1-5
  items. Each group shows its own record.
- **Item:** the rating, what it means, its place that day, then the ranges. An unrated item says why.
- **Accuracy:** share of strong picks that beat the market, typical moves of strong, market and weak, then every finished strong and weak
  pick by date, losers included. The range record follows.

## Rules

- A rating is relative. This narrows the earlier anti-goal of "any up/down call": there is still no price direction, and no buy or
  sell label. The home and item pages say a strong skin can lose value.
- The model's expected move is not shown. Its size has not been checked, only its order.
- Picks logged late never count, and a missed night shows no ratings instead of old ones.
- Daily figures come from the read's own scorer (`item_ratings_read.per_day`), so the page and the test cannot disagree.

- The filter shows a group's list only if its picks held up there (`GROUP_LISTS`). In the replay weak picks did not lag their group
  above $5, so $5-20 and $20-100 show no weakest list and say why.

## Before turning it on

- Set `GROUP_LISTS` from the read's price-group rule. The current set comes from replayed dates.
- An item page can still say "Weak" on a skin above $5, where weak ratings did not hold up. Decide that label from the same read.
- The page scores picks on the official price only, because the site build has no per-venue prices. In the replay that was the kinder
  yardstick (68% against 63% on live venues). Publish the live figure too, or state it.
- Say that the evidence is early: 20 overlapping days hold about three independent weeks.
