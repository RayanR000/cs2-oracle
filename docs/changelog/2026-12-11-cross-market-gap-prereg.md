# Cross-market ask gap: preregistered and frozen, reads ~2026-12-30 (h=7) and ~2027-01-06 (h=14)

**Date:** 2026-12-11
**Prereg:** `docs/research/2026-12-11-cross-market-gap-preregistration.md`
**Artifact:** `docs/research/artifacts/cross-market-gap-2026-12-11/config.json`, SHA256 `b4d91aa3bcdf6484e524503636a4456673a1ec4db10adeecb464b96c8207cbe7`. beta = 0.1705 (h=7, 80,055 rows) and 0.1952 (h=14, 80,871 rows). A second freeze reproduced the hash.

## Why

The nightly supply collectors (market.csgo, waxpeer, lis-skins, Skinport) have 116+ days of asks. The median ask on the three non-voting markets, relative to our base price, ranks forward returns with IC about +0.28 at h=7 and shifts the served mid to a 2-4% lower error in a three-cut walk-forward. It overturns the 2026-12-10 note (Skinport only, ~23 dates). Exploratory, one regime, so it is preregistered rather than shipped.

## What this changes

Nothing served. One frozen coefficient per horizon, one read per horizon on the first 20 forecast dates >= 2026-12-04; four bars (relative-error ratio <= 0.985 with the upper bound < 1, dollar ratio < 1, 13 of 20 date wins, placebo >= 1). `cross_market_gap_read.py --read` refuses before 20 dates exist.
