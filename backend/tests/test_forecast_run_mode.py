"""The scheduled forecast retrains once a week, even when Monday's run starts late."""

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from scripts.forecast_run_mode import run_mode

WORKFLOW = Path(__file__).resolve().parents[2] / ".github" / "workflows" / "price-forecast.yml"


def _artifact(tmp_path, trained_at):
    (tmp_path / "model.txt").write_text("booster")
    (tmp_path / "meta.json").write_text(json.dumps({"trained_at": trained_at}))
    return tmp_path


@pytest.mark.parametrize(
    ("trained_at", "now", "expected"),
    [
        # Monday 12-28's run started Tuesday 01:54: still retrains.
        ("2026-12-22 20:28:00+00:00", datetime(2026, 12, 29, 1, 54, tzinfo=UTC), "full"),
        # Sunday's run is still last week.
        ("2026-12-22 20:28:00+00:00", datetime(2026, 12, 27, 23, 2, tzinfo=UTC), "predict-only"),
        # Already retrained this week.
        ("2026-12-29 01:54:00+00:00", datetime(2026, 12, 29, 23, 36, tzinfo=UTC), "predict-only"),
        # An on-time Monday run, one week after the last one.
        ("2026-12-14 23:30:00+00:00", datetime(2026, 12, 21, 23, 20, tzinfo=UTC), "full"),
    ],
)
def test_weekly_retrain(tmp_path, trained_at, now, expected):
    assert run_mode(_artifact(tmp_path, trained_at), now) == expected


def test_retrains_without_a_usable_artifact(tmp_path):
    now = datetime(2026, 12, 29, tzinfo=UTC)
    assert run_mode(tmp_path, now) == "full"
    (tmp_path / "model.txt").write_text("booster")
    assert run_mode(tmp_path, now) == "full"
    (tmp_path / "meta.json").write_text("{}")
    assert run_mode(tmp_path, now) == "full"


def test_workflow_picks_mode_after_restoring_the_model():
    text = WORKFLOW.read_text()
    assert text.index("Restore trained models") < text.index("scripts/forecast_run_mode.py")
    assert "date +%u" not in text
