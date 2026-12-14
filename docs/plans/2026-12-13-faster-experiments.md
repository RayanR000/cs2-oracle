# Faster training and experiments (design + plan)

Status: Phase 0 done (`docs/research/2026-12-13-experiment-timings.md`); plan re-scoped below. Nothing else built. 2026-12-13.

## Intent
Cut the time from "idea" to "verdict" for model training and experiments (quantile-width, tier-coverage, BC-ACI, centre tests). Accuracy levers are not in scope; the open ones (interval width, h=3 last-price centre) stay governed by their preregs. Speedups must not change any frozen instrument's output.

## Non-goals / anti-goals
- No change to frozen artifacts, preregistered bars or read windows. A speedup that changes a number is a failure even if faster.
- No Postgres/Supabase, no new infra, no subagent fan-out.
- Does not shorten the 20-date outcome wait of a prereg read (cannot be sped up).

## Approaches (user chose all three, in this order)
1. Experiment harness: cached panel + one runner (lowest risk, biggest win).
2. Profile and optimise hot paths, gated on bit-identical outputs.
3. Offload heavy fits to the RTX 4060 laptop (CUDA).

## Known suspects (from reading code, not yet timed)
- `quantile_width_read.load_frame` builds a DataFrame from Python row objects (`[tuple(getattr(r,c)...) for r in rows]`); should be Arrow/DuckDB -> pandas direct.
- `prepare()` uses `groupby.transform(lambda s: s.rolling(...))` per horizon and a Python `.map` per row for date exclusion and tiers; vectorise.
- Every script re-reads partitions and re-derives the same panel; every read needs a sparse clone and a patched `OPS_DIR` (local data repo is stale).
- NN arm pins `torch.set_num_threads(1)` for a reproducible freeze hash; LightGBM + torch in one process deadlocks on macOS. Keep that for frozen arms; exploratory arms may use more threads.
- `forecaster.py` (10.3k lines) already has CUDA LightGBM hooks (`_gpu_available`), so GPU work belongs on the 4060 machine, not the Mac.

## Plan

### Phase 0: baseline (no code changes)
1. Time `load_frame`, `prepare`, `_fit_quantiles`, `quantile_width_nn` fit, and the end-to-end h=3 read on a fresh sparse clone. Record in `docs/research/2026-12-13-experiment-timings.md`.
2. cProfile the nightly forecast (`forecast_prices`) once; list top 10 cumulative.
Gate: a table of seconds per stage. Decides how hard phases 2-3 are worth pushing.

### Phase 1: experiment harness (PR 1)
1. `backend/experiments/panel.py`: builds the outcomes+forecast panel via DuckDB straight to a DataFrame, writes `panel-<datahash>.parquet` (hash = max(resolved_at) + row count). Cache in the data repo under `ops/derived/`, refreshed by the nightly Backtest Accuracy step so it is never stale.
2. `backend/experiments/run.py`: `python -m experiments.run <name> --horizon H` loads the cached panel, auto-fetches a sparse data clone if needed (replaces manual `OPS_DIR` patching), runs folds/horizons in parallel (process pool, one OMP thread each).
3. Port `quantile_width_read` / `tier_coverage_read` / `bc_aci_read` to read the panel via the new loader. Gate: outputs byte-identical to the current scripts on the same data (harness like the Phase 4 gates).
Target: panel load from minutes to seconds; a full h=3 read in a single short command.

### Phase 2: hot-path optimisation (PR 2..n, only for stages Phase 0 shows dominate)
1. Vectorise `prepare()` (rolling via groupby.rolling/numba or DuckDB window functions; tier/date maps via lookup).
2. Profile-driven fixes in `forecaster.py` and `backtest/scoring.py`; each PR carries a main-vs-branch identical-output gate on a real snapshot.
3. Replace pandas with Polars/DuckDB only where the profile justifies it.
Target: >=3x on the stages that dominate; stop when remaining stages are under ~10% each.

### Phase 3: GPU offload (PR n+1)
1. Document and script the 4060 laptop path: `scripts/remote_fit.sh` (rsync panel parquet + code at a pinned commit, run fit with `device=cuda`, pull artifact + sha back).
2. NN arm: batch/seed sweeps and the exploratory arms on CUDA; frozen arms stay single-thread CPU so hashes reproduce, with a CPU-vs-GPU determinism check before any frozen artifact is GPU-trained (probably never).
3. LightGBM CUDA only if the profile shows tree fitting dominates (small tabular data often is faster on CPU).
Gate: measured speedup per fit, else drop the phase.

## Order and stop rule
Phase 0 -> 1 -> re-measure -> 2 where it pays -> 3 only if fits still dominate. Cap self-iteration at ~2 rounds per phase.

## Open for the builder
- Cache location/format details (data repo vs local only) are my call: data repo, so CI and laptop share it.
- Whether Phase 3 pays depends on Phase 0 numbers.

## Re-scope after Phase 0 (measured)
- The experiment read scripts take ~7 s end to end; `load_frame`/`prepare` cost ~1 s. Phase 1 as written (cached panel) and the `prepare()` vectorisation in Phase 2 are NOT worth it. Keep only the small part that pays: a `scripts/fetch_ops.sh` that makes the sparse data clone in one command (removes the stale-clone friction).
- The slow thing is the weekly retrain: 770 s with cached HPs, 38% conformal CV, 31% ranking head, 14% q50 ensemble. A cold Optuna search is on top.
- New Phase 2 targets, in order: (a) ranking head, 239 s: the ranking arm is refuted for centre accuracy, so check whether it still feeds anything served; if not, drop or make it opt-in (needs a retrain-in-same-PR check per the feature-flag rule); (b) conformal CV, 294 s: 8 folds run serially, parallelise folds and/or cut repeated feature builds; (c) q50 ensemble, 109 s: LightGBM threads/GPU; (d) Optuna cold search time.
- Phase 3 (4060 GPU) now means: LightGBM CUDA for q50/CV and the NN arm. Measure one horizon first; the forecaster already has `_gpu_available()`.
- Every change gated on identical served outputs vs main (predict() gate harness style).
