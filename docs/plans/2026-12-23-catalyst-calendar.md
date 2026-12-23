# Catalyst Calendar Implementation Plan

> Built, validation failed, not merged: the code is on the branch `research/catalyst-calendar-code`. See `docs/changelog/2026-12-23-catalyst-calendar.md`.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Turn every Valve CS2 announcement into per-item tags `(item_slug, effective_day)`, backfilled to 2012, and validate them against historical collection jumps before anything reads them.

**Architecture:** Pure functions in `backend/collectors/catalyst_calendar.py` (dictionary, matching, selectors, timing, frames). A thin entry script reuses `scripts/ingest_steam_news.py`'s fetchers and writes two Parquet files. A read-only validation script scores the tags against price-archive collection jumps. Nightly wiring is the last task and runs only if validation passes.

**Tech Stack:** Python 3.11+, pandas, duckdb, requests (all already dependencies); pytest.

**Spec:** `docs/specs/2026-12-23-catalyst-calendar-design.md`

## Global Constraints

- Free, no API key, deterministic: same inputs give byte-identical frames (sort every output).
- Valve announcements only: news items with `feed_type == 1`.
- Rule and override files are JSON in `backend/data/` (`pyyaml` is not a dependency; spec said YAML).
- Price reads go through `db.archive.prices_relation` plus `models.item_parser.archive_universe_sql_filter()`.
- Timing: a post is effective for day `t` if `published_at < t 23:17 UTC`, else `t + 1`.
- Validation bar, fixed before running: recall ≥ 25% and p95 daily tagged share ≤ 5%.
- Jump definition: |collection median 1-day log return − market median| ≥ log(1.3), ≥ 3 items. Precision follow-up: ≥ log(1.1) within 7 days. Recall window: a tag effective on `d − 3 .. d`. Period 2016-01-01..2026-12-21.
- No rule tuning against the jump list. Group rules come from reading posts only.
- Entry script returns row counts; it exits 1 when it writes zero tags.

## Review Focus

1. **Map names in patch notes** ("Cache: fixed…", "Train", "Dust II"): must not tag the map-named collections unless the full collection name appears. Task 1 test.
2. **HTML/BBCode in post bodies** (`[p]`, `[list]`, `\[ MAPS ]`, `{STEAM_CLAN_LOC_IMAGE}`): matching must see plain text, so `[p]Gallery Case[/p]` still matches. Task 1 test.
3. **Duplicate posts:** Steam cross-posts one announcement under several gids. `fetch_news` dedupes on gid and then (day, title); events must not double-count tags. Task 4 test.
4. **Item names with prefixes** (`StatTrak™ `, `Souvenir `, `★ `) and wear suffixes. Expansion must cover all of them and never match "AK-47 | Redline" to "AK-47 | Redline Pro". Task 2 test.
5. **Posts after the archive's last day:** effective_day can exceed the price data; the validator must ignore those days, not crash. Task 5 test.

---

### Task 1: Name dictionary and text matching

**Files:**
- Create: `backend/collectors/catalyst_calendar.py`
- Create: `backend/data/catalyst_group_rules.json` (also holds `common_words` and `map_names`)
- Test: `backend/tests/test_catalyst_calendar.py`

**Interfaces:**
- Produces:
  - `@dataclass(frozen=True) class Target: target_id: str; target_type: str; name: str; forms: tuple[str, ...]; skin_names: tuple[str, ...]; crate_names: tuple[str, ...]`. `target_type` is in {"collection", "crate"}. `skin_names` are ByMykel `contains[].name` (e.g. "AK-47 | AUTOEXEC"). `crate_names` are the crate's own market names.
  - `build_targets(collections: list[dict], crates: list[dict], rules: dict) -> list[Target]`
  - `plain_text(contents: str) -> str`: strips BBCode tags `[...]`, `{STEAM_CLAN_LOC_IMAGE}/…` tokens and backslashes; collapses whitespace.
  - `@dataclass(frozen=True) class Match: target_id: str; target_type: str; match_kind: str; matched_text: str`
  - `match_names(text: str, targets: list[Target]) -> list[Match]`: `match_kind="name"`, whole-word, case-insensitive, one Match per target (first form found), sorted by target_id.
  - `load_rules(path: Path | None = None) -> dict`: default `backend/data/catalyst_group_rules.json`.

- [ ] **Step 1: Write the failing tests**

```python
def test_forms_drop_the_and_suffix():
    t = build_targets([{"id": "collection-set-arabesque", "name": "The Arabesque Collection", "contains": [], "release_date": "2026-07-08", "crates": []}], [], RULES)
    assert set(t[0].forms) == {"the arabesque collection", "arabesque collection", "arabesque"}

def test_map_named_collection_needs_full_name():
    targets = build_targets([{"id": "c-train", "name": "The Train 2025 Collection", "contains": [], "release_date": "2025-03-31", "crates": []}], [], RULES)
    assert match_names("Train: fixed a pixel gap on B site", targets) == []
    assert [m.target_id for m in match_names("the Train 2025 Collection returns", targets)] == ["c-train"]

def test_whole_word_only():
    targets = build_targets([], [{"id": "crate-1", "name": "Gallery Case", "type": "Case", "contains": [], "first_sale_date": "2024-07-01"}], RULES)
    assert match_names("Galleryx Case", targets) == []

def test_bbcode_is_stripped_before_matching():
    targets = build_targets([], [{"id": "crate-1", "name": "Gallery Case", "type": "Case", "contains": [], "first_sale_date": "2024-07-01"}], RULES)
    assert [m.target_id for m in match_names(plain_text("[list][*][p]Removed Gallery Case[/p][/*][/list]"), targets)] == ["crate-1"]
```

(`RULES` is a small fixture dict with `map_names: ["train", "dust", "cache"]` and `common_words: ["gallery"]`. The last test also proves a crate's full name matches even when its short form is a common word.)

- [ ] **Step 2: Run them and confirm they fail.** `cd backend && venv/bin/python -m pytest tests/test_catalyst_calendar.py -q`. Expected: ImportError.
- [ ] **Step 3: Implement the Task 1 interfaces.** Short forms: drop a leading "the " and a trailing " collection"/" case"/" capsule"/" sticker capsule". A short form whose remaining text (or its first word) is in `map_names` or `common_words` is dropped, keeping only the full forms. Seed `map_names` with CS map names (dust, dust ii, mirage, inferno, nuke, train, vertigo, overpass, cache, cobblestone, ancient, anubis, office, italy, assault, aztec, militia, lake, safehouse, rush, norse, canals, chop shop, havana, st. marc, baggage, bank, shortdust, gods and monsters). Seed `common_words` with generic words that are collection or case short names (gallery, fever, recoil, revolution, spectrum, glove, gamma, chroma, horizon, danger zone, prisma, fracture, snakebite, dreams & nightmares, kilowatt, genesis, ascent, boreal, radiant, arabesque, spy tech, achroma, harlequin, dead hand). For those, require "X Case" / "X Collection".
- [ ] **Step 4: Run the tests; expected PASS.**
- [ ] **Step 5: Commit** `feat(catalyst): name dictionary and BBCode-safe matching`.

### Task 2: Resolve targets to item slugs

**Files:** Modify `backend/collectors/catalyst_calendar.py`; Test `backend/tests/test_catalyst_calendar.py`.

**Interfaces:**
- Consumes: `Target` (Task 1).
- Produces: `base_name(item_slug: str) -> str` (strips `StatTrak™ `, `Souvenir `, `★ `, and a trailing ` (Wear)`). `resolve_items(target: Target, item_slugs: Iterable[str]) -> list[str]`: every slug whose `base_name` equals a `skin_names` entry, plus slugs equal to a `crate_names` entry. Sorted, unique. Slugs are indexed once by `base_name`; the index is built by `slug_index(item_slugs) -> dict[str, list[str]]` and `resolve_items` accepts either.

- [ ] **Step 1: Write the failing tests**

```python
SLUGS = ["AK-47 | AUTOEXEC (Factory New)", "StatTrak™ AK-47 | AUTOEXEC (Field-Tested)", "Souvenir AK-47 | AUTOEXEC (Minimal Wear)",
         "AK-47 | AUTOEXEC Pro (Factory New)", "★ Karambit | Fade (Factory New)", "Gallery Case"]

def test_all_variants_resolve_but_not_lookalikes():
    t = Target("c", "collection", "X", ("x",), ("AK-47 | AUTOEXEC",), ())
    assert resolve_items(t, SLUGS) == sorted(SLUGS[:3])

def test_star_prefix_and_crate_item():
    t = Target("k", "crate", "Gallery Case", ("gallery case",), ("Karambit | Fade",), ("Gallery Case",))
    assert resolve_items(t, SLUGS) == ["Gallery Case", "★ Karambit | Fade (Factory New)"]
```

- [ ] **Step 2: Confirm the tests fail.**
- [ ] **Step 3: Implement.** Build `crate_names` from the crate's `name` and `market_hash_name` in `build_targets`. Build collection `skin_names` from `contains[].name`; for a crate, use `contains` plus `contains_rare`.
- [ ] **Step 4: Confirm the tests pass.**
- [ ] **Step 5: Commit** `feat(catalyst): resolve targets to item slugs`.

### Task 3: Group rules and as-of selectors

**Files:** Modify `backend/collectors/catalyst_calendar.py`, `backend/data/catalyst_group_rules.json`; Create `backend/data/catalyst_selector_overrides.json` (`{"armory_current": [], "major_current": [], "active_drop_pool": []}`, each entry `{"from": "YYYY-MM-DD", "to": "YYYY-MM-DD", "target_ids": [...]}`); Test as above.

**Interfaces:**
- Consumes: `Target`, `Match` (Task 1).
- Produces:
  - `armory_current(collections: list[dict], as_of: date, overrides: dict) -> list[str]`: collection ids with `crates == []`, excluding names containing "Sticker", "Charm", "Graffiti", "Patch", "Pin" and ids containing "timed-drops". Take those with the latest `release_date <= as_of`. An override row covering `as_of` replaces the result.
  - `major_current(crates: list[dict], as_of: date, overrides: dict) -> list[str]`: crate ids of type in {"Sticker Capsule", "Autograph Capsule", "Patch Capsule", "Souvenir"} whose name contains the most recent Major tag (the longest common "<City> <Year>" token among the capsules with the latest `first_sale_date <= as_of`).
  - `active_drop_pool(crates: list[dict], as_of: date, overrides: dict) -> list[str]`: ids of `type == "Case"` with `first_sale_date` within 730 days before `as_of`, unless overridden. The 730 days is my call, recorded in the changelog.
  - `match_groups(text: str, as_of: date, collections, crates, rules: dict, overrides: dict) -> list[Match]`. `rules["groups"]` is a list of `{"pattern": <regex, case-insensitive>, "selector": <name>}`. Returns `match_kind="group"`, `target_type="collection"` for armory and `"crate"` otherwise, one Match per selected id.
- Seed `rules["groups"]` from reading posts only: `armory collections?`, `in the armory` → `armory_current`; `major (shop|stickers?|capsules?)`, `tournament stickers` → `major_current`; `drop pool`, `rare drop`, `active drop` → `active_drop_pool`.

- [ ] **Step 1: Write the failing tests** (use the real ByMykel dumps cached at `tests/fixtures/catalyst/collections.json` and `crates.json`, trimmed to under 200 KB):

```python
def test_dec16_post_tags_arabesque_and_spy_tech():
    ids = {m.target_id for m in match_groups("Armory Collections have been marked as last chance in-game", date(2026, 12, 16), COLL, CRATES, load_rules(), NO_OVERRIDES)}
    assert ids == {"collection-set-arabesque", "collection-set-spy-tech"}

def test_override_replaces_derivation():
    ov = {"armory_current": [{"from": "2026-12-01", "to": "2026-12-31", "target_ids": ["collection-set-x"]}], "major_current": [], "active_drop_pool": []}
    assert armory_current(COLL, date(2026, 12, 16), ov) == ["collection-set-x"]

def test_selectors_use_only_the_past():
    assert "collection-set-arabesque" not in armory_current(COLL, date(2026, 7, 1), NO_OVERRIDES)
```

- [ ] **Step 2: Confirm the tests fail.**
- [ ] **Step 3: Implement the Task 3 interfaces.**
- [ ] **Step 4: Confirm the tests pass.**
- [ ] **Step 5: Commit** `feat(catalyst): group rules with as-of Armory, Major and drop-pool selectors`.

### Task 4: Timing rule and the two output frames

**Files:** Modify `backend/collectors/catalyst_calendar.py`; Test as above.

**Interfaces:**
- Consumes: everything from Tasks 1-3.
- Produces:
  - `effective_day(published_at: datetime) -> date`: UTC. If the time is before 23:17 on that date, that date; else the next day.
  - `EVENT_COLUMNS = ("gid", "published_at", "effective_day", "title", "match_kind", "matched_text", "target_type", "target_id", "n_items", "bymykel_fetched_at")`
  - `TAG_COLUMNS = ("item_slug", "effective_day", "gid", "match_kind", "target_id")`
  - `build_frames(news: list[dict], collections: list[dict], crates: list[dict], item_slugs: list[str], rules: dict, overrides: dict, bymykel_fetched_at: datetime) -> tuple[pd.DataFrame, pd.DataFrame]`. Uses only `feed_type == 1` items. Text is `title + " " + plain_text(contents)`. Tags are deduplicated on `(item_slug, effective_day, target_id)`, keeping the smallest gid. Both frames are sorted by all columns.

- [ ] **Step 1: Write the failing tests**

```python
def test_cutoff_is_2317_utc():
    assert effective_day(datetime(2026, 12, 16, 23, 9, tzinfo=UTC)) == date(2026, 12, 16)
    assert effective_day(datetime(2026, 12, 16, 23, 17, tzinfo=UTC)) == date(2026, 12, 17)

def test_press_items_ignored_and_crossposts_not_double_counted():
    ev, tags = build_frames([POST_A, dict(POST_A, gid="2"), dict(POST_A, gid="3", feed_type=0)], COLL, CRATES, SLUGS, load_rules(), NO_OVERRIDES, FETCHED)
    assert tags.duplicated(["item_slug", "effective_day", "target_id"]).sum() == 0
    assert set(tags.gid) == {POST_A["gid"]}

def test_truncating_the_future_changes_nothing():
    full = build_frames(NEWS, COLL, CRATES, SLUGS, load_rules(), NO_OVERRIDES, FETCHED)[1]
    cut = build_frames([n for n in NEWS if n["date"] < CUT_TS], COLL, CRATES, SLUGS, load_rules(), NO_OVERRIDES, FETCHED)[1]
    pd.testing.assert_frame_equal(full[full.effective_day < CUT_DAY].reset_index(drop=True), cut[cut.effective_day < CUT_DAY].reset_index(drop=True))

def test_deterministic():
    a = build_frames(NEWS, COLL, CRATES, SLUGS, load_rules(), NO_OVERRIDES, FETCHED)
    b = build_frames(list(reversed(NEWS)), COLL, CRATES, SLUGS, load_rules(), NO_OVERRIDES, FETCHED)
    pd.testing.assert_frame_equal(a[1], b[1])
```

(`POST_A` is the real 12-16 post: `feed_type` 1, `date` 1797548940, with the Armory sentence.)

- [ ] **Step 2: Confirm the tests fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Confirm the tests pass.**
- [ ] **Step 5: Commit** `feat(catalyst): timing rule and event/tag frames`.

### Task 5: Entry script and validator

**Files:**
- Create: `backend/scripts/ingest_catalysts.py`, `backend/scripts/catalyst_validate.py`
- Test: `backend/tests/test_ingest_catalysts.py`, `backend/tests/test_catalyst_validate.py`

**Interfaces:**
- Consumes: `build_frames`, `EVENT_COLUMNS`, `TAG_COLUMNS` (Task 4); `fetch_news(cache_dir, offline)` and `fetch_crates(cache_dir, offline)` from `scripts/ingest_steam_news.py`.
- Produces:
  - `ingest_catalysts.main(argv=None) -> int`, with flags `--archive-dir PATH` (default `price-archive`), `--offline`, `--dry-run`. It reads the universe slugs as `SELECT DISTINCT item_slug FROM prices_relation(...) WHERE archive_universe_sql_filter()`, writes `catalyst-events.parquet` and `catalyst-tags.parquet` to the archive dir, and prints `{"events": n, "tags": n, "items_tagged": n}` as JSON. It returns 1 if tags == 0.
  - `catalyst_validate.collection_jumps(prices: pd.DataFrame, members: dict[str, list[str]]) -> pd.DataFrame`. Input: prices columns `item_slug, day, px`; members maps target_id to slugs. Output columns `target_id, day, resid, n_items`; rows are kept only where |resid| ≥ log(1.3) and n_items ≥ 3.
  - `catalyst_validate.score(jumps, tags, prices, members, start: date, end: date) -> dict` with keys `recall`, `n_jumps`, `precision`, `n_tagged_pairs`, `share_median`, `share_p95`, `share_max`, `passes` (recall ≥ 0.25 and share_p95 ≤ 0.05), and `untagged` (a list of `{target_id, day, resid}`). Days after the last price day are ignored.
  - `catalyst_validate.main(argv=None) -> int`: `--archive-dir`, `--json-out`. Prices are the per-item cross-source median of `mean_price` per day through `prices_relation` plus the universe filter, 2016-01-01..2026-12-21. Exit 0 if it passes, 1 if not.

- [ ] **Step 1: Write the failing tests**

```python
def test_jump_needs_three_items_and_30pct_resid():
    # 3 items of collection c up 40% on day 2 while 10 others flat → one jump; with 2 items → none
    ...
    assert list(j.target_id) == ["c"] and j.day.iloc[0] == D2

def test_recall_counts_tags_from_d_minus_3():
    s = score(JUMPS_ONE, tags_at(D2 - timedelta(days=3)), PRICES, MEMBERS, START, END)
    assert s["recall"] == 1.0
    s = score(JUMPS_ONE, tags_at(D2 - timedelta(days=4)), PRICES, MEMBERS, START, END)
    assert s["recall"] == 0.0 and s["untagged"][0]["target_id"] == "c"

def test_tags_past_price_end_are_ignored():
    s = score(JUMPS_ONE, tags_at(END + timedelta(days=5)), PRICES, MEMBERS, START, END)
    assert s["n_tagged_pairs"] == 0

def test_ingest_zero_tags_exits_1(tmp_path, monkeypatch):
    # monkeypatch fetch_news → [] and the slug reader → SLUGS
    assert ingest_catalysts.main(["--archive-dir", str(tmp_path), "--offline"]) == 1
```

- [ ] **Step 2: Confirm the tests fail.**
- [ ] **Step 3: Implement both scripts.** Rebuild `members` from the same targets plus the selector ids resolved through `resolve_items`.
- [ ] **Step 4: Confirm the tests pass; then run the full suite, ruff and mypy.** Commands: `venv/bin/python -m pytest tests/ -q -n 4` (all pass), `venv/bin/ruff check . && venv/bin/ruff format --check backend --exclude backend/migrations` (clean), `venv/bin/mypy models backtest` (clean).
- [ ] **Step 5: Commit** `feat(catalyst): ingest entry point and historical validator`.

### Task 6: Backfill, validate, record

**Files:** Create `docs/changelog/2026-12-23-catalyst-calendar.md`; Modify `docs/experiment_log.csv`.

- [ ] **Step 1:** Build a scratch archive with the price files, from the data repo's `origin/main`, via `git archive` (local clones are stale). Run `venv/bin/python scripts/ingest_catalysts.py --archive-dir <scratch>`. Expected: JSON with tags > 0, and the 12-16 post's Arabesque/Spy Tech tags present.
- [ ] **Step 2:** Run `venv/bin/python scripts/catalyst_validate.py --archive-dir <scratch> --json-out <scratch>/validate.json`, **once**. Record recall, precision, breadth and the 20 largest untagged jumps.
- [ ] **Step 3:** Write the changelog with the numbers, the PASS/FAIL against the fixed bar, the calls made (JSON instead of YAML, 730-day drop pool, fixed 23:17 cutoff), and the `untagged` sample. Add an experiment_log row (`catalyst-tagger-recall`, verdict `measured`). Commit `docs(catalyst): backfill and validation result`.
- [ ] **Step 4:** **If FAIL:** stop. Report to the user and propose option B. Do not do Task 7.

### Task 7 (only if Task 6 passes): Nightly wiring

**Files:** Modify `.github/workflows/aggregator-update.yml`, in the "Collect supply depth + sales volume + Steam listings (parallel)" step.

- [ ] **Step 1:** Add a fourth background job, `python scripts/ingest_catalysts.py --archive-dir ../archive/price-archive &`, with its own `wait … || { echo "::warning::Catalyst calendar failed"; FAIL=1; }`, matching the existing three.
- [ ] **Step 2:** Check that the files land in the same orphan commit. `grep -n "git add" .github/workflows/aggregator-update.yml` must show that the add covers `price-archive/*.parquet`; if it lists names, add the two new files.
- [ ] **Step 3:** Commit `ci(catalyst): collect the catalyst calendar nightly`. Open the PR; after merge, check the first nightly's log for the JSON counts.
