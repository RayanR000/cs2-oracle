# CS2 Oracle

Daily pipeline pulls 7 markets' prices from the csgotrader.app dumps, archives them to
Parquet, and forecasts with LightGBM — one q50 model per horizon
plus a binary exceedance head, with the served band scaled by a per-item climatology and
calibrated by *signed* split conformal (asymmetric `(q_lo, q_hi)`, live 2026-08-19/20).

**This is a RANGE (interval) forecaster, not a directional predictor.** The deliverable is a
calibrated price range per item per horizon. Directional accuracy is **not** a shippable product
claim: once the market-wide factor is removed there is no idiosyncratic per-item signal in the
features, and the binding constraint is the ~14–70 *independent* market episodes the 2026 serving
regime contains — not model capacity. Every relative/cross-sectional arm tried so far is
CV-positive and serving-negative. Don't propose another **sigma**-shaped band-width scale either;
four denominators were measured and only the featureless climatology won (shipped 2026-08-20) —
the modelled-sigma family is the dead end, not band width as such. See
`docs/changelog/2026-08-15-cs2-oracle-is-a-range-forecaster.md`, and invariant 4 in
`backend/AGENTS.md` (DA is never quotable alone).

**The frontend is a static site in `site/`** (Vite + React), rebuilt nightly by `site.yml` after
Backtest Accuracy from JSON that `backend/scripts/export_site.py` writes, and served on GitHub
Pages (`docs/changelog/2026-12-16-public-site.md`). It shows ranges, a 3-day
stability rating (`docs/changelog/2027-01-01-stability-rating.md`) and the measured record of both, never a direction. **There is no API** since Phase 4 PR 5 (`docs/changelog/2026-11-22-api-retired.md`).

- `backend/` — ML in `models/forecaster.py`,
  batch jobs in `scripts/`. See `backend/AGENTS.md`.
- `price-archive/` — gitignored **plain local directory**, not a symlink and not a
  checkout. Editing it changes nothing in production: the durable archive is the separate
  `RayanR000/cs2-oracle-data` repo, which only CI writes (orphan commit + force-push in
  `aggregator-update.yml`). The local copy also runs *behind* it. Nothing written there is
  committed by this repo.
- `docs/` — `architecture/`, dated decision records in `changelog/`, `references/`,
  `research/` (incl. the preregistrations for open reads), design docs in `specs/`, execution checklists
  in `plans/`, plus `PORTFOLIO.md`, `product.md`, `operations.md` and
  `experiment_log.csv`. Indexed in `docs/README.md`. New specs and plans go in
  `docs/specs/` and `docs/plans/`, not a tool-named subdirectory.
- `.claude/rules/` — backend subsystem detail, scoped by path so it loads only when you touch
  the matching files. Indexed in `backend/AGENTS.md`.
- `.github/workflows/` — daily chain: Aggregator → Price Forecast → Backtest Accuracy, each
  chained off the previous run's success. The Aggregator's 18:17 UTC cron
  waits in its `guard` job until 23:00 (GitHub starts crons hours late); a 23:17 cron is the
  backup and cancels itself if the night is already covered.

## Commands

Backend, from `backend/`, through the venv (`venv/bin/python`, Python 3.13 locally / 3.11 in CI):

- `venv/bin/python -m pytest tests/test_<name>.py -q` — targeted run.
- `scripts/smoke_retrain.sh` — 30-100 s one-horizon screening retrain into a scratch model dir (`HORIZONS=7` to pick). For comparing a change against a control run through the same script only; its q_hat, coverage and skill verdicts are not quotable.
- `venv/bin/python -m pytest tests/ -q` — full suite (201 modules, ~2,280 tests collected as of 2026-12-09). It used to take
  ~45s and to hit **production** on the way: `tests/test_price_history.py` had no test
  functions at all, just module-level code that opened a prod session and made five live
  Steam calls with `time.sleep(10)` between them. Deleted 2026-08-10, along with
  `scripts/test_social_signal.py`, which was why a bare `pytest -q` used to abort.

## Gotchas

- **There is no production database.** Postgres/Supabase was retired in Phase 4
  (`docs/changelog/2026-11-22-engine-deleted.md`): state lives in the Parquet partitions
  of the data repo, read through `db/ops_store.py` and written through `db/ops_partitions.py`.
  `database.py` is gone; tests seed and read the partitions through `tests/_rows.py`. A script that needs
  `SessionLocal`, `DATABASE_URL` or an Alembic revision is stale.
- **`--predict-only` does not retrain.** It used to: `check_concept_drift` ran against a
  hardcoded 60% floor above the model's measured 46.7–50.8% DA, so drift fired every run
  and cost a measured 465s of the 835s daily step. Drift is now reported only. Set
  `ALLOW_DRIFT_RETRAIN=1`, or dispatch `price-forecast.yml` with `mode=full`, to retrain.
- **A task that returns no count fields defeats the zero-row guard.** `scripts/run_task.py`
  fails a run when a task reports row counts and every one is zero — that is the only
  thing standing between a dead collector and a green badge. Two collectors hid behind an
  earlier guard that keyed on a single field. New tasks must return their counts.

## Workflow Rules

1. Backend changes: run the relevant `pytest` files.
2. Non-trivial decisions get a dated note in `docs/changelog/`.
3. Shipped/refuted/void arms get a row in `docs/experiment_log.csv` (verdict + link) — the "has this been tried" log; `test_experiment_log.py` enforces the schema.
4. `docs/product.md` describes the deleted frontend. It is kept as rebuild input only —
   do not treat it as a spec for anything that currently runs.
