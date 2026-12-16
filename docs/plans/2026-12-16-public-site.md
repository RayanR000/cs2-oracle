# Public Site Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A public static site with item search, an item page showing today's price range at 3/7/14/30 days, and an honest accuracy page, rebuilt nightly.

**Architecture:** A Python export script reads the ops partitions and writes JSON. A Vite + React + TypeScript app in `site/` reads that JSON. A separate GitHub workflow runs after each successful Backtest Accuracy run: it exports, builds, and deploys to GitHub Pages. A failed site run never touches the nightly chain, and the last deploy stays up.

**Tech Stack:** Python 3.11 (CI) / 3.13 (local), DuckDB via `db/ops_store.py`, pytest. Node 24, Vite, React 18, TypeScript, react-router-dom (HashRouter), recharts, vitest.

**Spec:** `docs/specs/2026-12-16-public-site-design.md`

## Global Constraints

- Only items with `current_price >= 1` (price tier >= 1) are exported or shown.
- Never show an up/down call, a direction, the `direction`/`confidence` columns, or a directional hit rate.
- Ranges show low and high only. No mid point and no "predicted price".
- Accuracy is the dollar-basis hit rate, `predicted_price_low <= actual_price <= predicted_price_high`, on scored `forecast_outcomes` rows (`current_price >= 1`, established items, `excluded_forecast_date(fd) is None`), by tier and horizon, over the last 30 scored forecast dates. Bad weeks are shown, never smoothed out.
- Every page shows "as of <forecast_date>". Nothing implies live prices.
- Price tiers use `backtest.scoring.price_tier`. Labels: 1 = "$1–5", 2 = "$5–20", 3 = "$20–100", 4 = "$100–1,000", 5 = "$1,000+".
- File names and URLs use the numeric `items.id`, never the slug (slugs contain `|`, `★`, `™`, `/`).

## Review Focus

1. **A horizon is missing for an item** (h=30 not served, or a row absent). The item page shows "no forecast" for that row, not a crash or $NaN. Test in Task 3.
2. **The export finds no forecasts, or partitions are missing.** The script exits non-zero and writes nothing, so the deploy step is skipped and the old site stays. Test in Task 1.
3. **A tier or horizon has too few scored rows** (fewer than 200 over the window). It shows "not enough data yet", never 0% or NaN. Test in Task 1 (`null` emitted) and Task 3 (rendered).
4. **Search input with special characters or case** ("stattrak ak redline", "★ karambit", "|"). Matching is case-insensitive, ignores `™★|()`, and matches all words in any order. Test in Task 2.
5. **Stale data** (the nightly chain broke). If `forecast_date` is more than 2 days before the browser's today, a banner reads "Data is N days old". Test in Task 2.

---

### Task 1: Export script

**Files:**
- Create: `backend/scripts/export_site.py`
- Test: `backend/tests/test_export_site.py`

**Interfaces:**
- Produces:
  - `build_items(read) -> tuple[date, list[dict]]`. Latest `forecast_date` in `item_forecasts`. Per served item with `current_price >= 1`: `{"id": int, "name": str, "tier": int, "current_price": float, "ranges": {"3": {"low": float, "high": float}, ...}}`. Horizons with no row are absent from `ranges`. Sorted by name.
  - `build_accuracy(read, window_dates: int = 30, min_rows: int = 200) -> dict`, shaped `{"window_dates": 30, "by_tier": {"3": {"1": 0.76 | None, ...}, ...}, "weekly": [{"week": "2026-12-07", "horizon": 3, "hit_rate": 0.74}, ...]}`. A cell under `min_rows` is `None`. `weekly` holds every ISO week (Monday date) with at least `min_rows` rows, across all tiers >= 1.
  - `write_site_data(out_dir: Path, read) -> dict[str, int]`. Writes `meta.json` (`{"forecast_date": "YYYY-MM-DD", "generated_at": ISO, "n_items": int}`), `items.json` (`[{"id", "name", "tier", "current_price"}]`), `item/<id>.json` (the full item dict plus `"forecast_date"`) and `accuracy.json`. It writes into a temp dir, then renames over `out_dir`, so a failure leaves nothing partial. Raises `RuntimeError("no forecasts")` when `build_items` returns no items. Returns counts `{"items": n, "accuracy_cells": k}`.
  - CLI: `python -m scripts.export_site --out ../site/public/data` exits 1 on `RuntimeError`.

- [ ] **Step 1: Write the failing tests**

Seed through the `session` fixture with `tests/_rows.py` (`Item`, `ItemForecast`, `ForecastOutcome`), like `tests/test_served_recalibration_store.py`. Read with `ops_store.reader(("item_forecasts", "forecast_outcomes", "items"))`.

```python
def test_build_items_latest_date_only_and_skips_sub_dollar(session, ...):
    # item 1 $10 with forecasts on 12-15 and 12-16 (h=3,7); item 2 $0.50 on 12-16
    fd, items = export_site.build_items(read)
    assert fd == date(2026, 12, 16)
    assert [i["id"] for i in items] == [1]
    assert items[0]["ranges"] == {"3": {"low": 9.0, "high": 11.0}, "7": {"low": 8.5, "high": 11.5}}
    assert items[0]["tier"] == 2 and "mid" not in items[0]["ranges"]["3"]

def test_missing_horizon_is_absent_not_null(session, ...):
    assert "30" not in items[0]["ranges"]

def test_accuracy_hit_rate_and_thin_cell_is_none(session, ...):
    # 250 tier-2 h=3 outcomes, 200 inside [low, high]; 50 tier-3 h=3 outcomes
    acc = export_site.build_accuracy(read)
    assert acc["by_tier"]["3"]["2"] == pytest.approx(0.8)
    assert acc["by_tier"]["3"]["3"] is None

def test_accuracy_uses_only_last_window_dates(session, ...):
    # 31 dates; the oldest date is all misses -> excluded with window_dates=30
    assert export_site.build_accuracy(read, min_rows=1)["by_tier"]["3"]["2"] == 1.0

def test_write_site_data_refuses_empty_and_leaves_old_output(tmp_path, session):
    out = tmp_path / "data"; out.mkdir(); (out / "keep.txt").write_text("old")
    with pytest.raises(RuntimeError, match="no forecasts"):
        export_site.write_site_data(out, read)
    assert (out / "keep.txt").read_text() == "old"

def test_write_site_data_files(tmp_path, session, ...):
    counts = export_site.write_site_data(tmp_path / "data", read)
    assert counts["items"] == 1
    meta = json.loads((tmp_path / "data/meta.json").read_text())
    assert meta["forecast_date"] == "2026-12-16" and meta["n_items"] == 1
    assert json.loads((tmp_path / "data/item/1.json").read_text())["forecast_date"] == "2026-12-16"
    assert "direction" not in (tmp_path / "data/item/1.json").read_text()
```

- [ ] **Step 2: Run it to make sure it fails**

Run: `venv/bin/python -m pytest tests/test_export_site.py -q` (from `backend/`)
Expected: FAIL, `ModuleNotFoundError: scripts.export_site`

- [ ] **Step 3: Implement `build_items`, `build_accuracy`, `write_site_data` and `main` in `backend/scripts/export_site.py`**

Restrict items to `serve_universe.served_items(forecast_date)` ids. The accuracy SQL joins `items` with `serve_universe.established_sql('i')`, like `served_recalibration._load_tier_panel`. Group in pandas. Use `shutil.rmtree` and `os.replace` for the swap.

- [ ] **Step 4: Run the tests and make sure they pass**

Run: `venv/bin/python -m pytest tests/test_export_site.py -q && venv/bin/ruff check scripts/export_site.py tests/test_export_site.py`
Expected: all pass, no lint errors

- [ ] **Step 5: Run it on real data**

Point it at a sparse clone of `cs2-oracle-data`: patch `db.parquet.OPS_DIR`, or symlink `price-archive` as the workflows do. Run it with `--out /tmp/site-data`. Expected: about 900+ items, `meta.json` dated within 2 days, and `accuracy.json` cells between 0.4 and 1.0.

- [ ] **Step 6: Commit**

```bash
git add backend/scripts/export_site.py backend/tests/test_export_site.py
git commit -m "Export the forecast record and accuracy as JSON for the public site"
```

### Task 2: Site scaffold, data loading, search, staleness

**Files:**
- Create: `site/package.json`, `site/vite.config.ts` (`base: "./"`), `site/tsconfig.json`, `site/index.html`, `site/src/main.tsx`, `site/src/App.tsx` (HashRouter, routes `/`, `/item/:id`, `/accuracy`), `site/src/data.ts`, `site/src/search.ts`, `site/src/pages/Home.tsx`, `site/src/components/StaleBanner.tsx`
- Create: `site/.gitignore` (`node_modules`, `dist`, `public/data`)
- Test: `site/src/search.test.ts`, `site/src/data.test.ts`

**Interfaces:**
- Consumes: the JSON shapes from Task 1.
- Produces:
  - `types`: `Meta`, `ItemSummary {id:number; name:string; tier:number; current_price:number}`, `ItemDetail extends ItemSummary {forecast_date:string; ranges: Record<string,{low:number;high:number}>}`, `Accuracy` (per Task 1).
  - `loadMeta(): Promise<Meta>`, `loadItems(): Promise<ItemSummary[]>`, `loadItem(id:number): Promise<ItemDetail>`, `loadAccuracy(): Promise<Accuracy>`. Each fetches `./data/...`.
  - `normalize(s: string): string`, `searchItems(items: ItemSummary[], query: string, limit = 20): ItemSummary[]`
  - `staleDays(forecastDate: string, today: Date): number`
  - `TIER_LABEL: Record<number,string>` and `formatUsd(n:number): string` (`$14.20`, `$1,240.00`)

- [ ] **Step 1: Scaffold**

`npm create vite@latest site -- --template react-ts`, then `npm i react-router-dom recharts` and `npm i -D vitest`. Add `"test": "vitest run"` to the scripts.

- [ ] **Step 2: Write the failing tests**

```ts
test("search is case-insensitive, ignores ™★|() and matches words in any order", () => {
  const items = [{id:1,name:"StatTrak™ AK-47 | Redline (Field-Tested)",tier:2,current_price:14.2},
                 {id:2,name:"★ Karambit | Fade (Factory New)",tier:5,current_price:1500},
                 {id:3,name:"AK-47 | Slate (Minimal Wear)",tier:1,current_price:3.1}];
  expect(searchItems(items,"stattrak ak redline").map(i=>i.id)).toEqual([1]);
  expect(searchItems(items,"redline stattrak").map(i=>i.id)).toEqual([1]);
  expect(searchItems(items,"★ karambit").map(i=>i.id)).toEqual([2]);
  expect(searchItems(items,"ak-47").map(i=>i.id).sort()).toEqual([1,3]);
  expect(searchItems(items,"|")).toEqual([]);
  expect(searchItems(items,"   ")).toEqual([]);
});
test("staleDays", () => {
  expect(staleDays("2026-12-16", new Date("2026-12-17T10:00:00"))).toBe(1);
  expect(staleDays("2026-12-12", new Date("2026-12-17T10:00:00"))).toBe(5);
});
test("formatUsd", () => { expect(formatUsd(1240)).toBe("$1,240.00"); expect(formatUsd(14.2)).toBe("$14.20"); });
```

- [ ] **Step 3: Run them to make sure they fail**

Run: `cd site && npm test`
Expected: FAIL, functions not exported

- [ ] **Step 4: Implement `data.ts`, `search.ts`, `StaleBanner`, `Home`**

`StaleBanner` renders "Data is N days old" when `staleDays > 2`, and nothing otherwise. `Home` has a search box, a results list linking to `#/item/<id>` with each result's name, tier label and price, the "as of" date, and a card linking to the accuracy page.

- [ ] **Step 5: Run the tests and a build**

Run: `npm test && npm run build`
Expected: tests pass; `dist/` is built

- [ ] **Step 6: Commit**

```bash
git add site
git commit -m "Scaffold the public site: data loading, search, staleness banner"
```

### Task 3: Item page and accuracy page

**Files:**
- Create: `site/src/pages/Item.tsx`, `site/src/pages/AccuracyPage.tsx`, `site/src/rows.ts`
- Test: `site/src/rows.test.ts`

**Interfaces:**
- Consumes: `loadItem`, `loadAccuracy`, `TIER_LABEL` and `formatUsd` from Task 2.
- Produces:
  - `rangeRows(item: ItemDetail): {horizon:number; label:string; low:string|null; high:string|null}[]`. Always 4 rows (3, 7, 14, 30 → "3 days" … "30 days"); `low`/`high` are null when the horizon is absent.
  - `accuracyLine(acc: Accuracy, tier: number, horizon: number): string`. Returns "Past 3-day ranges for $5–20 items were right 76% of the time (last 30 days; target 80%)", or "Not enough scored forecasts yet for $5–20 items" when the cell is null.

- [ ] **Step 1: Write the failing tests**

```ts
test("rangeRows always returns four rows; a missing horizon is null", () => {
  const rows = rangeRows({id:1,name:"x",tier:2,current_price:14.2,forecast_date:"2026-12-16",
    ranges:{"3":{low:13.1,high:15.4},"7":{low:12.6,high:16.1}}});
  expect(rows.map(r=>r.label)).toEqual(["3 days","7 days","14 days","30 days"]);
  expect(rows[0]).toMatchObject({low:"$13.10",high:"$15.40"});
  expect(rows[3]).toMatchObject({low:null,high:null});
});
test("accuracyLine shows the rate, or 'not enough' for a null cell", () => {
  const acc = {window_dates:30, by_tier:{"3":{"2":0.76,"3":null}}, weekly:[]};
  expect(accuracyLine(acc,2,3)).toBe("Past 3-day ranges for $5–20 items were right 76% of the time (last 30 days; target 80%)");
  expect(accuracyLine(acc,3,3)).toBe("Not enough scored forecasts yet for $20–100 items");
});
```

- [ ] **Step 2: Run them to make sure they fail**

Run: `npm test`
Expected: FAIL, `rangeRows` not defined

- [ ] **Step 3: Implement `rows.ts`, `Item`, `AccuracyPage`**

`Item` shows the name, `formatUsd(current_price)`, "as of", the 4 range rows (a null row reads "no forecast"), the `accuracyLine` for the item's tier at h=3, and one line: "A range is where the price should land 8 times in 10. It is not a buy or sell call." `AccuracyPage` has a table of tier × horizon (null shows "—") and a recharts line chart of `weekly` hit rate per horizon with a reference line at 80%. An unknown id shows "Item not found" with a link home.

- [ ] **Step 4: Run the tests and a build, then look at it**

Run: `npm test && npm run build && npx vite preview`, with Task 1's real export copied to `site/public/data`.
Expected: tests pass. Search finds an item, its page shows 4 rows, and the accuracy page charts render.

- [ ] **Step 5: Commit**

```bash
git add site/src
git commit -m "Item and accuracy pages"
```

### Task 4: Nightly deploy workflow and docs

**Files:**
- Create: `.github/workflows/site.yml`
- Create: `docs/changelog/2026-12-16-public-site.md`
- Modify: `docs/specs/2026-12-16-public-site-design.md` (Deploy line: a separate `site.yml` instead of a step in `backtest-accuracy.yml`, so a site failure cannot fail the chain)
- Modify: `README.md` (link to the site), `AGENTS.md` (replace "There is no frontend" with a pointer to `site/` and `site.yml`; the frontend rebuild is no longer pending)

**Interfaces:**
- Consumes: the `scripts.export_site` CLI (Task 1), and `npm ci && npm run build` producing `site/dist` (Tasks 2-3).

- [ ] **Step 1: Write `site.yml`**

```yaml
name: Public Site
on:
  workflow_run: { workflows: ["Backtest Accuracy"], types: [completed] }
  workflow_dispatch:
permissions: { contents: read, pages: write, id-token: write }
concurrency: { group: pages, cancel-in-progress: false }
jobs:
  build:
    if: ${{ github.event_name == 'workflow_dispatch' || github.event.workflow_run.conclusion == 'success' }}
    runs-on: ubuntu-latest
    steps:
      # checkout this repo; checkout RayanR000/cs2-oracle-data with secrets.CS2_DATA_REPO_TOKEN into archive/,
      # sparse path price-archive/ops; ln -s $PWD/archive/price-archive price-archive (as backtest-accuracy.yml does)
      # setup-python 3.11 + pip install -r backend/requirements.txt (match backtest-accuracy.yml's install step)
      # cd backend && python -m scripts.export_site --out ../site/public/data
      # setup-node 24; cd site && npm ci && npm test && npm run build
      # actions/upload-pages-artifact with path: site/dist
  deploy:
    needs: build
    runs-on: ubuntu-latest
    environment: { name: github-pages, url: "${{ steps.d.outputs.page_url }}" }
    steps: [ { id: d, uses: actions/deploy-pages@v4 } ]
```

- [ ] **Step 2: Enable Pages and run it once**

`gh api -X POST repos/RayanR000/cs2-oracle/pages -f build_type=workflow` (if this is refused, the user enables Pages under Settings → Pages → Source: GitHub Actions). After the branch merges, run `gh workflow run site.yml`.
Expected: the run is green, and `https://rayanr000.github.io/cs2-oracle/` loads with today's date.

- [ ] **Step 3: Write the changelog note and update the README, AGENTS.md and spec**

- [ ] **Step 4: Commit**

```bash
git add .github/workflows/site.yml docs README.md AGENTS.md
git commit -m "Deploy the public site nightly after Backtest Accuracy"
```
