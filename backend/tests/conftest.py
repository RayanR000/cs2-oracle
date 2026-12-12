"""Shared test fixtures for the backend test suite.

`_hermetic_ops_dir` and `_hermetic_archive` are autouse; the others are opt-in -- tests that need them
request them by name in their function signature.
"""

import pytest
from models.forecaster import ItemForecaster

from tests._rows import PartitionSession


@pytest.fixture(autouse=True)
def _hermetic_ops_dir(monkeypatch, tmp_path_factory):
    """Point ``db.parquet.OPS_DIR`` at an empty temp dir for every test.

    Since the Phase 1.2 dual-write, every DB writer also writes the monthly ops partitions, so
    a test that exercises a writer without redirecting ``OPS_DIR`` would land rows in the real,
    gitignored ``price-archive/ops``. Tests that set ``OPS_DIR`` themselves still win.
    """
    monkeypatch.setattr("db.parquet.OPS_DIR", tmp_path_factory.mktemp("ops"))


@pytest.fixture()
def allow_closed_writes(monkeypatch):
    """The tests' dates sit in closed months, so let every partition write touch one."""
    import db.ops_partitions as parts

    for name in ("upsert", "replace"):
        real = getattr(parts, name)

        def write(*args, _real=real, **kwargs):
            kwargs["allow_closed"] = True
            return _real(*args, **kwargs)

        monkeypatch.setattr(parts, name, write)


@pytest.fixture()
def session(allow_closed_writes, monkeypatch):
    """A `tests._rows.PartitionSession` over the hermetic ops dir.

    `add` + `commit` write the partitions; `query` reads them back, so it also sees what the
    code under test wrote.
    """
    import db.ops_store as store

    s = PartitionSession()
    real = store.connect

    def connect(root=None, tables=store.TABLES):
        s.sync()
        return real(root, tables)

    monkeypatch.setattr(store, "connect", connect)
    s.sync()
    yield s
    s.close()


@pytest.fixture(autouse=True)
def _hermetic_archive(monkeypatch, tmp_path_factory):
    """Point every ItemForecaster's ``archive_dir`` at an empty temp dir.

    The default is the real, gitignored ``price-archive/``. CI has no checkout
    of it, but a local run read its sidecars on every ``engineer_features``
    call (~3 s each), so local and CI ran different code paths. Tests that
    need an archive build one and assign ``archive_dir`` after construction,
    which still wins.
    """
    original = ItemForecaster.__init__

    def init(self, *args, **kwargs):
        original(self, *args, **kwargs)
        self.archive_dir = tmp_path_factory.mktemp("price-archive")

    monkeypatch.setattr(ItemForecaster, "__init__", init)


@pytest.fixture
def mock_forecaster(tmp_path):
    """An ItemForecaster backed by a MagicMock db_session.

    ``model_dir`` points at a disposable tmp_path so that save/load tests
    never clobber the real ``models/saved_models/`` directory.
    """
    return ItemForecaster(
        serving_reads=True,
        model_dir=str(tmp_path / "saved_models"),
    )
