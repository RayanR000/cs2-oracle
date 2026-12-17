# Accuracy page: each column shows its own scored dates, plus a context note

**Date:** 2026-12-17. No change to any number the site shows.

`accuracy.json` gains `windows` (start and end of the scored dates behind each horizon's column). The accuracy
page shows them under the table, because the columns do not cover the same weeks: a longer horizon is scored
later, so on 2026-12-13 the 3-day column covered Nov 14 - Dec 13 and the 30-day column Oct 18 - Nov 16.

The page also says that hit rates fall when the whole market gets more volatile at once, that the nightly refit
lags by about a week, and that the per-price-group correction (#185) went live on 16 Dec 2026. The hit rates,
the 80% target line, the weekly series and its bad weeks are unchanged.
