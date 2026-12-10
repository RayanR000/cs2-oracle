"""Steam active sell-listing counts and lowest ask from TastyRock's public prices endpoint.

**A forward-only supply series for the market the forecasts are about.** The other supply feeds
(`supply_depth.py`) read Skinport, lis-skins, waxpeer and market.csgo; none reads Steam itself. The
`volume` field of `https://tastyrock.com/api/public/prices/730` is the number of active sell
listings on the Steam Community Market, with the lowest ask in cents. One keyless call returns the
whole CS2 catalogue (37,677 items, ~4 MB, probed 2026-12-10).

## What it is not

- **No bids and no depth.** Steam's own `itemordershistogram` would carry both, but it answered
  404 to a keyless request on 2026-12-10 and automating the market is against Steam's rules, so it
  is not used. Asks only.
- **No history.** One snapshot per call. The series starts the day the collector first runs; there
  is no backfill, so nothing can be tested on it until months of days exist.
- **A third-party shop's feed**, not a Valve API. It carries a "partnership" notice and states no
  terms or rate limit. The collector makes one request per day, so a refusal costs one day, and a
  frozen feed is refused rather than recorded (`MAX_FEED_AGE`).

## Why it is cheap to add and not yet a model input

Supply from the four other markets showed no link to forward returns on the 2026-08-07..09-18
snapshots (depth, inflow, age: rank IC about 0). Nothing here reopens that. This only starts the
clock on a Steam-side series so a later test has more than a few weeks of it. It writes
`steam-listings-YYYY-MM.parquet` and touches no price file.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pandas as pd
import requests

from collectors.http import retrying_session

logger = logging.getLogger(__name__)

URL = "https://tastyrock.com/api/public/prices/730"
SOURCE = "tastyrock_steam"
USER_AGENT = "CS2Oracle/1.0"
REQUEST_TIMEOUT_S = 120

COLUMNS = ["item_slug", "day", "source", "steam_lowest_ask", "steam_listings", "feed_updated_at", "collected_at"]
DEDUP_KEYS = ["item_slug", "day", "source"]

# A payload that parses to nothing is far more likely to be a changed schema than an empty market.
MIN_PARSE_RATE = 0.5
# The feed stamps each item with the time its price was last refreshed. If even the newest stamp is
# older than this, the feed is frozen and recording it would label stale counts as today's.
MAX_FEED_AGE = timedelta(days=2)


class SteamListingsError(RuntimeError):
    """The feed failed or returned an unusable payload. Raised so a broken feed cannot read as empty."""


@dataclass
class SteamListingsResult:
    rows: pd.DataFrame
    raw_items: int
    elapsed_s: float


def _int(value: Any) -> int | None:
    try:
        out = int(float(value))
    except (TypeError, ValueError):
        return None
    return out if out >= 0 else None


def parse_prices(payload: Any, snapshot_day: date, collected_at: datetime) -> pd.DataFrame:
    """One row per item. Pure (no network), so the schema contract is testable offline.

    Raises `SteamListingsError` if the payload is not `{"items": [...]}`, if too few entries parse, or
    if the newest `updated_at` is older than `MAX_FEED_AGE`.
    """
    if not isinstance(payload, dict) or not isinstance(payload.get("items"), list):
        raise SteamListingsError(
            f"expected a JSON object with an `items` list, got {type(payload).__name__}. "
            "The endpoint shape changed -- read a sample before parsing."
        )
    items = payload["items"]
    records, newest = [], None
    for entry in items:
        if not isinstance(entry, dict):
            continue
        name = entry.get("market_hash_name")
        listings = _int(entry.get("volume"))
        if not isinstance(name, str) or not name or listings is None:
            continue
        cents = _int(entry.get("price_cents"))
        stamp = _int(entry.get("updated_at"))
        updated = datetime.fromtimestamp(stamp, tz=UTC) if stamp else None
        if updated is not None and (newest is None or updated > newest):
            newest = updated
        records.append(
            {
                "item_slug": name,
                "day": snapshot_day,
                "source": SOURCE,
                "steam_lowest_ask": cents / 100 if cents is not None else None,
                "steam_listings": listings,
                "feed_updated_at": updated,
                "collected_at": collected_at,
            }
        )
    if not records:
        raise SteamListingsError(
            f"parsed 0 rows from {len(items)} entries. Expected `market_hash_name` and `volume` -- "
            "the response schema has almost certainly changed."
        )
    rate = len(records) / max(len(items), 1)
    if rate < MIN_PARSE_RATE:
        raise SteamListingsError(
            f"parsed only {len(records)} of {len(items)} entries ({rate:.1%} < {MIN_PARSE_RATE:.0%}). "
            "Treating this as a schema change rather than a thin market."
        )
    if newest is None or collected_at - newest > MAX_FEED_AGE:
        raise SteamListingsError(
            f"newest item update is {newest}, more than {MAX_FEED_AGE} before collection at {collected_at}. "
            "The feed looks frozen; not recording stale counts as today's."
        )
    frame = pd.DataFrame.from_records(records)
    frame["steam_listings"] = frame["steam_listings"].astype("Int64")
    frame["steam_lowest_ask"] = frame["steam_lowest_ask"].astype("float64")
    return frame[COLUMNS]


def fetch_prices(
    snapshot_day: date, collected_at: datetime, session: requests.Session | None = None
) -> SteamListingsResult:
    sess = session or retrying_session()
    started = time.monotonic()
    try:
        resp = sess.get(URL, timeout=REQUEST_TIMEOUT_S, headers={"User-Agent": USER_AGENT})
    except requests.RequestException as exc:
        raise SteamListingsError(f"{URL}: request failed: {exc}") from exc
    if resp.status_code != 200:
        raise SteamListingsError(f"{URL}: HTTP {resp.status_code}")
    try:
        payload = resp.json()
    except ValueError as exc:
        raise SteamListingsError(f"{URL}: response was not JSON ({len(resp.content)} bytes)") from exc
    rows = parse_prices(payload, snapshot_day, collected_at)
    elapsed = time.monotonic() - started
    logger.info("  tastyrock_steam: %s payload entries -> %s items in %.1fs", len(payload["items"]), len(rows), elapsed)
    return SteamListingsResult(rows=rows, raw_items=len(payload["items"]), elapsed_s=elapsed)


def listings_parquet_path(archive_dir: Path, snapshot_day: date) -> Path:
    return archive_dir / f"steam-listings-{snapshot_day:%Y-%m}.parquet"


def write_rows(rows: pd.DataFrame, archive_dir: Path, snapshot_day: date) -> int:
    """Append to the month's partition; a re-run of the same day replaces that day's rows."""
    if rows.empty:
        return 0
    path = listings_parquet_path(archive_dir, snapshot_day)
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = rows.copy()
    rows["day"] = pd.to_datetime(rows["day"]).dt.date
    if path.exists():
        combined = pd.concat([pd.read_parquet(path), rows], ignore_index=True).drop_duplicates(DEDUP_KEYS, keep="last")
    else:
        combined = rows
    combined.sort_values(DEDUP_KEYS).reset_index(drop=True).to_parquet(path, index=False, compression="zstd")
    return len(rows)


def collect(
    archive_dir: Path,
    snapshot_day: date | None = None,
    dry_run: bool = False,
    session: requests.Session | None = None,
) -> dict[str, Any]:
    """Fetch, parse and persist one day. The summary carries `steam_listing_rows` for the zero-row guard."""
    if snapshot_day is None:
        from collectors.snapshot_date import resolve_snapshot_date

        snapshot_day = resolve_snapshot_date()
    collected_at = datetime.now(UTC)
    result = fetch_prices(snapshot_day, collected_at, session=session)
    written = 0 if dry_run else write_rows(result.rows, archive_dir, snapshot_day)
    rows = result.rows
    logger.info("Steam listings %s: %s rows written, %s items", snapshot_day, written, len(rows))
    return {
        "status": "success",
        "snapshot_day": str(snapshot_day),
        "steam_listing_rows": written,
        "distinct_items": int(rows["item_slug"].nunique()),
        "items_with_listings": int((rows["steam_listings"].fillna(0) > 0).sum()),
        "raw_payload_entries": result.raw_items,
        "elapsed_seconds": round(result.elapsed_s, 2),
        "dry_run": dry_run,
    }
