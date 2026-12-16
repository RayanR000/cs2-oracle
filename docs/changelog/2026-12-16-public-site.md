# Public site

**Date:** 2026-12-16 · **Design:** `docs/specs/2026-12-16-public-site-design.md` · **Plan:** `docs/plans/2026-12-16-public-site.md`

The frontend deleted on 2026-08-10 is rebuilt as a small static site in `site/`. It has three pages:

- **Search:** served items at or above $1.
- **Item page:** the price and the low/high range at 3, 7, 14 and 30 days.
- **Accuracy page:** the dollar-basis hit rate by price tier and horizon over the last 30 scored dates, plus a weekly
  series against the 80% target.

There is no direction, no mid point and no confidence tag, because this is a range forecaster.

`backend/scripts/export_site.py` writes the JSON from the ops partitions. `site.yml` runs after each successful Backtest
Accuracy run: it exports, tests, builds and deploys to GitHub Pages. It is a separate workflow so a site failure cannot
fail the nightly chain, and a failed export writes nothing, so the last deploy stays up.

**Known on first build** (from the 2026-12-15 data):

- 984 items.
- Tiers 4-5 show "—" because they have under 200 scored rows in the window.
- The weekly chart keeps the July anchor-basis dip (about 30%) because bad weeks stay in.
- The accuracy shown is the band served before the per-tier factor (#185). It should move toward 80% over the following weeks.
