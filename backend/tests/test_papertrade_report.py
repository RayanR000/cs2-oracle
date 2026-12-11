"""Paper-trader scoreboard and real-money gate."""

from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest
from papertrade import ledger, runner
from papertrade.report import gate, scoreboard
from papertrade.strategies import STRATEGIES

START = date(2026, 11, 1)
MIN_DATES = 20


def _seed(out, series: dict[str, list[float]], hashes: dict[str, str] | None = None) -> None:
    """Write equity + accounts rows for synthetic equity paths (cash = equity, no positions)."""
    hashes = hashes or {n: STRATEGIES[n].config.hash() for n in series}
    eq, ac = [], []
    for name, path in series.items():
        for i, e in enumerate(path):
            eq.append((name, START + timedelta(days=i), e, 0.0, e, 0, hashes[name]))
        ac.append((name, hashes[name], START, START))
    ledger._merge(out, "equity", pd.DataFrame(eq, columns=ledger.COLUMNS["equity"]))
    ledger._merge(out, "accounts", pd.DataFrame(ac, columns=ledger.COLUMNS["accounts"]))


def _flat(n: int) -> list[float]:
    return [10_000.0] * n


def _trend(n: int, step: float = 0.002, noise: float = 0.0005, seed: int = 1) -> list[float]:
    rng = np.random.default_rng(seed)
    r = step + rng.normal(0, noise, n - 1)
    return list(10_000.0 * np.concatenate([[1.0], np.cumprod(1 + r)]))


def _all(n: int, mover: str = "mean_reversion", path: list[float] | None = None) -> dict[str, list[float]]:
    return {"control_hold": _flat(n), "control_random": _flat(n), mover: path or _trend(n)}


def test_gate_needs_20_dates(tmp_path):
    _seed(tmp_path, _all(15))
    g = gate(scoreboard(tmp_path)).set_index("account")
    assert g.loc["mean_reversion", "verdict"] == "NO"
    assert "n_dates" in g.loc["mean_reversion", "reasons"]


def test_gate_passes_a_clear_edge_over_enough_dates(tmp_path):
    _seed(tmp_path, _all(31))
    g = gate(scoreboard(tmp_path)).set_index("account")
    assert g.loc["mean_reversion", "verdict"] == "PASS"


def test_gate_requires_ci_lower_bound_positive(tmp_path):
    rng = np.random.default_rng(3)
    noisy = list(10_000.0 * np.concatenate([[1.0], np.cumprod(1 + rng.normal(0.0003, 0.02, 30))]))
    _seed(tmp_path, _all(31, path=noisy))
    sb = scoreboard(tmp_path).set_index("account")
    g = gate(sb.reset_index()).set_index("account")
    assert sb.loc["mean_reversion", "ci_lo"] < 0
    assert g.loc["mean_reversion", "verdict"] == "NO"


def test_gate_void_on_config_change(tmp_path):
    _seed(tmp_path, _all(31), hashes={"control_hold": "x", "control_random": "x", "mean_reversion": "stale"})
    g = gate(scoreboard(tmp_path)).set_index("account")
    assert g.loc["mean_reversion", "verdict"] == "VOID_CONFIG_CHANGED"


def test_gate_needs_both_halves_positive(tmp_path):
    first = list(10_000.0 * np.cumprod(np.full(16, 1.01)))
    second = list(first[-1] * np.cumprod(np.full(15, 0.9985)))  # gives back a little, net still up
    path = [10_000.0, *first, *second[:14]]
    _seed(tmp_path, _all(len(path), path=path))
    g = gate(scoreboard(tmp_path)).set_index("account")
    assert g.loc["mean_reversion", "verdict"] == "NO"
    assert "half" in g.loc["mean_reversion", "reasons"]


def test_gate_must_beat_random_control(tmp_path):
    series = _all(31)
    series["control_random"] = _trend(31, step=0.004, seed=7)
    _seed(tmp_path, series)
    g = gate(scoreboard(tmp_path)).set_index("account")
    assert g.loc["mean_reversion", "verdict"] == "NO"


def test_limit_patient_flagged_upper_bound(tmp_path):
    _seed(tmp_path, _all(31, mover="limit_patient"))
    g = gate(scoreboard(tmp_path)).set_index("account")
    assert bool(g.loc["limit_patient", "upper_bound"]) is True


def test_controls_not_gated(tmp_path):
    _seed(tmp_path, _all(31))
    assert set(gate(scoreboard(tmp_path))["account"]) == {"mean_reversion"}


def test_gross_exceeds_net_by_friction(tmp_path):
    p = pd.DataFrame(
        [(f"i{k:02d}", date(2026, 10, 1) + timedelta(days=d), 10.0) for k in range(25) for d in range(90)],
        columns=["item_id", "date", "price"],
    )
    runner.advance(tmp_path, [date(2026, 10, 1) + timedelta(days=d) for d in range(35, 70)], p, None)
    sb = scoreboard(tmp_path).set_index("account")
    assert sb.loc["control_random", "gross_return"] > sb.loc["control_random", "net_return"]
    assert sb.loc["control_random", "gross_return"] == pytest.approx(0.0, abs=0.02)  # flat market


def test_report_reproducible(tmp_path):
    _seed(tmp_path, _all(31))
    a, b = scoreboard(tmp_path), scoreboard(tmp_path)
    pd.testing.assert_frame_equal(a, b)


def test_since_filters_to_forward_dates(tmp_path):
    _seed(tmp_path, _all(31))
    sb = scoreboard(tmp_path, since={"mean_reversion": START + timedelta(days=20)}).set_index("account")
    assert sb.loc["mean_reversion", "n_dates"] == 10
    assert sb.loc["control_hold", "n_dates"] == 30
