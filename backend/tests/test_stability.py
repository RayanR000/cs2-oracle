"""The stability rating and its record (docs/research/2027-01-01-stability-rating-preregistration.md)."""

from __future__ import annotations

import datetime as dt
import json

import numpy as np
import pandas as pd
import pytest
from scripts import export_site, stability

from tests._rows import ForecastOutcome, Item, ItemForecast
from tests.test_export_site import _read

D = dt.date(2026, 12, 1)


def _seed(session, fd, n=10, moves=None, price=10.0, scores=None):
    """Items 1..n scored 0.1, 0.2, ...; *moves* is the 3-day return of each, None where unresolved."""
    for i in range(1, n + 1):
        key = fd.toordinal() * 100 + i
        session.add(
            ItemForecast(
                id=key, item_id=i, forecast_date=fd, horizon_days=3, price_low=price * 0.9, price_mid=price,
                price_high=price * 1.1, current_price=price, exceed_p=scores[i - 1] if scores else i / 10,
                direction="up", confidence="high",
            )
        )  # fmt: skip
        if moves and moves[i - 1] is not None:
            session.add(
                ForecastOutcome(
                    forecast_id=key, item_id=i, forecast_date=fd, horizon_days=3, target_date=fd + dt.timedelta(days=3),
                    base_price=price, current_price=price, predicted_price_low=price * 0.9, predicted_price_mid=price,
                    predicted_price_high=price * 1.1, actual_price=price * (1 + moves[i - 1]),
                )
            )  # fmt: skip


def test_cuts_and_ties():
    day = pd.Series([D] * 10)
    assert list(stability.label(pd.Series(np.arange(10.0)), day)) == ["stable"] * 2 + ["typical"] * 6 + ["jumpy"] * 2
    tied = stability.label(pd.Series([0.0] * 4 + [1.0] * 6), day)  # a tie across either cut shares one label
    assert list(tied) == ["stable"] * 4 + ["typical"] * 6


def test_each_day_is_ranked_alone():
    day = pd.Series([D] * 5 + [D + dt.timedelta(days=1)] * 5)
    got = stability.label(pd.Series([1, 2, 3, 4, 5, 101, 102, 103, 104, 105.0]), day)
    assert list(got) == ["stable", "typical", "typical", "typical", "jumpy"] * 2


def test_labels_do_not_depend_on_which_outcomes_arrived(session):
    _seed(session, D, moves=[None, None] + [0.0] * 8)
    session.commit()
    r = stability.rated(_read()).set_index("item_id")
    assert list(r.loc[[1, 2], "label"]) == ["stable", "stable"] and r.loc[3, "label"] == "typical"


def test_record_counts_both_directions_and_shows_all_items(session):
    _seed(session, D, moves=[0.05, -0.2, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.2, 0.0])
    _seed(session, D + dt.timedelta(days=1), moves=[0.0] * 4 + [None] * 6)  # mostly unfinished: not counted
    session.commit()
    rec = stability.record(stability.rated(_read()), min_rows=1)
    assert rec["rates"] == {"stable": 0.5, "typical": 1.0, "jumpy": 0.5, "all": 0.8}
    assert rec["n_dates"] == 1 and rec["worst_day"] == {"date": D.isoformat(), "rate": 0.5}
    assert rec["by_tier"]["2"]["stable"] == 0.5 and rec["by_tier"]["1"]["all"] is None
    assert rec["weekly"][0]["week"] == "2026-11-30"


def test_record_is_none_without_outcomes_and_thin_rates_are_hidden(session):
    _seed(session, D)
    session.commit()
    assert stability.record(stability.rated(_read())) is None
    _seed(session, D + dt.timedelta(days=1), moves=[0.0] * 10)
    session.commit()
    assert stability.record(stability.rated(_read()))["rates"]["stable"] is None


def test_export_carries_the_label_and_the_record(session, tmp_path, monkeypatch):
    monkeypatch.setattr(export_site, "load_history", lambda fd, names: {})
    for i in range(1, 11):
        session.add(Item(id=i, item_id=f"s{i}", name=f"Skin {i}", type="skin", is_backfilled=1))
    _seed(session, D - dt.timedelta(days=9), moves=[0.0] * 10)
    _seed(session, D, scores=[None] + [i / 10 for i in range(2, 11)])
    session.commit()
    assert export_site.main(["--out", str(tmp_path / "data")]) == 0
    load = lambda n: json.loads((tmp_path / "data" / n).read_text())  # noqa: E731
    got = {i["id"]: i["stability"] for i in load("items.json")}
    assert got[1] is None and got[2] == "stable" and got[10] == "jumpy"  # no score, no label
    assert load("item/2.json")["stability"] == "stable"
    assert load("accuracy.json")["stability"]["n_dates"] == 1


def _res(**kw):
    base = {"stable": (0.97, 0.96, 0.98), "all": (0.9, 0.88, 0.92), "jumpy": (0.7, 0.6, 0.8),
            "gap": (0.07, 0.05, 0.09), "vs_vol": (0.01, 0.0, 0.02)}  # fmt: skip
    return {**base, **kw}


@pytest.mark.parametrize(
    ("change", "bar"),
    [
        ({"stable": (0.949, 0.94, 0.96)}, "1"),
        ({"gap": (0.029, 0.01, 0.04)}, "2"),
        ({"gap": (0.05, 0.0, 0.1)}, "2"),
        ({"vs_vol": (0.0, -0.01, 0.01)}, "3"),
        ({"jumpy": (0.9, 0.8, 0.95)}, "4"),
    ],
)
def test_each_bar_can_fail_alone(change, bar):
    assert stability.failures(_res()) == []
    (only,) = stability.failures(_res(**change))
    assert only.startswith(bar)


def test_past_vol_uses_nothing_after_the_forecast_date(session):
    for k in range(20):
        _seed(session, D + dt.timedelta(days=k), n=1, price=10.0 if k < 18 else 20.0)
    session.commit()
    v = stability.past_vol(_read()).set_index("fd")["vol"]
    assert v[D + dt.timedelta(days=17)] == 0 and v[D + dt.timedelta(days=18)] > 0


def test_read_refuses_before_the_window_is_full(session, tmp_path, monkeypatch, capsys):
    from db import ops_store

    _seed(session, D, moves=[0.0] * 10)
    session.commit()
    read = _read()
    monkeypatch.setattr(ops_store, "reader", lambda *a, **k: read)
    assert stability.main(["--read", "--archive-dir", str(tmp_path)]) == 2
    assert capsys.readouterr().out.startswith("REFUSED. 0 of 20")
