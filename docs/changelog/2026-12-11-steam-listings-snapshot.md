# Nightly Steam sell-listing snapshot (collector only, nothing reads it)

**Date:** 2026-12-11
**Change:** `collectors/steam_listings.py` + `scripts/run_steam_listings.py` + a third background job in the Aggregator's parallel collection step (`continue-on-error`, so a dead feed cannot stop the forecast chain). 18 tests in `backend/tests/test_steam_listings.py`.
**No model, band or serving change.**

## Why

Every supply feed the pipeline collects (`supply_depth.py`: Skinport, lis-skins, waxpeer, market.csgo) is a *third-party* market; none is Steam, the market the forecasts are about. Steam's own order book (`itemordershistogram`) answered 404 to a keyless request on 2026-12-10 and automating the market breaks Steam's rules, so it is not used. TastyRock's public prices endpoint (`https://tastyrock.com/api/public/prices/730`, no key) returns Steam's active sell-listing count (`volume`) and lowest ask for the whole catalogue in one call: 37,677 payload entries, 27,793 parsed items in 0.35 s on 2026-12-10.

## What it is not

- **Asks only.** No bids, no depth.
- **Forward-only.** The series starts the first night it runs; there is no backfill, so no test is possible for months.
- **Unofficial.** A third-party shop's feed with a "partnership" notice and no stated terms or rate limit; one request per day. Absent items have no active listings (not a zero row). A frozen feed (newest item update older than two days) and a schema change (under half the entries parse, or no `volume`) fail the run rather than record bad rows.

## Not claimed

Supply from the four other markets showed no link to forward returns (2026-08-07..09-18, ~23 dates: depth/inflow/age rank IC about 0; the cross-market ask gap had rank IC +0.25 but made out-of-sample dollar error worse). Nothing here says Steam listing counts will do better; this only starts the clock so a later test has more than a few weeks of data.
