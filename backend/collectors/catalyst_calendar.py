"""Catalyst calendar: which items a Valve CS2 announcement touches, and from which day.

Design: `docs/specs/2026-12-23-catalyst-calendar-design.md`. Widen-only: this records that
something happened to an item, never a direction. Everything here is pure; fetching and
writing live in `scripts/ingest_catalysts.py`.

Two ways a post tags items:

- **name**: a collection, case or capsule name appears in the post (whole word). Short
  forms ("Arabesque" for "The Arabesque Collection") are used only when they are not a
  map name or a common word, because patch notes name maps in almost every post.
- **group**: a phrase Valve uses instead of names ("Armory Collections", "Major Shop",
  "drop pool"), resolved by an as-of selector to the collections or crates it meant on the
  post's date.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

RULES_PATH = Path(__file__).parent / "catalyst_group_rules.json"
OVERRIDES_PATH = Path(__file__).parent / "catalyst_selector_overrides.json"

_SUFFIXES = (" sticker capsule", " collection", " capsule", " case")
_BBCODE = re.compile(r"\[/?\*?[a-zA-Z0-9]*(?:=[^\]]*)?\]")
_IMAGE_TOKEN = re.compile(r"\{STEAM_CLAN_LOC_IMAGE\}\S*")


@dataclass(frozen=True)
class Target:
    target_id: str
    target_type: str  # "collection" | "crate"
    name: str
    forms: tuple[str, ...]  # lower-case forms that match in text
    skin_names: tuple[str, ...]  # ByMykel contains[].name, e.g. "AK-47 | AUTOEXEC"
    crate_names: tuple[str, ...]  # the crate's own market names


@dataclass(frozen=True)
class Match:
    target_id: str
    target_type: str
    match_kind: str  # "name" | "group"
    matched_text: str


def load_rules(path: Path | None = None) -> dict:
    return json.loads((path or RULES_PATH).read_text())


def plain_text(contents: str) -> str:
    """Post body as plain text: no BBCode tags, image tokens or backslash escapes."""
    text = _IMAGE_TOKEN.sub(" ", contents or "")
    text = text.replace("\\", " ")
    text = _BBCODE.sub(" ", text)
    text = text.replace("[", " ").replace("]", " ")
    return " ".join(text.split())


def _forms(name: str, rules: dict) -> tuple[str, ...]:
    full = " ".join(name.lower().split())
    no_the = full[4:] if full.startswith("the ") else full
    forms = {full, no_the}
    short = no_the
    for suffix in _SUFFIXES:
        if short.endswith(suffix):
            short = short[: -len(suffix)]
            break
    blocked = set(rules.get("map_names", [])) | set(rules.get("common_words", []))
    first_word = short.split(" ")[0] if short else ""
    if short and short not in blocked and first_word not in set(rules.get("map_names", [])):
        forms.add(short)
    return tuple(sorted(forms, key=lambda f: (-len(f), f)))


def _names(entries) -> tuple[str, ...]:
    return tuple(sorted({e["name"] for e in entries or [] if isinstance(e, dict) and e.get("name")}))


def build_targets(collections: list[dict], crates: list[dict], rules: dict) -> list[Target]:
    out = []
    for c in collections:
        if not c.get("name"):
            continue
        out.append(Target(c["id"], "collection", c["name"], _forms(c["name"], rules), _names(c.get("contains")), ()))
    for c in crates:
        if not c.get("name"):
            continue
        skins = _names(list(c.get("contains") or []) + list(c.get("contains_rare") or []))
        own = tuple(sorted({n for n in (c.get("name"), c.get("market_hash_name")) if n}))
        out.append(Target(c["id"], "crate", c["name"], _forms(c["name"], rules), skins, own))
    return sorted(out, key=lambda t: t.target_id)


def _pattern(form: str) -> re.Pattern:
    return re.compile(r"(?<![\w-])" + re.escape(form) + r"(?![\w])", re.IGNORECASE)


_PATTERN_CACHE: dict[str, re.Pattern] = {}


def match_names(text: str, targets: list[Target]) -> list[Match]:
    """One Match per target named in *text*: its earliest occurrence, longest form on a tie."""
    out = []
    for t in targets:
        best = None
        for form in t.forms:
            pat = _PATTERN_CACHE.get(form)
            if pat is None:
                pat = _PATTERN_CACHE.setdefault(form, _pattern(form))
            m = pat.search(text)
            if m and (best is None or m.start() < best.start()):
                best = m
        if best is not None:
            out.append(Match(t.target_id, t.target_type, "name", best.group(0)))
    return sorted(out, key=lambda m: m.target_id)


_WEAR = re.compile(r" \((?:Factory New|Minimal Wear|Field-Tested|Well-Worn|Battle-Scarred)\)$")
_PREFIXES = ("★ ", "StatTrak™ ", "Souvenir ")


def base_name(item_slug: str) -> str:
    """'★ StatTrak™ Karambit | Fade (Minimal Wear)' -> 'Karambit | Fade'."""
    name = _WEAR.sub("", item_slug.strip())
    changed = True
    while changed:
        changed = False
        for p in _PREFIXES:
            if name.startswith(p):
                name, changed = name[len(p) :], True
    return name


def slug_index(item_slugs) -> dict[str, list[str]]:
    """base_name -> the item slugs that share it, each list sorted."""
    idx: dict[str, list[str]] = {}
    for s in sorted(set(item_slugs)):
        idx.setdefault(base_name(s), []).append(s)
    return idx


def resolve_items(target: Target, item_slugs) -> list[str]:
    """Every slug of the target's skins (all wears, StatTrak, Souvenir) plus the crate item."""
    idx = item_slugs if isinstance(item_slugs, dict) else slug_index(item_slugs)
    out: set[str] = set()
    for name in target.skin_names + target.crate_names:
        out.update(idx.get(base_name(name), ()))
    return sorted(out)


# --------------------------------------------------------------------------
# Group selectors: what a phrase like "Armory Collections" meant on a given date.
# --------------------------------------------------------------------------

_NOT_ARMORY_NAME = ("sticker", "charm", "graffiti", "patch", "pin")
_NOT_ARMORY_ID = ("timed-drops", "stkr", "-kc-")
_MAJOR_TYPES = {"Sticker Capsule", "Autograph Capsule", "Patch Capsule", "Souvenir"}
_MAJOR_TAG = re.compile(r"\b([A-Z][a-zA-Z]+(?: [A-Z][a-zA-Z]+)?) (20\d\d)\b")
DROP_POOL_DAYS = 730


def parse_day(raw) -> date | None:
    """ByMykel mixes '2024-01-16', '2013/12/17' and '2014/5/2'."""
    if not raw:
        return None
    try:
        y, m, d = (int(p) for p in str(raw).replace("/", "-").split("-")[:3])
        return date(y, m, d)
    except (ValueError, TypeError):
        return None


def _override(overrides: dict, selector: str, as_of: date) -> list[str] | None:
    for row in overrides.get(selector, []):
        if parse_day(row["from"]) <= as_of <= parse_day(row["to"]):
            return sorted(row["target_ids"])
    return None


def armory_current(collections: list[dict], as_of: date, overrides: dict) -> list[str]:
    pinned = _override(overrides, "armory_current", as_of)
    if pinned is not None:
        return pinned
    cands = []
    for c in collections:
        rd = parse_day(c.get("release_date"))
        name, cid = (c.get("name") or "").lower(), c.get("id") or ""
        if rd is None or rd > as_of or c.get("crates"):
            continue
        if any(w in name for w in _NOT_ARMORY_NAME) or any(w in cid for w in _NOT_ARMORY_ID):
            continue
        cands.append((rd, cid))
    if not cands:
        return []
    latest = max(rd for rd, _ in cands)
    return sorted(cid for rd, cid in cands if rd == latest)


def major_current(crates: list[dict], as_of: date, overrides: dict) -> list[str]:
    """All capsules of the latest Major that started on or before *as_of*.

    A Major is dated by the earliest dated capsule carrying its "<City> <Year>" tag: ByMykel
    leaves most main Sticker Capsules undated but dates the Team and Autograph capsules.
    """
    pinned = _override(overrides, "major_current", as_of)
    if pinned is not None:
        return pinned
    by_tag: dict[str, list[dict]] = {}
    for c in crates:
        if c.get("type") not in _MAJOR_TYPES:
            continue
        m = _MAJOR_TAG.search(c.get("name") or "")
        if m:
            by_tag.setdefault(f"{m.group(1)} {m.group(2)}", []).append(c)
    started = []
    for tag, caps in by_tag.items():
        dates = [d for d in (parse_day(c.get("first_sale_date")) for c in caps) if d]
        if dates and min(dates) <= as_of:
            started.append((min(dates), tag))
    if not started:
        return []
    _, tag = max(started)
    return sorted(c["id"] for c in by_tag[tag])


def active_drop_pool(crates: list[dict], as_of: date, overrides: dict) -> list[str]:
    pinned = _override(overrides, "active_drop_pool", as_of)
    if pinned is not None:
        return pinned
    out = []
    for c in crates:
        d = parse_day(c.get("first_sale_date"))
        if c.get("type") == "Case" and d and as_of - timedelta(days=DROP_POOL_DAYS) <= d <= as_of:
            out.append(c["id"])
    return sorted(out)


SELECTORS = {"armory_current": "collection", "major_current": "crate", "active_drop_pool": "crate"}


def load_overrides(path: Path | None = None) -> dict:
    return json.loads((path or OVERRIDES_PATH).read_text())


def match_groups(text: str, as_of: date, collections, crates, rules: dict, overrides: dict) -> list[Match]:
    out: dict[str, Match] = {}
    for rule in rules.get("groups", []):
        m = re.search(rule["pattern"], text, re.IGNORECASE)
        if not m:
            continue
        sel = rule["selector"]
        if sel == "armory_current":
            ids = armory_current(collections, as_of, overrides)
        elif sel == "major_current":
            ids = major_current(crates, as_of, overrides)
        elif sel == "active_drop_pool":
            ids = active_drop_pool(crates, as_of, overrides)
        else:
            raise ValueError(f"unknown selector {sel!r}")
        for i in ids:
            out.setdefault(i, Match(i, SELECTORS[sel], "group", m.group(0)))
    return sorted(out.values(), key=lambda x: x.target_id)
