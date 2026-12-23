import json

import pandas as pd
import scripts.ingest_catalysts as ing

from tests.test_catalyst_calendar import COLL, CRATES, FRAME_SLUGS, POST_A


def _patch(monkeypatch, news):
    monkeypatch.setattr(ing, "fetch_news", lambda cache_dir, offline=False: news)
    monkeypatch.setattr(ing, "fetch_crates", lambda cache_dir, offline=False: {"collections": COLL, "crates": CRATES})
    monkeypatch.setattr(ing, "universe_slugs", lambda archive_dir: FRAME_SLUGS)


def test_ingest_zero_tags_exits_1(tmp_path, monkeypatch):
    _patch(monkeypatch, [])
    assert ing.main(["--archive-dir", str(tmp_path), "--offline"]) == 1
    assert not (tmp_path / "catalyst-tags.parquet").exists()


def test_ingest_writes_both_files_and_counts(tmp_path, monkeypatch, capsys):
    _patch(monkeypatch, [POST_A])
    assert ing.main(["--archive-dir", str(tmp_path), "--offline"]) == 0
    counts = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    tags = pd.read_parquet(tmp_path / "catalyst-tags.parquet")
    assert counts["tags"] == len(tags) > 0 and counts["events"] > 0
    assert (tmp_path / "catalyst-events.parquet").exists()


def test_dry_run_writes_nothing(tmp_path, monkeypatch):
    _patch(monkeypatch, [POST_A])
    assert ing.main(["--archive-dir", str(tmp_path), "--offline", "--dry-run"]) == 0
    assert list(tmp_path.iterdir()) == []
