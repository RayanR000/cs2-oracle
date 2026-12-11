"""The nightly paper-trading step must ride the forecast push and must never block it."""

from __future__ import annotations

from pathlib import Path

import yaml

WORKFLOW = Path(__file__).resolve().parents[2] / ".github" / "workflows" / "price-forecast.yml"


def _steps() -> list[dict]:
    wf = yaml.safe_load(WORKFLOW.read_text())
    return wf["jobs"]["forecast"]["steps"]


def test_papertrade_step_precedes_publish_and_never_blocks():
    steps = _steps()
    names = [s.get("name") for s in steps]
    assert "Paper trading (daily accounts)" in names
    i, publish = names.index("Paper trading (daily accounts)"), names.index("Publish updated archive (flat history)")
    assert i < publish
    step = steps[i]
    assert step["continue-on-error"] is True
    assert "scripts/run_papertrade.py" in step["run"]
    assert "../archive/price-archive" in step["run"]
    assert step["working-directory"] == "./backend"
