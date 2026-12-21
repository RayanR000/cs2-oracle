# Drop 2-source ask groups with >3x price disagreement (2026-12-21)

## What changed
- Added `TWO_SOURCE_MAX_RATIO = 3.0` in `backend/models/forecaster.py`.
- Both `_apply_multi_source_voting` (pandas reference) and `_multi_source_voting_sql` (DuckDB path) now drop 2-row ask groups where `min > 0` and `max > 3.0 * min`, rather than averaging them into a midpoint.
- Bumped `VOTED_CACHE_VERSION` from `12` to `13` so stale voted caches are not reused.
- Added parity and boundary tests in `backend/tests/test_sql_voting.py`.

## Why
The post-#185 `h=3` coverage check (2026-12-20) surfaced `Souvenir AK-47 | AUTOEXEC (Factory New)` jumping from `$1,041.67` to `$50,520.83` (`+4,750%`) on `2026-12-16 -> 2026-12-19`. Raw archive rows showed `aggregator_buff163` and `aggregator_csgotrader` dropped out on `2026-12-16`, leaving only `aggregator_youpin ($1,041.67)` and a placeholder `aggregator_csfloat ($99,999.99)` ask. With `<3` rows, voting skipped the 2-sigma outlier mask and took the plain midpoint.

Raw archive prices are untouched; the guard runs at voting time only.

## Measured impact (Dec 2026 archive, read-only check)
- Drops **1,842 of 821,111** item-day groups (`0.22%`, across `335` items).
- Does **not** address the separate real multi-venue surges in `item_id >= 61000` skins (e.g. `M4A1-S | Fatal Glitch (FN)`, `AK-47 | AUTOEXEC (FT)`), or the single-to-multi-source composition jumps where a venue joins on a later date.

## Verification
- `tests/test_sql_voting.py`, `test_bid_source_voting.py`, `test_conditional_sync_voting.py`, `test_steam_spot_source.py`, `test_trailing_window_sources.py`, `test_n_ask_sources.py`, `test_backtest_resolution.py`: 84 passed.
- `ruff check models/forecaster.py tests/test_sql_voting.py`: all checks passed.
