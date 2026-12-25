"""Runs the Aggregator's `guard` script with stubbed `date`, `gh` and `sleep`."""

import json
import os
import shutil
import subprocess
from datetime import UTC, datetime
from pathlib import Path

import pytest
import yaml

WORKFLOW = Path(__file__).resolve().parents[2] / ".github/workflows/aggregator-update.yml"

pytestmark = pytest.mark.skipif(not shutil.which("jq"), reason="needs jq")


def _run(tmp_path, now, runs, api_fails=False):
    script = yaml.safe_load(WORKFLOW.read_text())["jobs"]["guard"]["steps"][0]["run"]
    epoch = int(datetime.fromisoformat(now).replace(tzinfo=UTC).timestamp())
    (tmp_path / "runs.json").write_text(json.dumps({"workflow_runs": runs}))
    api = "exit 1" if api_fails else f'jq "$4" "{tmp_path}/runs.json"'
    stubs = {
        "date": f"echo {epoch}",
        "sleep": f'echo "sleep $1" >> "{tmp_path}/log"',
        "gh": f'if [ "$1" = api ]; then {api}; else echo cancel >> "{tmp_path}/log"; fi',
    }
    for name, body in stubs.items():
        (tmp_path / name).write_text(f"#!/bin/bash\n{body}\n")
        (tmp_path / name).chmod(0o755)
    env = {**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}", "REPO": "o/r", "RUN_ID": "100"}
    subprocess.run(["bash", "-eo", "pipefail", "-c", script], env=env, check=True)
    log = tmp_path / "log"
    return log.read_text().splitlines() if log.exists() else []


def _r(id, event="schedule", created="2026-12-25T21:30:00Z", conclusion="success"):
    return {"id": id, "event": event, "created_at": created, "conclusion": conclusion}


ME = _r(100, conclusion=None)


def test_early_run_waits_until_2300(tmp_path):
    assert _run(tmp_path, "2026-12-25T21:30:00", [ME]) == ["sleep 5400"]


def test_run_after_2300_starts_at_once(tmp_path):
    assert _run(tmp_path, "2026-12-26T03:00:00", [ME]) == []


@pytest.mark.parametrize("conclusion", [None, "success"])
def test_backup_cancels_when_night_is_covered(tmp_path, conclusion):
    assert _run(tmp_path, "2026-12-26T03:00:00", [ME, _r(99, conclusion=conclusion)]) == ["cancel", "sleep 60"]


@pytest.mark.parametrize("conclusion", ["failure", "cancelled", "timed_out"])
def test_backup_retries_a_bad_run(tmp_path, conclusion):
    assert _run(tmp_path, "2026-12-26T03:00:00", [ME, _r(99, conclusion=conclusion)]) == []


def test_later_scheduled_run_does_not_cancel_the_first(tmp_path):
    assert _run(tmp_path, "2026-12-26T03:00:00", [ME, _r(101, conclusion=None)]) == []


@pytest.mark.parametrize(("created", "covered"), [("2026-12-25T23:05:00Z", True), ("2026-12-25T19:00:00Z", False)])
def test_manual_dispatch_counts_only_from_2300(tmp_path, created, covered):
    log = _run(tmp_path, "2026-12-26T03:00:00", [ME, _r(99, "workflow_dispatch", created)])
    assert log == (["cancel", "sleep 60"] if covered else [])


def test_api_error_runs_anyway(tmp_path):
    assert _run(tmp_path, "2026-12-26T03:00:00", [], api_fails=True) == []
