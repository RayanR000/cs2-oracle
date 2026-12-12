---
paths:
  - "backend/db/**"
  - "backend/collectors/**"
  - "backend/scripts/{append_to_parquet,normalize_price_schema}.py"
---

# Reading and writing the price archive

- **Read prices through `db/archive.py::prices_relation`, never a raw glob.** A plain
  `SELECT * FROM read_parquet('prices-*.parquet')` used to return **four** columns and no
  error — DuckDB narrows a multi-file read to the first file's schema and
  `prices-2013.parquet` predates `source`, so `source`/`min_price`/`max_price` silently
  vanished. `scripts/normalize_price_schema.py` gave every file one schema
  (`item_slug, day, source, mean_price, volume, ingested_at`, `day` as `DATE`), but the
  reader still projects an explicit column list and NULLs what is absent, so it works against
  an unmigrated archive too. `source IS NULL` still selects the pre-2026 series — the
  migration materialised a typed NULL rather than stamping a label, because
  `init_local_db.py` derives `is_backfilled` from that equivalence. A materialised column is
  NULLed to `COLUMN_TYPES[c]`, not to VARCHAR: that shortcut was only ever right while
  `source` was the one column that could be missing.
- **`ingested_at` is arrival; `day` is what the row describes.** Added 2026-08-08 and
  **NULL for every row written before it** — the archive had no arrival timestamp anywhere
  and one cannot be reconstructed backwards. A NULL means "arrival unknown" and must never be
  read as "arrived on `day`", which is exactly what 13 years of backfilled rows would falsely
  claim. `append_to_parquet.py` stamps the run's wall clock, not `--date`, so re-exporting an
  old day records an old `day` with a present-day arrival — the truth. **First-arrival
  preservation is a property of that one writer, not of the archive.** `append_to_parquet.py`
  keeps the first arrival explicitly: its DuckDB merge stamps each incoming row with
  `least(new, min(existing))` on `ingested_at` (its own `_append_parquet`; a pandas `groupby` `min`
  until 2026-10-09), so a corrected price does not date the whole month forward.
  **`db/parquet.py::append_monthly` does NOT** — `_append_parquet` selects `_new`
  unconditionally and keeps an existing row only `WHERE NOT EXISTS` a match (`:250-262`), so a
  re-append takes the *new* row's `ingested_at`. Every caller of `append_monthly` that cares
  about arrival has to restore it itself; the since-deleted `collectors/price_history_import.py` did. Corrected
  2026-08-09 — this rule previously stated first-arrival as archive-wide, and one importer was
  written against that claim before it was measured. **The migration HAS since run** (this rule
  previously said it had not): verified 2026-08-21, every stored price file — working copy and
  the `cs2-oracle-data` checkout alike — carries the normalised six columns
  (`item_slug, day, source, mean_price, volume, ingested_at`, `day` as `DATE`), and
  `median_price` / `min_price` / `max_price` are gone from disk entirely. The **column** is
  therefore present everywhere; the **value** is NULL on all but ~723K of 22.2M rows, which is
  the point above, not a failed migration.
- **The forecast record is dual-written to monthly partitions since 2026-10-12** —
  `ops/{item_forecasts,forecast_outcomes,forecast_candidates,forecast_candidate_outcomes}/YYYY-MM.parquet`
  and `ops/items.parquet`. `db/ops_partitions.py` is their only writer. Until Phase 4 every DB
  writer called it after its Postgres commit with rows read back from Postgres; since Phase 4
  (`changelog/2026-11-22-backtest-off-postgres.md` for the backtest) the partitions are the only
  store and new rows take ids from `READ_ONLY_ID_BASE` via `assign_ids`. Closed months
  (calendar end + 43 days) are refused without `allow_closed`. Since Phase 2 PR 1
  (`changelog/2026-10-30-backtest-reads-ops-partitions.md`) the backtest reads them through
  `db/ops_store.py` (views named like the Postgres tables, `pg_deleted` hidden, a table with no
  files raises); the read-twice comparisons against Postgres were deleted in Phase 4. Since PR 4
  (`changelog/2026-10-30-feedback-and-blend-read-ops-partitions.md`) so do the served-coverage
  feedback panel, the prior-day blend and the tier bias fit, and since PR 2
  (`changelog/2026-10-30-candidate-resolution-reads-ops-partitions.md`) candidate resolution,
  which also writes the partitions directly. Since Phase 4 every reader uses the partitions and
  there is no Postgres at all (`changelog/2026-11-22-engine-deleted.md`); the parity check and
  `ops-sync.yml` that compared and repaired the two stores were deleted in Phase 4 PR 3
  (`changelog/2026-11-22-parity-and-sync-deleted.md`). Tests get a temp `OPS_DIR` from
  conftest's `_hermetic_ops_dir`. `changelog/2026-10-12-ops-dual-write.md`.
- **Operational state lives in `price-archive/ops/` in the data repo**: the monthly partitions
  above plus single files such as `prediction_accuracy.parquet`. There is no API and no DB
  fallback (`changelog/2026-11-22-api-retired.md`). See `db/parquet.py` and `db/ops_store.py`.
- ⚠️ **NEITHER copy of the single file `ops/forecast_outcomes.parquet` is the full scored
  panel, and the LOCAL one is biased. Never read it for a panel figure: read the monthly
  partitions through `db/ops_store.py`** (as of 2026-10-30 the single file was 60,737 rows short
  of them). History, measured 2026-08-12 across all three stores while Postgres still existed:
  - **Postgres: 121,699 rows / 12 forecast dates** — the only complete source.
  - **Durable (`RayanR000/cs2-oracle-data`, CI-written): fresh but SHALLOW.** 70,409 rows / 10
    dates, `max resolved_at` matching Postgres to the second, and every cell **complete** —
    07-19 h=14 is 1,052 rows there. But it holds **no 2025-12-01 and no 2026-07-17 at all**,
    so a history question cannot be answered from it. **The publish leg works** — do not go
    looking for a dead one.
  - **Local working copy: deep but STALE, and its gaps are SELECTED.** 114,489 rows / 13 dates,
    `max resolved_at` a day behind, **missing 8,405 of 23,073 ≥$1 rows (36%)** across 11 of 22
    (date, horizon) cells, with 07-31 h=7 and 08-04 h=7 absent outright.
  The local file's bias is the trap. It went stale after **2026-08-02 23:12:46**, and then a
  verdict-refresh run against prod on 2026-08-11 21:10 wrote rows back into it —
  `_flush_verdict_refresh` (`scripts/backtest_accuracy.py`) writes **only rows whose stored
  verdict differed from the re-derived one**, so each deficient cell's survivors are
  **selected on "the verdict changed"** and their rates are not the population's. 07-19 h=14
  reads DA 29.6% / down-rate 65.2% on those 115 rows against **39.4% / 51.1%** on the true
  1,052. **Diagnose before trusting:** if ~100% of a cell's rows have
  `evaluated_at > resolved_at`, sharing one timestamp, it is a verdict-changed subsample —
  the durable file sits at 0.1% by that test, the local deficient cells at 100%. A CI run's
  `prediction_accuracy` is also sound; it reproduced the panel exactly across runs
  `31548564675` / `31557070748`. The local file additionally still carries the 21,737
  NULL-`base_price` 2025-12-01 rows purged from prod — inert only because the ≥$1 filter drops
  them. This cost nine published figures; see
  `docs/changelog/2026-08-11-the-da-gap-is-the-market-direction-of-five-dates.md`.
- **The ops mirror carries `item_slug`; the DB table does not.** Prices key on the slug
  and ops keys on the Postgres surrogate `item_id`, so the archive could not be joined to
  itself without Supabase. `item_forecasts` and `forecast_outcomes` denormalise the slug
  onto the **Parquet side only** (`_with_item_slug` in `scripts/backtest_accuracy.py`) —
  `to_write` goes to `bulk_insert_mappings`, which errors on an unmapped key. **Every
  mirror writer must supply the column**: `append_table` dedups on the key and replaces
  the whole row, so an omission blanks the slug on everything it touches. That includes
  `_refresh_verdict_columns`, which is why it reads the id→slug map too.
- **Never hand raw dicts to `append_table`.** `db/parquet.py::_jsonify_nested` serialises
  dict/list columns before they reach DuckDB, because DuckDB infers a nested column's SQL
  type *from the batch's contents* — the same code produced `STRUCT`, `MAP(VARCHAR, DOUBLE)`
  and `VARCHAR` for `prediction_accuracy.metrics` on different days, and the frozen on-disk
  struct rejected all but one. Writes go through the serialiser; on the **read** side, run
  `DESCRIBE` rather than assuming a type, because files predating the serialiser still hold
  real Parquet structs. See `tests/test_parquet_nested_columns.py`.
