"""Paper-trader signals and launch strategies."""

from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pandas as pd
from papertrade.strategies import STRATEGIES, build_signals, make_rng

DAY = date(2026, 11, 30)


def _prices(items: dict[str, list[float]], end: date = DAY) -> pd.DataFrame:
    rows = []
    for item, series in items.items():
        n = len(series)
        for i, p in enumerate(series):
            if p is not None:
                rows.append((item, end - timedelta(days=n - 1 - i), p))
    return pd.DataFrame(rows, columns=["item_id", "date", "price"])


def _flat(n: int = 40, p: float = 10.0) -> list[float]:
    return [p] * n


def test_signals_never_read_future_rows():
    base = _prices({"a": _flat()})
    future = pd.concat([base, pd.DataFrame([("a", DAY + timedelta(days=1), 999.0)], columns=base.columns)])
    s1, s2 = build_signals(base, DAY, None), build_signals(future, DAY, None)
    pd.testing.assert_frame_equal(s1, s2)


def test_eligibility_floor():
    p = _prices(
        {
            "ok": _flat(),
            "cheap": _flat(p=0.99),
            "thin": [None] * 25 + [10.0] * 15,  # 15 of 30 days covered = 0.5
        }
    )
    sig = build_signals(p, DAY, None)
    assert bool(sig.loc["ok", "eligible"]) is True
    assert bool(sig.loc["cheap", "eligible"]) is False
    assert bool(sig.loc["thin", "eligible"]) is False


def test_recent_price_jump_makes_item_ineligible():
    jumpy = [10.0] * 36 + [10.0, 10.0, 16.0, 16.0]  # +60% one-day print inside the last 5 days
    old_jump = [10.0] * 20 + [16.0] * 20  # the jump is 20 days old: fine
    sig = build_signals(_prices({"jumpy": jumpy, "old": old_jump, "calm": _flat()}), DAY, None)
    assert bool(sig.loc["jumpy", "eligible"]) is False
    assert bool(sig.loc["old", "eligible"]) is True
    assert bool(sig.loc["calm", "eligible"]) is True


def test_ret3_and_mid():
    p = _prices({"a": [10.0] * 36 + [10.0, 9.0, 9.0, 8.0]})
    sig = build_signals(p, DAY, None)
    assert sig.loc["a", "mid"] == 8.0
    assert np.isclose(sig.loc["a", "ret3"], 8.0 / 10.0 - 1)


def test_forecast_columns():
    p = _prices({"a": _flat()})
    fc = pd.DataFrame(
        [("a", DAY, 7, 9.0, 10.5, 12.0, 10.0)],
        columns=["item_slug", "forecast_date", "horizon_days", "price_low", "price_mid", "price_high", "current_price"],
    )
    sig = build_signals(p, DAY, fc)
    assert np.isclose(sig.loc["a", "q50_ret"], 0.05)
    assert np.isclose(sig.loc["a", "band_rel"], 3.0 / 10.5)
    assert np.isclose(sig.loc["a", "band_pos"], (10.0 - 9.0) / 3.0)


def test_control_random_seeded():
    sig = build_signals(_prices({f"i{k}": _flat() for k in range(30)}), DAY, None)
    strat = STRATEGIES["control_random"]
    a = [o.item for o in strat.decide(sig, set(), 5, make_rng(DAY, "control_random"), DAY)]
    b = [o.item for o in strat.decide(sig, set(), 5, make_rng(DAY, "control_random"), DAY)]
    c = [o.item for o in strat.decide(sig, set(), 5, make_rng(DAY + timedelta(days=1), "control_random"), DAY)]
    assert a == b and len(a) == 5 and a != c


def test_mean_reversion_picks_lowest_ret3():
    p = _prices(
        {
            "down": [10.0] * 37 + [10.0, 9.0, 8.0],
            "flat": _flat(),
            "up": [10.0] * 37 + [10.0, 11.0, 12.0],
        }
    )
    sig = build_signals(p, DAY, None)
    orders = STRATEGIES["mean_reversion"].decide(sig, set(), 2, make_rng(DAY, "m"), DAY)
    assert [o.item for o in orders] == ["down"]  # only negative ret3 qualifies
    assert all(o.side == "buy" and o.limit is None for o in orders)


def test_held_items_not_rebought():
    p = _prices({"down": [10.0] * 37 + [10.0, 9.0, 8.0]})
    sig = build_signals(p, DAY, None)
    assert STRATEGIES["mean_reversion"].decide(sig, {"down"}, 2, make_rng(DAY, "m"), DAY) == []


def test_limit_patient_uses_limit_buys():
    p = _prices({"down": [10.0] * 37 + [10.0, 9.0, 8.0]})
    sig = build_signals(p, DAY, None)
    (o,) = STRATEGIES["limit_patient"].decide(sig, set(), 2, make_rng(DAY, "l"), DAY)
    assert np.isclose(o.limit, 8.0 * 0.97)
    assert o.expires == DAY + timedelta(days=3)


def test_centre_long_takes_positive_centres_only():
    p = _prices({"a": _flat(), "b": _flat()})
    cols = ["item_slug", "forecast_date", "horizon_days", "price_low", "price_mid", "price_high", "current_price"]
    fc = pd.DataFrame([("a", DAY, 7, 9, 10.5, 12, 10.0), ("b", DAY, 7, 9, 9.5, 12, 10.0)], columns=cols)
    sig = build_signals(p, DAY, fc)
    orders = STRATEGIES["centre_long"].decide(sig, set(), 5, make_rng(DAY, "c"), DAY)
    assert [o.item for o in orders] == ["a"]


def test_band_edge_needs_tight_band_at_lower_edge():
    items = {f"i{k}": _flat() for k in range(8)}
    p = _prices(items)
    cols = ["item_slug", "forecast_date", "horizon_days", "price_low", "price_mid", "price_high", "current_price"]
    rows = []
    for k in range(8):
        wide = 6.0 + k  # i0 tightest band
        rows.append((f"i{k}", DAY, 7, 10.0 - 0.1 * wide, 10.0, 10.0 + 0.9 * wide, 10.0))
    sig = build_signals(p, DAY, pd.DataFrame(rows, columns=cols))
    sig["band_pos"] = [0.1, 0.1, 0.9, 0.1, 0.1, 0.1, 0.1, 0.1]
    orders = STRATEGIES["band_edge"].decide(sig, set(), 20, make_rng(DAY, "b"), DAY)
    picked = {o.item for o in orders}
    assert "i0" in picked and "i2" not in picked  # tight and low-edge in, high-edge out
    assert len(picked) < 8  # the wide-band items are filtered


def test_config_hash_stable_and_changes_with_params():
    cfg = STRATEGIES["mean_reversion"].config
    assert cfg.hash() == cfg.hash()
    from dataclasses import replace

    assert replace(cfg, max_hold=cfg.max_hold + 1).hash() != cfg.hash()


def test_strategies_need_forecasts_flag():
    need = {n for n, s in STRATEGIES.items() if s.needs_forecasts}
    assert need == {"centre_long", "band_edge"}
    assert set(STRATEGIES) == {
        "control_hold",
        "control_random",
        "centre_long",
        "mean_reversion",
        "band_edge",
        "limit_patient",
    }
