from datetime import date, timedelta

import numpy as np
import pandas as pd
from scripts.catalyst_validate import collection_resid, score

D0 = date(2020, 1, 1)
START, END = D0 - timedelta(days=10), D0 + timedelta(days=9)


def _prices(jump_items, jump_day=2, mult=1.4, n_flat=10):
    rows = []
    items = [f"c{i}" for i in range(jump_items)] + [f"f{i}" for i in range(n_flat)]
    for d in range(10):
        for it in items:
            px = 10.0 * (mult if it.startswith("c") and d >= jump_day else 1.0)
            rows.append({"item_slug": it, "day": D0 + timedelta(days=d), "px": px})
    return pd.DataFrame(rows)


def _members(n):
    return {"c": [f"c{i}" for i in range(n)]}


def _tags(day, items):
    return pd.DataFrame(
        {"item_slug": items, "effective_day": [day] * len(items), "gid": "1", "match_kind": "name", "target_id": "c"}
    )


def test_jump_needs_three_items_and_30pct_resid():
    r = collection_resid(_prices(3), _members(3))
    j = r[r.is_jump]
    assert list(j.target_id) == ["c"] and j.day.iloc[0] == D0 + timedelta(days=2)
    assert np.isclose(j.resid.iloc[0], np.log(1.4))
    assert not collection_resid(_prices(2), _members(2)).is_jump.any()
    assert not collection_resid(_prices(3, mult=1.2), _members(3)).is_jump.any()


def test_recall_counts_tags_from_d_minus_3():
    r = collection_resid(_prices(3), _members(3))
    jd = D0 + timedelta(days=2)
    ok = score(r, _tags(jd - timedelta(days=3), ["c0", "c1"]), _members(3), START, END)
    assert ok["recall"] == 1.0 and ok["n_jumps"] == 1
    miss = score(r, _tags(jd - timedelta(days=4), ["c0", "c1"]), _members(3), START, END)
    assert miss["recall"] == 0.0 and miss["untagged"][0]["target_id"] == "c"
    thin = score(r, _tags(jd, ["c0"]), _members(3), START, END)
    assert thin["recall"] == 0.0  # 1 of 3 items tagged is under half


def test_precision_and_breadth():
    r = collection_resid(_prices(3), _members(3))
    priced = _prices(3).groupby("day").item_slug.nunique()
    s = score(r, _tags(D0, ["c0", "c1", "c2"]), _members(3), START, END, priced=priced)
    assert s["n_tagged_pairs"] == 1 and s["precision"] == 1.0
    assert np.isclose(s["share_max"], 3 / 13)
    quiet = score(r, _tags(D0 + timedelta(days=5), ["c0", "c1", "c2"]), _members(3), START, END)
    assert quiet["precision"] == 0.0


def test_tags_past_price_end_are_ignored():
    r = collection_resid(_prices(3), _members(3))
    s = score(r, _tags(END + timedelta(days=5), ["c0", "c1", "c2"]), _members(3), START, END)
    assert s["n_tagged_pairs"] == 0 and s["share_max"] == 0.0


def test_passes_uses_the_fixed_bar():
    r = collection_resid(_prices(3), _members(3))
    s = score(r, _tags(D0 + timedelta(days=2), ["c0", "c1", "c2"]), _members(3), START, END)
    assert s["recall"] == 1.0 and s["share_p95"] > 0.05 and s["passes"] is False
