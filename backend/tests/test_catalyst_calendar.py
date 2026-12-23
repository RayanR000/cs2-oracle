"""Catalyst calendar: Valve posts -> item tags (docs/specs/2026-12-23-catalyst-calendar-design.md)."""

from collectors.catalyst_calendar import Target, build_targets, match_names, plain_text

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
        [{"id": "c-train", "name": "The Train 2025 Collection", "contains": [], "release_date": "2025-03-31", "crates": []}],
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
