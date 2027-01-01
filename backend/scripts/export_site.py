#!/usr/bin/env python3
"""Export the forecast record and its accuracy as JSON for the public site.

docs/specs/2026-12-16-public-site-design.md. Reads the ops partitions; writes, into --out:

  meta.json       {"forecast_date", "generated_at", "n_items"}
  items.json      [{"id", "name", "tier", "current_price", "img", "color", "c7", "c30", "range7", "spark",
                  "stability"}]
                  (search index and home table)
  item/<id>.json  the item, its "ranges" {"<h>": {"low", "high", ["low95", "high95"]}}, "forecast_date"
                  and "history" (HISTORY_DAYS daily prices ending at forecast_date, null where unpriced);
                  "new_release": true on items outside the established universe
  accuracy.json   dollar-basis hit rate by horizon and tier over the last 30 scored dates, plus a weekly series,
                  and the walk-forward hit rate of the 95% range ("by_tier_95"). These cover established
                  items; "new_releases" is the same record for new releases, which are served at h=3 only;
                  "stability" is how often items of each stability label held their price (scripts/stability.py)

Each item with an h=3 forecast also carries "stability": "stable", "typical" or "jumpy", in items.json too.
docs/research/2027-01-01-stability-rating-preregistration.md.

With RATINGS_PUBLIC (off), also: each rated item's "rating", movers.json (strongest and weakest) and picks.json
(every finished strong and weak pick against the market). While it is off none of that is written, because the
exported files are public and the log is not. docs/specs/2026-12-23-rating-pages-design.md.

The 95% range is display-side: the served 80% band widened in log space about its geometric centre by a
per-(horizon, tier) factor fitted on outcomes already resolved. No model change.
docs/changelog/2026-12-23-site-95-range.md.

Only served items at or above $1. Ranges carry low and high only: no mid, no direction (a range forecaster,
docs/changelog/2026-08-15-cs2-oracle-is-a-range-forecaster.md). The output is swapped in whole, so a failed
export leaves the previous files in place.

History is the price the forecasts are anchored on: the voted daily price, then the 3-day median that
"current_price" is. --images takes CSGO-API's all.json; without it items carry no picture.

    venv/bin/python -m scripts.export_site --out ../site/public/data [--images all.json]
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent.parent))

from backtest.scoring import excluded_forecast_date, price_tier
from models import serve_universe

from scripts import stability

TIERS = (1, 2, 3, 4, 5)
HORIZONS = (3, 7, 14, 30)

# The 95% range. WIDE_FIT_Q is above 0.95 on purpose: the factor is fitted on outcomes that resolved
# before the forecast date, so it lags a widening market by about a week. Chosen on the 2026-10/11
# scored dates (walk-forward coverage 0.957/0.944/0.952 at h=3/7/14 with 0.97, against 0.930/0.913/0.922
# with 0.95) and checked on 2026-12 (0.972/0.959/0.965).
WIDE_NOMINAL = 0.95
WIDE_FIT_Q = 0.97
WIDE_WINDOW_DATES = 30
WIDE_MIN_ROWS = 200
# First forecast date the 95% range was published. Its hit rate before this date is a replay of the
# same walk-forward rule on past forecasts, and the site says so.
WIDE_LIVE_FROM = "2026-12-23"

# Ratings stay private until the read passes (docs/research/2026-12-23-skin-ratings-preregistration.md).
RATINGS_PUBLIC = False
MOVERS = 10
# Lists the home page's price filter shows, by tier. Provisional, from the fall replay: weak picks did not lag their
# group above $5. The read's price-group rule decides the final set.
GROUP_LISTS = {1: ("strongest", "weakest"), 2: ("strongest",), 3: ("strongest",)}
PICK_DAYS = 30

# New releases are scored apart: their recent rate can differ a lot from their 30-date one.
RECENT_DATES = 7

HISTORY_DAYS = 90
SPARK_DAYS = 30
# A 7- or 30-day change is shown only when both ends were priced by this many marketplaces; a thinner
# quote moves when one listing does.
CHANGE_MIN_SOURCES = 3


def _day(v) -> date:
    return pd.Timestamp(v).date()


def widen(lo, hi, k):
    """The band [lo, hi] scaled by k in log space about its geometric centre (k = 1 returns it)."""
    lo, hi = np.asarray(lo, dtype=float), np.asarray(hi, dtype=float)
    c = np.sqrt(lo * hi)
    out = c * (lo / c) ** k, c * (hi / c) ** k
    return (float(out[0]), float(out[1])) if out[0].ndim == 0 else out


def _outcome_rows(read: Callable[[str], list], *, new_releases: bool = False) -> list:
    """Scored rows of established items, or of every other item with *new_releases*."""
    cohort = serve_universe.established_sql("i")
    if new_releases:
        cohort = f"NOT coalesce({cohort}, false)"
    return read(
        "SELECT o.forecast_date, o.horizon_days, o.current_price, o.predicted_price_low, "
        "o.predicted_price_high, o.actual_price "
        f"FROM forecast_outcomes o JOIN items i ON i.id = o.item_id AND {cohort} "
        "WHERE o.actual_price IS NOT NULL AND o.current_price >= 1 "
        "AND o.predicted_price_low IS NOT NULL AND o.predicted_price_high IS NOT NULL"
    )


def outcome_frame(rows) -> pd.DataFrame:
    """Scored rows: fd, h, px, lo, hi, y, tier, resolved (fd + h), s (log distance from the band centre
    in band half-widths; NaN where the band or the actual price is not positive), hit (80% band)."""
    df = pd.DataFrame(rows, columns=["fd", "h", "px", "lo", "hi", "y"])
    if df.empty:
        return df.assign(tier=[], resolved=[], s=[], hit=[])
    df["fd"] = [_day(v) for v in df["fd"]]
    df = df[[excluded_forecast_date(v) is None for v in df["fd"]]].copy()
    df["h"] = df["h"].astype(int)
    df["tier"] = [price_tier(float(p)) for p in df["px"]]
    df["resolved"] = [d + pd.Timedelta(days=int(h)) for d, h in zip(df["fd"], df["h"], strict=True)]
    df["resolved"] = [_day(v) for v in df["resolved"]]
    ok = (df["lo"] > 0) & (df["hi"] > df["lo"]) & (df["y"] > 0)
    c = np.sqrt(df["lo"].where(ok) * df["hi"].where(ok))
    df["s"] = np.abs(np.log(df["y"].where(ok) / c)) / np.log(df["hi"].where(ok) / c)
    df["hit"] = (df["y"] >= df["lo"]) & (df["y"] <= df["hi"])
    return df


def _wide_k(s: np.ndarray) -> float:
    """Finite-sample WIDE_FIT_Q quantile of the scores, never below 1 (never narrower than the 80% band)."""
    n = len(s)
    q = min(1.0, np.ceil((n + 1) * WIDE_FIT_Q) / n)
    return max(1.0, float(np.quantile(s, q, method="higher")))


def wide_factors(df: pd.DataFrame, asof: date) -> dict[int, dict]:
    """{h: {tier: k, ..., "pooled": k}} from the last WIDE_WINDOW_DATES forecast dates whose outcomes had
    resolved before *asof*. A tier under WIDE_MIN_ROWS takes the pooled k; a horizon whose pooled cell is
    under WIDE_MIN_ROWS gets no factor, and its items get no 95% range."""
    out: dict[int, dict] = {}
    if df.empty:
        return out
    past = df[(df["resolved"] < asof) & df["s"].notna()]
    for h, g in past.groupby("h"):
        dates = sorted(g["fd"].unique())[-WIDE_WINDOW_DATES:]
        g = g[g["fd"].isin(dates)]
        if len(g) < WIDE_MIN_ROWS:
            continue
        pooled = _wide_k(g["s"].to_numpy())
        cells: dict = {"pooled": pooled}
        for t in TIERS:
            c = g.loc[g["tier"] == t, "s"].to_numpy()
            cells[t] = _wide_k(c) if len(c) >= WIDE_MIN_ROWS else pooled
        out[int(h)] = cells
    return out


def build_items(read: Callable[[str], list]) -> tuple[date | None, list[dict]]:
    """(latest forecast_date, served items >= $1 with their ranges), sorted by name."""
    latest = read("SELECT MAX(forecast_date) AS d FROM item_forecasts")
    if not latest or latest[0].d is None:
        return None, []
    fd = _day(latest[0].d)
    served = dict(serve_universe.served_items(fd, read).values())  # {id: is a new release}
    factors = wide_factors(outcome_frame(_outcome_rows(read)), fd)
    rows = read(
        "SELECT f.item_id, i.name, f.horizon_days, f.price_low, f.price_high, f.current_price "
        "FROM item_forecasts f JOIN items i ON i.id = f.item_id "
        f"WHERE f.forecast_date = '{fd.isoformat()}' AND f.current_price >= 1"
    )
    items: dict[int, dict] = {}
    for r in rows:
        iid = int(r.item_id)
        if iid not in served:
            continue
        it = items.setdefault(
            iid,
            {
                "id": iid,
                "name": r.name,
                "tier": price_tier(float(r.current_price)),
                "current_price": float(r.current_price),
                "ranges": {},
                **({"new_release": True} if served[iid] else {}),
            },
        )
        rng = {"low": float(r.price_low), "high": float(r.price_high)}
        k = factors.get(int(r.horizon_days), {}).get(it["tier"])
        if k is not None and 0 < rng["low"] < rng["high"]:
            lo95, hi95 = widen(rng["low"], rng["high"], k)
            rng.update(low95=round(lo95, 2), high95=round(hi95, 2))
        it["ranges"][str(int(r.horizon_days))] = rng
    return fd, sorted(items.values(), key=lambda x: x["name"])


def _wide_hits(df: pd.DataFrame, h: int, dates: list, on: pd.DataFrame | None = None) -> pd.DataFrame:
    """Rows of horizon *h* on *dates* with hit95: each date's 95% range uses only the factors that
    were known on that date (walk-forward). Rows whose date had no factor are dropped. *on* scores other
    rows with the factors of *df*, which is how new releases are served."""
    on = df if on is None else on
    parts = []
    for d in dates:
        k = wide_factors(df[df["h"] == h], d).get(h)
        if not k:
            continue
        today = on[(on["h"] == h) & (on["fd"] == d) & on["s"].notna()]
        kk = today["tier"].map(lambda t, k=k: k.get(t, k["pooled"]))
        parts.append(today.assign(hit95=today["s"] <= kk))
    return pd.concat(parts) if parts else on.iloc[0:0].assign(hit95=[])


def new_release_record(established: pd.DataFrame, new: pd.DataFrame, window_dates: int, min_rows: int) -> dict | None:
    """The h=3 hit rates of new releases, all price groups together: over the last *window_dates* scored
    dates, over the last RECENT_DATES, and for the 95% range. None while there are too few rows."""
    h = min(serve_universe.YOUNG_SERVED_HORIZONS)
    g = new[new["h"] == h]
    dates = sorted(g["fd"].unique())[-window_dates:]
    w = g[g["fd"].isin(dates)]
    recent = w[w["fd"].isin(dates[-RECENT_DATES:])]
    if len(w) < min_rows:
        return None
    wide = _wide_hits(established, h, dates, on=new)

    def rate(hits: pd.Series) -> float | None:
        return round(float(hits.mean()), 4) if len(hits) >= min_rows else None

    return {
        "horizon": h,
        "start": dates[0].isoformat(),
        "end": dates[-1].isoformat(),
        "hit_rate": rate(w["hit"]),
        "hit_rate_95": rate(wide["hit95"]),
        "recent_dates": RECENT_DATES,
        "recent_hit_rate": rate(recent["hit"]),
    }


def build_accuracy(read: Callable[[str], list], window_dates: int = 30, min_rows: int = 200) -> dict:
    """Dollar-basis hit rate (low <= actual <= high) on scored rows >= $1 from established items, and the
    walk-forward hit rate of the 95% range on the same window."""
    df = outcome_frame(_outcome_rows(read))
    by_tier: dict[str, dict[str, float | None]] = {str(h): {str(k): None for k in TIERS} for h in HORIZONS}
    by_tier_95: dict[str, dict[str, float | None]] = {str(h): {str(k): None for k in TIERS} for h in HORIZONS}
    weekly: list[dict] = []
    windows: dict[str, dict[str, str] | None] = {str(h): None for h in HORIZONS}
    if not df.empty:
        for h, g in df.groupby("h"):
            if str(int(h)) not in by_tier:
                continue
            recent = sorted(g["fd"].unique())[-window_dates:]
            w = g[g["fd"].isin(recent)]
            windows[str(int(h))] = {"start": recent[0].isoformat(), "end": recent[-1].isoformat()}
            for k, c in w.groupby("tier"):
                if str(int(k)) in by_tier[str(int(h))] and len(c) >= min_rows:
                    by_tier[str(int(h))][str(int(k))] = round(float(c["hit"].mean()), 4)
            for k, c in _wide_hits(df, int(h), recent).groupby("tier"):
                if str(int(k)) in by_tier_95[str(int(h))] and len(c) >= min_rows:
                    by_tier_95[str(int(h))][str(int(k))] = round(float(c["hit95"].mean()), 4)
        df["week"] = [(pd.Timestamp(v) - pd.Timedelta(days=pd.Timestamp(v).weekday())).date() for v in df["fd"]]
        for (wk, h), c in df.groupby(["week", "h"]):
            if len(c) >= min_rows:
                weekly.append({"week": wk.isoformat(), "horizon": int(h), "hit_rate": round(float(c["hit"].mean()), 4)})
        weekly.sort(key=lambda x: (x["week"], x["horizon"]))
    return {
        "window_dates": window_dates,
        "windows": windows,
        "by_tier": by_tier,
        "by_tier_95": by_tier_95,
        "wide": {"nominal": WIDE_NOMINAL, "live_from": WIDE_LIVE_FROM},
        "weekly": weekly,
        "new_releases": new_release_record(
            df, outcome_frame(_outcome_rows(read, new_releases=True)), window_dates, min_rows
        ),
    }


def add_ratings(items: list[dict], log: pd.DataFrame, fd: date) -> dict | None:
    """Put each item's rating for *fd* on it and return movers.json: {"all" or tier: {list name: items}}.
    None when that night was not rated. A tier's lists are the top and bottom 10% of that tier alone."""
    from scripts import item_ratings_read as rr

    today = log[pd.to_datetime(log["forecast_date"]) == pd.Timestamp(fd)]
    if today.empty:
        return None
    place = today["rank_pct"].rank(ascending=False, method="first").astype(int)
    ratings = {
        n: {"label": r, "place": int(k), "of": len(today)}
        for n, r, k in zip(today["item_slug"], today["rating"], place, strict=True)
    }
    rows = {}
    for it in items:
        if it["name"] in ratings:
            it["rating"] = ratings[it["name"]]
            rows[it["name"]] = {k: it[k] for k in ("id", "name", "tier", "current_price")}

    def lists(p: pd.DataFrame, keep: tuple[str, ...]) -> dict[str, list[dict]]:
        p = p.sort_values("rank_pct", ascending=False)
        picked = {"strongest": p[p["rank_pct"] > rr.TOP], "weakest": p[p["rank_pct"] <= rr.BOTTOM].iloc[::-1]}
        return {k: [rows[n] for n in picked[k]["item_slug"] if n in rows][:MOVERS] for k in keep}

    out = {"all": lists(today, ("strongest", "weakest"))}
    for tier, keep in GROUP_LISTS.items():
        group = rr.in_group(today, tier)
        if len(group):
            out[str(tier)] = lists(group, keep)
    return out


def build_picks(log: pd.DataFrame, official: pd.DataFrame, ids: dict[str, int]) -> dict:
    """Every strong and weak pick of the last PICK_DAYS finished days, with the market's move beside it.
    The daily figures come from the read's own scorer, so the page cannot drift from the test."""
    from scripts import item_ratings_read as rr

    day, made = pd.to_datetime(log["forecast_date"]), pd.to_datetime(log["created_at"])
    p = log.assign(forecast_date=day)[made < day + pd.Timedelta(rr.MAX_LOG_DELAY_DAYS, "D")]
    p = p.merge(official, on=["item_slug", "forecast_date"], how="left")
    days = sorted(p.loc[p["official"].notna(), "forecast_date"].unique())[-PICK_DAYS:]
    if not days:
        return {"days": [], "summary": None, "groups": {}}
    p = p[p["forecast_date"].isin(days)]
    by_group = {str(tier): rr.per_day(rr.in_group(p, tier), "official") for tier in GROUP_LISTS}
    p = p[p["official"].notna()]
    t = rr.per_day(p, "official")
    out = []
    for d, row in t.iloc[::-1].iterrows():
        g = p[p["forecast_date"] == d].sort_values("rank_pct", ascending=False)
        picks = {
            side: [
                {"id": ids.get(n), "name": n, "price": round(float(c), 2), "move": round(float(m), 4)}
                for n, c, m in zip(q["item_slug"], q["current_price"], q["official"], strict=True)
            ]
            for side, q in (("strong", g[g["rating"] == "strong"]), ("weak", g[g["rating"] == "weak"].iloc[::-1]))
        }
        figures = {k: round(float(row[k]), 4) for k in ("beat", "top", "market", "bottom")}
        out.append({"date": pd.Timestamp(d).date().isoformat(), **figures, **picks})
    mean = {k: round(float(t[k].mean()), 4) for k in ("beat", "top", "market", "bottom")}
    return {
        "days": out,
        "summary": {"n_days": len(t), "days_won": int((t["spread"] > 0).sum()), **mean},
        "groups": {
            k: {"n_days": len(g), "beat": round(float(g["beat"].mean()), 4)} for k, g in by_group.items() if len(g)
        },
    }


def voted_history(rows_sql: str, fd: date) -> dict[str, tuple[list, list]]:
    """{name: (prices, sources)}, each HISTORY_DAYS long and ending at *fd*, from rows of
    (item_id, date, price, volume, source): the forecaster's vote, then its 3-day anchor median."""
    import duckdb
    from models.forecaster import ItemForecaster

    v = duckdb.sql(ItemForecaster._multi_source_voting_sql(rows_sql) + " ORDER BY item_id, date").df()
    if v.empty:
        return {}
    v["date"] = pd.to_datetime(v["date"])
    v["anchor"] = ItemForecaster._rolling_anchor_prices(v)
    v["ago"] = (pd.Timestamp(fd) - v["date"]).dt.days
    out: dict[str, tuple[list, list]] = {}
    for name, ago, price, k in zip(v["item_id"], v["ago"], v["anchor"], v["n_ask_sources"], strict=True):
        if 0 <= ago < HISTORY_DAYS:
            prices, sources = out.setdefault(name, ([None] * HISTORY_DAYS, [0] * HISTORY_DAYS))
            prices[HISTORY_DAYS - 1 - ago] = round(float(price), 2)
            sources[HISTORY_DAYS - 1 - ago] = int(k)
    return out


def load_history(fd: date, names: list[str], archive_dir: Path | None = None) -> dict[str, tuple[list, list]]:
    """voted_history over the price archive for *names*. A missing archive raises: publishing a site of
    empty charts would look like a green run."""
    import duckdb
    from db.archive import price_files, prices_relation
    from models.item_parser import historical_fallback_sql_filter, stale_lookback_days

    price_files(archive_dir)
    if not names:
        return {}
    relation = prices_relation(
        duckdb.connect(), archive_dir, columns=["item_slug", "day", "mean_price", "volume", "source"]
    )
    # Extra days ahead of the window: the frozen-feed rule needs a run-up.
    start = fd - timedelta(days=HISTORY_DAYS + stale_lookback_days())
    wanted = ", ".join("'" + n.replace("'", "''") + "'" for n in names)
    return voted_history(
        f"SELECT item_slug AS item_id, CAST(day AS DATE) AS date, TRY_CAST(mean_price AS DOUBLE) AS price, "
        f"TRY_CAST(volume AS DOUBLE) AS volume, source FROM {relation} "
        f"WHERE CAST(day AS DATE) BETWEEN DATE '{start}' AND DATE '{fd}' AND item_slug IN ({wanted}) "
        f"AND {historical_fallback_sql_filter()} AND TRY_CAST(mean_price AS DOUBLE) > 0",
        fd,
    )


def change_pct(history: tuple[list, list], days: int) -> float | None:
    prices, sources = history
    a, b = -1 - days, -1
    if not (prices[a] and prices[b] and min(sources[a], sources[b]) >= CHANGE_MIN_SOURCES):
        return None
    return round((prices[b] / prices[a] - 1) * 100, 1)


def _base_name(name: str) -> str:
    return name.replace("StatTrak™ ", "").replace("Souvenir ", "").rsplit(" (", 1)[0]


def load_images(path: Path | None) -> dict[str, dict]:
    """{name: {"img", "color" (rarity)}} from CSGO-API's all.json. A missing or unreadable file means no pictures."""
    if path is None:
        return {}
    try:
        entries = json.loads(Path(path).read_text()).values()
        out: dict[str, dict] = {}
        for e in entries:
            if e.get("image"):
                for key in (e.get("market_hash_name"), e.get("name")):
                    if key:
                        out.setdefault(key, {"img": e["image"], "color": (e.get("rarity") or {}).get("color")})
        return out
    except (OSError, ValueError, AttributeError) as err:
        print(f"export_site: no item images: {err}", file=sys.stderr)
        return {}


def write_site_data(
    out_dir: Path,
    read: Callable[[str], list],
    ratings: tuple[pd.DataFrame, pd.DataFrame] | None = None,
    history: Callable[[date, list[str]], dict] | None = None,
    images: dict[str, dict] | None = None,
) -> dict[str, int]:
    """Write every file into a temp dir, then swap it over *out_dir*. Raises when there is nothing to show.
    *ratings* is (log, official moves); without it no file mentions a rating."""
    fd, items = build_items(read)
    if fd is None or not items:
        raise RuntimeError("no forecasts")
    extra = {}
    if ratings is not None:
        log, official = ratings
        movers = add_ratings(items, log, fd)
        if movers:
            extra["movers.json"] = movers
        extra["picks.json"] = build_picks(log, official, {it["name"]: it["id"] for it in items})
    acc = build_accuracy(read)
    rated = stability.rated(read)
    acc["stability"] = stability.record(rated)
    today = rated[rated["fd"] == fd]
    labels = dict(zip(today["item_id"].astype(int), today["label"], strict=True))
    for it in items:
        it["stability"] = labels.get(it["id"])
    hist = history(fd, [it["name"] for it in items]) if history else {}
    images = images or {}
    blank = ([None] * HISTORY_DAYS, [0] * HISTORY_DAYS)
    out_dir = Path(out_dir)
    out_dir.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=".site-data-", dir=out_dir.parent))
    try:
        (tmp / "item").mkdir()
        meta = {
            "forecast_date": fd.isoformat(),
            "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "n_items": len(items),
            **({"ratings": True} if ratings is not None else {}),
        }
        (tmp / "meta.json").write_text(json.dumps(meta))
        index = []
        for it in items:
            h = hist.get(it["name"], blank)
            week = it["ranges"].get("7")
            art = images.get(it["name"]) or images.get(_base_name(it["name"])) or {}
            it["img"], it["color"] = art.get("img"), art.get("color")
            it["c7"], it["c30"] = change_pct(h, 7), change_pct(h, 30)
            row = {k: it[k] for k in ("id", "name", "tier", "current_price", "img", "color", "c7", "c30", "stability")}
            row["range7"] = [week["low"], week["high"]] if week else None
            row["spark"] = h[0][-SPARK_DAYS:]
            index.append(row)
        (tmp / "items.json").write_text(json.dumps(index, ensure_ascii=False))
        for it in items:
            (tmp / "item" / f"{it['id']}.json").write_text(
                json.dumps(
                    {**it, "forecast_date": fd.isoformat(), "history": hist.get(it["name"], blank)[0]},
                    ensure_ascii=False,
                )
            )
        (tmp / "accuracy.json").write_text(json.dumps(acc))
        for name, body in extra.items():
            (tmp / name).write_text(json.dumps(body, ensure_ascii=False))
        if out_dir.exists():
            shutil.rmtree(out_dir)
        os.replace(tmp, out_dir)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    cells = sum(v is not None for row in acc["by_tier"].values() for v in row.values())
    return {"items": len(items), "accuracy_cells": cells}


def load_ratings() -> tuple[pd.DataFrame, pd.DataFrame]:
    from db import parquet

    from scripts import item_ratings, item_ratings_read

    root = parquet.OPS_DIR.parent
    return item_ratings.read_log(root), item_ratings_read.official_move(root)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--preview-ratings", action="store_true", help="local preview only: write the private ratings")
    ap.add_argument("--images", type=Path, help="CSGO-API all.json, for item pictures")
    args = ap.parse_args(argv)
    from db import ops_store

    read = ops_store.reader(("item_forecasts", "forecast_outcomes", "items"))
    try:
        ratings = load_ratings() if RATINGS_PUBLIC or args.preview_ratings else None
        counts = write_site_data(args.out, read, ratings, load_history, load_images(args.images))
    except (RuntimeError, FileNotFoundError) as e:
        print(f"export_site: {e}; previous output left in place", file=sys.stderr)
        return 1
    print(f"export_site: {counts}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
