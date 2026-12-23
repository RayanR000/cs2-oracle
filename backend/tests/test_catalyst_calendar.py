"""Catalyst calendar: Valve posts -> item tags (docs/specs/2026-12-23-catalyst-calendar-design.md)."""

from collectors.catalyst_calendar import (
    Target,
    base_name,
    build_targets,
    match_names,
    plain_text,
    resolve_items,
    slug_index,
)

RULES = {"map_names": ["train", "dust", "cache"], "common_words": ["gallery"], "groups": []}

GALLERY = {"id": "crate-1", "name": "Gallery Case", "type": "Case", "contains": [], "first_sale_date": "2024-07-01"}


def test_forms_drop_the_and_suffix():
    t = build_targets(
        [
            {
                "id": "collection-set-arabesque",
                "name": "The Arabesque Collection",
                "contains": [],
                "release_date": "2026-07-08",
                "crates": [],
            }
        ],
        [],
        RULES,
    )
    assert set(t[0].forms) == {"the arabesque collection", "arabesque collection", "arabesque"}


def test_map_named_collection_needs_full_name():
    targets = build_targets(
        [
            {
                "id": "c-train",
                "name": "The Train 2025 Collection",
                "contains": [],
                "release_date": "2025-03-31",
                "crates": [],
            }
        ],
        [],
        RULES,
    )
    assert match_names("Train: fixed a pixel gap on B site", targets) == []
    assert match_names("Train 2025 got new lighting", targets) == []
    assert [m.target_id for m in match_names("the Train 2025 Collection returns", targets)] == ["c-train"]


def test_whole_word_only():
    targets = build_targets([], [GALLERY], RULES)
    assert match_names("Galleryx Case", targets) == []
    assert match_names("Gallery Cases", targets) == []


def test_bbcode_is_stripped_before_matching():
    targets = build_targets([], [GALLERY], RULES)
    text = plain_text("[list][*][p]Removed Gallery Case[/p][/*][/list]")
    assert [m.target_id for m in match_names(text, targets)] == ["crate-1"]
    assert match_names("Fixed a gallery hang", targets) == []


def test_plain_text_drops_images_and_backslashes():
    raw = "{STEAM_CLAN_LOC_IMAGE}/3381077/abc.jpg \\[ MAPS ][p]Cache[/p]"
    assert plain_text(raw) == "MAPS Cache"


def test_one_match_per_target_with_matched_text():
    targets = build_targets([], [GALLERY], RULES)
    ms = match_names("Gallery Case and the Gallery Case again", targets)
    assert len(ms) == 1 and ms[0].matched_text.lower() == "gallery case" and ms[0].match_kind == "name"


def test_target_is_frozen():
    t = Target("x", "crate", "X", ("x",), (), ())
    assert t.target_type == "crate"


SLUGS = [
    "AK-47 | AUTOEXEC (Factory New)",
    "StatTrak™ AK-47 | AUTOEXEC (Field-Tested)",
    "Souvenir AK-47 | AUTOEXEC (Minimal Wear)",
    "AK-47 | AUTOEXEC Pro (Factory New)",
    "★ Karambit | Fade (Factory New)",
    "★ StatTrak™ Karambit | Fade (Minimal Wear)",
    "Gallery Case",
]


def test_base_name_strips_prefixes_and_wear():
    assert base_name("★ StatTrak™ Karambit | Fade (Minimal Wear)") == "Karambit | Fade"
    assert base_name("Souvenir AK-47 | AUTOEXEC (Minimal Wear)") == "AK-47 | AUTOEXEC"
    assert base_name("Gallery Case") == "Gallery Case"


def test_all_variants_resolve_but_not_lookalikes():
    t = Target("c", "collection", "X", ("x",), ("AK-47 | AUTOEXEC",), ())
    assert resolve_items(t, SLUGS) == sorted(SLUGS[:3])


def test_star_prefix_and_crate_item():
    t = Target("k", "crate", "Gallery Case", ("gallery case",), ("Karambit | Fade",), ("Gallery Case",))
    assert resolve_items(t, slug_index(SLUGS)) == sorted(
        ["Gallery Case", "★ Karambit | Fade (Factory New)", "★ StatTrak™ Karambit | Fade (Minimal Wear)"]
    )


def test_crate_names_come_from_name_and_market_hash_name():
    crate = dict(
        GALLERY,
        market_hash_name="Gallery Case",
        contains=[{"name": "AK-47 | AUTOEXEC"}],
        contains_rare=[{"name": "★ Karambit | Fade"}],
    )
    (t,) = build_targets([], [crate], RULES)
    assert t.crate_names == ("Gallery Case",)
    assert set(t.skin_names) == {"AK-47 | AUTOEXEC", "★ Karambit | Fade"}
    assert "★ Karambit | Fade (Factory New)" in resolve_items(t, SLUGS)


import json  # noqa: E402
from datetime import date  # noqa: E402
from pathlib import Path  # noqa: E402

from collectors.catalyst_calendar import (  # noqa: E402
    active_drop_pool,
    armory_current,
    load_rules,
    major_current,
    match_groups,
)

FIX = Path(__file__).parent / "fixtures" / "catalyst"
COLL = json.loads((FIX / "collections.json").read_text())
CRATES = json.loads((FIX / "crates.json").read_text())
NO_OVERRIDES = {"armory_current": [], "major_current": [], "active_drop_pool": []}


def test_dec16_post_tags_arabesque_and_spy_tech():
    ms = match_groups(
        "Armory Collections have been marked as last chance in-game",
        date(2026, 12, 16),
        COLL,
        CRATES,
        load_rules(),
        NO_OVERRIDES,
    )
    assert {m.target_id for m in ms} == {"collection-set-arabesque", "collection-set-spy-tech"}
    assert {m.match_kind for m in ms} == {"group"} and {m.target_type for m in ms} == {"collection"}


def test_override_replaces_derivation():
    ov = dict(
        NO_OVERRIDES, armory_current=[{"from": "2026-12-01", "to": "2026-12-31", "target_ids": ["collection-set-x"]}]
    )
    assert armory_current(COLL, date(2026, 12, 16), ov) == ["collection-set-x"]
    assert armory_current(COLL, date(2026, 11, 30), ov) != ["collection-set-x"]


def test_selectors_use_only_the_past():
    assert "collection-set-arabesque" not in armory_current(COLL, date(2026, 7, 1), NO_OVERRIDES)
    assert "collection-set-arabesque" in armory_current(COLL, date(2026, 7, 8), NO_OVERRIDES)


def test_armory_excludes_stickers_charms_and_timed_drops():
    ids = armory_current(COLL, date(2026, 1, 25), NO_OVERRIDES)
    assert ids and not any("timed-drops" in i or "stkr" in i or "-kc-" in i for i in ids)


def test_major_current_includes_undated_capsules_of_the_latest_major():
    ids = major_current(CRATES, date(2026, 12, 16), NO_OVERRIDES)
    names = {c["name"] for c in CRATES if c["id"] in ids}
    assert "Singapore 2026 Sticker Capsule" in names and "Singapore 2026 Autograph Capsule" in names
    assert not any("Cologne 2026" in n for n in names)
    before = {c["name"] for c in CRATES if c["id"] in major_current(CRATES, date(2026, 11, 10), NO_OVERRIDES)}
    assert any("Cologne 2026" in n for n in before)


def test_drop_pool_is_cases_from_the_last_730_days():
    ids = active_drop_pool(CRATES, date(2026, 12, 16), NO_OVERRIDES)
    names = {c["name"] for c in CRATES if c["id"] in ids}
    assert "Fever Case" in names and "Kilowatt Case" not in names


def test_major_shop_phrase_maps_to_major_capsules():
    ms = match_groups(
        "All stickers in the Major Shop are now on sale.", date(2026, 12, 16), COLL, CRATES, load_rules(), NO_OVERRIDES
    )
    assert ms and {m.target_type for m in ms} == {"crate"}


from datetime import UTC, datetime  # noqa: E402

import pandas as pd  # noqa: E402
from collectors.catalyst_calendar import EVENT_COLUMNS, TAG_COLUMNS, build_frames, effective_day  # noqa: E402

FETCHED = datetime(2026, 12, 22, tzinfo=UTC)
FRAME_SLUGS = [*SLUGS, "AWP | Sovereign Flame (Factory New)", "Fever Case", "AK-47 | Redline (Field-Tested)"]
POST_A = {
    "gid": "1",
    "feed_type": 1,
    "date": 1797462540,
    "title": "Counter-Strike 2 Update",
    "contents": "[p]Armory Collections have been marked as last chance in-game and will be replaced in January.[/p]",
}
NEWS = [
    POST_A,
    {
        "gid": "5",
        "feed_type": 1,
        "date": 1700000000,
        "title": "Update",
        "contents": "[p]The Fever Case is now in the drop pool.[/p]",
    },
    {"gid": "6", "feed_type": 1, "date": 1790000000, "title": "Update", "contents": "Cache: fixed a pixel gap"},
]
CUT_TS = 1795000000
CUT_DAY = effective_day(datetime.fromtimestamp(CUT_TS, UTC))


def _frames(news):
    return build_frames(news, COLL, CRATES, FRAME_SLUGS, load_rules(), NO_OVERRIDES, FETCHED)


def test_cutoff_is_2317_utc():
    assert effective_day(datetime(2026, 12, 16, 23, 9, tzinfo=UTC)) == date(2026, 12, 16)
    assert effective_day(datetime(2026, 12, 16, 23, 17, tzinfo=UTC)) == date(2026, 12, 17)


def test_dec16_post_tags_the_armory_items_for_the_same_night():
    ev, tags = _frames([POST_A])
    assert list(ev.columns) == list(EVENT_COLUMNS) and list(tags.columns) == list(TAG_COLUMNS)
    t = tags[tags.item_slug == "AWP | Sovereign Flame (Factory New)"]
    assert len(t) == 1 and t.effective_day.iloc[0] == date(2026, 12, 16) and t.match_kind.iloc[0] == "group"
    assert (ev.n_items > 0).any()


def test_press_items_ignored_and_crossposts_not_double_counted():
    _ev, tags = _frames([POST_A, dict(POST_A, gid="2"), dict(POST_A, gid="3", feed_type=0)])
    assert tags.duplicated(["item_slug", "effective_day", "target_id"]).sum() == 0
    assert set(tags.gid) == {"1"}


def test_truncating_the_future_changes_nothing():
    full = _frames(NEWS)[1]
    cut = _frames([n for n in NEWS if n["date"] < CUT_TS])[1]
    pd.testing.assert_frame_equal(
        full[full.effective_day < CUT_DAY].reset_index(drop=True),
        cut[cut.effective_day < CUT_DAY].reset_index(drop=True),
    )


def test_deterministic():
    a, b = _frames(NEWS), _frames(list(reversed(NEWS)))
    pd.testing.assert_frame_equal(a[0], b[0])
    pd.testing.assert_frame_equal(a[1], b[1])


def test_map_fix_post_tags_nothing():
    _ev, tags = _frames([NEWS[2]])
    assert tags.empty and list(tags.columns) == list(TAG_COLUMNS)


def test_weapon_names_do_not_match_their_case():
    revolver = {
        "id": "crate-4186",
        "name": "Revolver Case",
        "type": "Case",
        "contains": [],
        "first_sale_date": "2015-12-08",
    }
    targets = build_targets([], [revolver], load_rules())
    assert match_names("Fixed the R8 Revolver reload sound", targets) == []
    assert [m.target_id for m in match_names("The Revolver Case is now a rare drop", targets)] == ["crate-4186"]


def test_generic_full_name_never_matches():
    plain = {
        "id": "crate-x",
        "name": "Sticker Capsule",
        "type": "Sticker Capsule",
        "contains": [],
        "first_sale_date": "2014-02-20",
    }
    targets = build_targets([], [plain], load_rules())
    assert match_names("A new Sticker Capsule is available", targets) == []
