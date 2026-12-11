"""Paper-trading state: monthly Parquet partitions under `<out_dir>/paper_trading/`.

Own writer, modelled on `collectors/steam_listings.write_rows`, not the Postgres-shaped
`db/ops_partitions.SPECS`. Every write merges on a key (later wins), so re-running a date leaves
the ledger unchanged. Replay and local runs pass a scratch `out_dir`; CI passes the archive's
`ops` directory. Docs: docs/specs/2026-12-10-paper-trader-design.md.

Tables (key; month column):
  equity     (account, day);                       month of day
  trades     (account, item, opened, closed);      month of closed
  orders     (account, day, item, side);           month of day   -- pending at the close of day
  positions  (account, day, item);                 month of day   -- open book at the close of day
  accounts   (account);                            one file; first row per account is kept, so
                                                   the config hash a strategy was frozen under
                                                   never moves
"""

from __future__ import annotations

import os
import warnings
from datetime import date
from pathlib import Path

import pandas as pd

from papertrade.engine import Account

COLUMNS: dict[str, list[str]] = {
    "equity": ["account", "day", "cash", "positions_value", "equity", "n_positions", "config_hash"],
    "trades": ["account", "item", "opened", "closed", "cost", "proceeds", "days"],
    "orders": ["account", "day", "item", "side", "limit", "expires"],
    "positions": ["account", "day", "item", "qty", "cost", "opened", "last_mid"],
    "accounts": ["account", "config_hash", "first_day", "frozen_on"],
}
KEYS: dict[str, list[str]] = {
    "equity": ["account", "day"],
    "trades": ["account", "item", "opened", "closed"],
    "orders": ["account", "day", "item", "side"],
    "positions": ["account", "day", "item"],
    "accounts": ["account"],
}
_MONTH_COL = {"equity": "day", "trades": "closed", "orders": "day", "positions": "day"}


def _dir(out_dir: Path) -> Path:
    return Path(out_dir) / "paper_trading"


def _files(out_dir: Path, table: str) -> list[Path]:
    d = _dir(out_dir)
    if table == "accounts":
        return [d / "accounts.parquet"] if (d / "accounts.parquet").exists() else []
    return sorted(d.glob(f"{table}-????-??.parquet"))


def read_table(out_dir: Path, table: str) -> pd.DataFrame:
    """Every stored row of `table`; an empty frame with the right columns when nothing exists."""
    files = _files(out_dir, table)
    if not files:
        return pd.DataFrame(columns=COLUMNS[table])
    return pd.concat([pd.read_parquet(f) for f in files], ignore_index=True)[COLUMNS[table]]


def _write(path: Path, frame: pd.DataFrame) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".parquet.tmp")
    frame.to_parquet(tmp, compression="zstd", index=False)
    os.replace(tmp, path)


def _concat(*frames: pd.DataFrame) -> pd.DataFrame:
    # pandas warns when a frame has an all-NA column (limit / expires on market orders); the
    # result dtype it warns about is the one we want, so silence only that message.
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", FutureWarning)
        return pd.concat(frames, ignore_index=True)


def _merge(out_dir: Path, table: str, frame: pd.DataFrame, *, keep: str = "last") -> int:
    """Upsert `frame` into the table's month files; returns the rows written for the call."""
    if frame.empty:
        return 0
    frame = frame[COLUMNS[table]]
    if table == "accounts":
        path = _dir(out_dir) / "accounts.parquet"
        merged = frame
        if path.exists():
            merged = _concat(pd.read_parquet(path), frame)
        merged = merged.drop_duplicates(KEYS[table], keep="first")
        _write(path, merged.reset_index(drop=True))
        return len(frame)
    months = pd.to_datetime(frame[_MONTH_COL[table]]).dt.strftime("%Y-%m")
    for month, part in frame.groupby(months):
        path = _dir(out_dir) / f"{table}-{month}.parquet"
        merged = part
        if path.exists():
            merged = _concat(pd.read_parquet(path), part)
        merged = merged.drop_duplicates(KEYS[table], keep=keep)
        _write(path, merged.reset_index(drop=True))
    return len(frame)


def write_day(out_dir: Path, day: date, accounts: dict[str, Account], frozen: dict[str, str]) -> dict[str, int]:
    """Write one day's state for every account; `frozen` maps account name to its config hash."""
    eq, tr, od, po, ac = [], [], [], [], []
    for name, a in accounts.items():
        h = frozen[name]
        value = a.equity() - a.cash
        eq.append((name, day, a.cash, value, a.cash + value, len(a.positions), h))
        ac.append((name, h, day, day))
        for t in a.trades:
            tr.append((name, t.item, t.opened, t.closed, t.cost, t.proceeds, t.days))
        for o in a.pending:
            od.append((name, day, o.item, o.side, o.limit, o.expires))
        for p in a.positions.values():
            po.append((name, day, p.item, p.qty, p.cost, p.opened, a.last_mid.get(p.item)))

    def frame(rows: list, table: str) -> pd.DataFrame:
        return pd.DataFrame(rows, columns=COLUMNS[table])

    # `accounts` keeps its first row per account (the frozen hash); the rest overwrite.
    _merge(out_dir, "accounts", frame(ac, "accounts"))
    return {
        "paper_equity_rows": _merge(out_dir, "equity", frame(eq, "equity")),
        "paper_trade_rows": _merge(out_dir, "trades", frame(tr, "trades")),
        "paper_order_rows": _merge(out_dir, "orders", frame(od, "orders")),
        "paper_position_rows": _merge(out_dir, "positions", frame(po, "positions")),
    }
