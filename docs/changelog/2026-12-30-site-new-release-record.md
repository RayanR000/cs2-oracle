# Site: new releases show their own record

**Date:** 2026-12-30
**Status:** display only. No forecast, width or scoring change.

## The problem

222 of the site's 1,041 items are new releases (`models/serve_universe.py`: served at h=3 only, never in the training
or calibration universe). Their pages quoted the **7-day record of established items** in the same price group: a horizon
they are not forecast at, from a set they are not in. The accuracy page did not say they were left out.

## What changed

- `export_site.py` flags them (`"new_release": true`) and writes `accuracy.json` `new_releases`: their 3-day hit rate over
  the last 30 and last 7 scored dates, and for the 95% range (walk-forward, with the established factors that serve them).
  All price groups are pooled, because the single groups are thin.
- The item page shows a caution and that record in place of the price-group line.
- The accuracy page says new releases are not in the table and gives the same figures. The tables are unchanged.

On data commit 906fd10 (scored dates 11-27..12-26):

| | last 30 dates | last 7 | 95% range |
|---|---|---|---|
| new releases, h=3 | 61.2% | 52.0% | 78.7% |

The figures update nightly. The caution stays whatever they are, because it states how the range is made: it was tuned on
older items. Whether new releases get their own width is a separate test
(`docs/research/2026-12-30-new-release-width-preregistration.md`).
