"""Seed and read the ops partitions the way the old SQLite ORM tests did.

Production state lives only in the Parquet partitions (`db/ops_partitions.py`); there is no SQL
schema. A test builds rows with the model classes here, `session.add`s them and `commit`s, which
writes the partitions. `session.query(Model)` reads the partitions back, so it also sees what the
code under test wrote. `.filter_by`, `.one`, `.first`, `.all`, `.count` and `.delete` are all it
supports -- enough for the tests; this is not an ORM.
"""

from __future__ import annotations

import datetime as dt
import math
import shutil
from datetime import UTC, datetime
from typing import ClassVar

import duckdb
import pandas as pd
from db import ops_partitions
from db.ops_partitions import SPECS


def utcnow_naive() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


class Row:
    """One partition row. Attributes are the table's partition columns plus whatever the test sets."""

    table: str = ""
    defaults: ClassVar[dict] = {}

    def __init__(self, **kw):
        for col, default in self.defaults.items():
            kw.setdefault(col, default() if callable(default) else default)
        for col in SPECS[self.table].columns if self.table in SPECS else ():
            kw.setdefault(col, None)
        self.__dict__.update(kw)

    def __repr__(self):
        return f"{type(self).__name__}({self.__dict__})"


class Item(Row):
    table = "items"
    defaults: ClassVar[dict] = {
        "created_at": utcnow_naive,
        "updated_at": utcnow_naive,
        "is_backfilled": 0,
        "is_trainable": 0,
    }


class ItemForecast(Row):
    table = "item_forecasts"
    defaults: ClassVar[dict] = {"created_at": utcnow_naive}


class ForecastOutcome(Row):
    table = "forecast_outcomes"
    defaults: ClassVar[dict] = {"direction_correct": 0, "evaluated_at": utcnow_naive}


class ForecastCandidate(Row):
    table = "forecast_candidates"
    defaults: ClassVar[dict] = {"created_at": utcnow_naive}


class ForecastCandidateOutcome(Row):
    table = "forecast_candidate_outcomes"


class PredictionAccuracy(Row):
    """Read-only: the backtest writes `ops/prediction_accuracy.parquet`; no test seeds it."""

    table = "prediction_accuracy"


MODELS = (Item, ItemForecast, ForecastOutcome, ForecastCandidate, ForecastCandidateOutcome)
_ORDER = [m.table for m in MODELS]


def _value(sql_type: str, v):
    if v is None or v is pd.NaT or (isinstance(v, float) and math.isnan(v)):
        return None
    if sql_type == "DATE":
        return v.date() if isinstance(v, dt.datetime) or hasattr(v, "to_pydatetime") else v
    if sql_type.startswith("TIMESTAMP"):
        return v.to_pydatetime() if hasattr(v, "to_pydatetime") else v
    return v.item() if hasattr(v, "item") else v


def _read(table: str, root=None) -> list[dict]:
    if table == "prediction_accuracy":
        path = ops_partitions.ops_dir(root) / "prediction_accuracy.parquet"
        files = [path] if path.exists() else []
        types: dict[str, str] = {}
    else:
        files = ops_partitions.month_files(table, root)
        types = SPECS[table].columns
    if not files:
        return []
    con = duckdb.connect()
    try:
        frame = con.execute(f"SELECT * FROM read_parquet({[str(f) for f in files]}, union_by_name = true)").df()
    finally:
        con.close()
    if "pg_deleted" in frame.columns:
        frame = frame[~frame["pg_deleted"].fillna(False).astype(bool)]
    return [{c: _value(types.get(c, ""), v) for c, v in r.items()} for r in frame.astype(object).to_dict("records")]


class Query:
    def __init__(self, session: PartitionSession, model: type[Row], equals: dict | None = None):
        self._session, self._model, self._equals = session, model, equals or {}

    def filter_by(self, **kw) -> Query:
        return Query(self._session, self._model, {**self._equals, **kw})

    def _rows(self) -> list[Row]:
        out = []
        for r in _read(self._model.table, self._session.root):
            if all(r.get(k) == v for k, v in self._equals.items()):
                obj = self._model.__new__(self._model)
                obj.__dict__.update(r)
                self._session._loaded.append((obj, dict(r)))
                out.append(obj)
        return out

    def all(self) -> list[Row]:
        return self._rows()

    def count(self) -> int:
        return len(self._rows())

    def first(self) -> Row | None:
        rows = self._rows()
        return rows[0] if rows else None

    def one(self) -> Row:
        rows = self._rows()
        if len(rows) != 1:
            raise AssertionError(f"{self._model.table}: expected exactly one row, found {len(rows)}")
        return rows[0]

    def delete(self) -> None:
        keep = [
            r
            for r in Query(self._session, self._model)._rows()
            if not all(r.__dict__.get(k) == v for k, v in self._equals.items())
        ]
        self._session.drop(self._model.table)
        self._session.add_all(keep)
        self._session.commit()


def _empty(table: str, root=None) -> None:
    """An empty typed partition: a reader raises MissingTable for a table with no files at all."""
    spec = SPECS[table]
    d = ops_partitions.ops_dir(root)
    path = d / f"{table}.parquet" if spec.part_col is None else d / table / "1970-01.parquet"
    path.parent.mkdir(parents=True, exist_ok=True)
    cols = ", ".join(f"CAST(NULL AS {t}) AS {c}" for c, t in spec.columns.items())
    con = duckdb.connect()
    try:
        con.execute(f"COPY (SELECT {cols} WHERE false) TO '{path}' (FORMAT PARQUET)")
    finally:
        con.close()


class PartitionSession:
    def __init__(self, root=None):
        self.root = root
        self._pending: list[Row] = []
        self._loaded: list[tuple[Row, dict]] = []  # rows read back, to notice an edit before commit
        self._log: list[Row] = []  # every row ever committed, replayed if a test moves OPS_DIR
        self._written_to = None
        self.ensure_on_connect = True

    def sync(self) -> None:
        """Make the current ops dir hold what the test seeded. A test may point `OPS_DIR` somewhere
        new after seeding; the rows follow it, as the old SQLite mirror did on every connect."""
        here = ops_partitions.ops_dir(self.root)
        if self._written_to is not None and here != self._written_to and self._log:
            self._written_to = here
            self._write(self._log)
        self._written_to = here
        if self.ensure_on_connect:
            self._ensure_tables()

    def expire_all(self) -> None:
        """Nothing is cached: every query reads the partitions."""

    def remove(self, table: str) -> None:
        """Delete a table's partition files, so a reader finds it missing."""
        self.drop(table)
        d = ops_partitions.ops_dir(self.root)
        target = d / f"{table}.parquet" if SPECS[table].part_col is None else d / table
        if target.is_dir():
            shutil.rmtree(target)
        else:
            target.unlink(missing_ok=True)

    def _ensure_tables(self) -> None:
        for table in _ORDER:
            if not ops_partitions.month_files(table, self.root):
                _empty(table, self.root)

    def add(self, obj: Row) -> None:
        self._pending.append(obj)

    def add_all(self, objs) -> None:
        self._pending.extend(objs)

    def query(self, model: type[Row]) -> Query:
        self.sync()
        return Query(self, model)

    def drop(self, table: str) -> None:
        d = ops_partitions.ops_dir(self.root)
        spec = SPECS[table]
        target = d / f"{table}.parquet" if spec.part_col is None else d / table
        if target.is_dir():
            shutil.rmtree(target)
        else:
            target.unlink(missing_ok=True)
        self._log = [o for o in self._log if o.table != table]
        _empty(table, self.root)

    def _next_id(self, table: str, taken: set[int]) -> int:
        top = max([r["id"] for r in _read(table, self.root) if r.get("id") is not None] + list(taken) + [0])
        return top + 1

    def commit(self) -> None:
        pending, self._pending = self._pending, []
        loaded, self._loaded = self._loaded, []
        edited = [o for o, snap in loaded if o.__dict__ != snap and not any(o is p for p in pending)]
        pending = pending + edited
        self.sync()
        self._log.extend(pending)
        self._write(pending)

    def _write(self, pending: list[Row]) -> None:
        self._ensure_tables()
        by_table: dict[str, list[Row]] = {}
        for obj in pending:
            by_table.setdefault(obj.table, []).append(obj)
        for table in _ORDER:
            objs = by_table.get(table)
            if not objs:
                continue
            spec = SPECS[table]
            if "id" in spec.columns:
                taken = {o.id for o in objs if getattr(o, "id", None) is not None}
                for o in objs:
                    if getattr(o, "id", None) is None:
                        o.id = self._next_id(table, taken)
                        taken.add(o.id)
            frame = pd.DataFrame([{c: getattr(o, c, None) for c in spec.columns} for o in objs])
            if table == "forecast_candidate_outcomes":
                dates = {c["id"]: c["forecast_date"] for c in _read("forecast_candidates", self.root)}
                frame["_part"] = [dates[o.candidate_id] for o in objs]
            ops_partitions.upsert(table, frame, allow_closed=True, root=self.root)

    flush = commit

    def close(self) -> None:
        self._pending = []
