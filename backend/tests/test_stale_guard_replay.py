"""The stale-guard replay must score both arms on identical rows."""

import numpy as np
import pandas as pd
from scripts.stale_guard_replay import block_bootstrap_ratio, interval_score, paired_frame, score

CFG = {
    "horizons": [3, 7],
    "scoring": {"bootstrap": {"resamples": 200, "seed": 1, "block_anchors": {"3": 1, "7": 3}}},
}


def _served():
    rows = []
    for arm, width in (("control", 0.05), ("guarded", 0.10)):
        for anchor in ["2026-11-02", "2026-11-05", "2026-11-08", "2026-11-11"]:
            for h in (3, 7):
                for i, cur in enumerate([2.0, 10.0, 50.0, 200.0, 0.5]):
                    rows.append((arm, anchor, h, f"i{i}", cur, cur, cur * (1 - width), cur * (1 + width)))
                if arm == "control":  # served by one arm only: must not be scored
                    rows.append((arm, anchor, h, "only-control", 3.0, 3.0, 2.0, 4.0))
    return pd.DataFrame(rows, columns=["arm", "anchor", "h", "item_id", "current", "mid", "low", "high"])


def _outcomes(served):
    o = served[served["arm"] == "control"][["anchor", "h", "item_id", "current"]].copy()
    o["realised"] = o["current"] * 1.08  # outside the control band, inside guarded
    return o.drop(columns="current")


def test_paired_rows_are_identical_across_arms_and_floor_applies():
    s = _served()
    p = paired_frame(s, _outcomes(s), floor=1.0)
    keys = {
        arm: set(map(tuple, p[p["arm"] == arm][["anchor", "h", "item_id"]].to_numpy()))
        for arm in ("control", "guarded")
    }
    assert keys["control"] == keys["guarded"]
    assert "only-control" not in set(p["item_id"])
    assert "i4" not in set(p["item_id"])  # $0.50 is below the floor


def test_score_keys_and_verdict():
    s = _served()
    r = score(paired_frame(s, _outcomes(s)), CFG)
    assert set(r) == {"cells", "verdict", "ship"}
    all3 = next(c for c in r["cells"] if c["h"] == 3 and c["tier"] == "ALL")
    assert all3["control_cov"] == 0.0 and all3["guarded_cov"] == 1.0
    assert all3["is_ratio"] < 1.0 and r["verdict"]["3"] == "PASS" and r["ship"] is True
    lo, hi = all3["is_ratio_ci95"]
    assert lo <= all3["is_ratio"] <= hi


def test_interval_score_penalises_misses():
    s = interval_score([9.0], [11.0], [12.0], [10.0], alpha=0.2)
    np.testing.assert_allclose(s, [(2.0 + 10.0 * 1.0) / 10.0])


def test_block_bootstrap_constant_ratio():
    pa = pd.DataFrame({"control": [1.0, 2.0, 3.0, 4.0], "guarded": [0.5, 1.0, 1.5, 2.0]})
    assert block_bootstrap_ratio(pa, 2, 100, 0) == (0.5, 0.5)


def test_tier_is_shared_across_arms():
    s = _served()
    # arms quote either side of the $5 tier edge for one item
    s.loc[(s["arm"] == "control") & (s["item_id"] == "i0"), "current"] = 4.9
    s.loc[(s["arm"] == "guarded") & (s["item_id"] == "i0"), "current"] = 5.1
    p = paired_frame(s, _outcomes(s), floor=1.0)
    tiers = p[p["item_id"] == "i0"].groupby("arm")["tier"].unique()
    assert tiers["control"].tolist() == tiers["guarded"].tolist()
    r = score(p, CFG)
    for c in r["cells"]:
        assert c["n_control"] == c["n_guarded"]


def test_secondary_yardstick_writes_its_own_file():
    from scripts.stale_guard_replay import result_name

    assert result_name("guarded") == "result.json"  # the preregistered read
    assert result_name("control") == "result_control_yardstick.json"


def test_yardstick_env_carries_every_arm_flag():
    """A spike-guard replay's yardstick must vote with SPIKE_GUARD too, not
    only STALE_RUN_DAYS."""
    from scripts.stale_guard_replay import yardstick_env

    cfg = {"arms": {"guarded": {"STALE_RUN_DAYS": "8", "SPIKE_GUARD": "1"}}}
    assert yardstick_env(cfg, "guarded") == {"STALE_RUN_DAYS": "8", "SPIKE_GUARD": "1"}


def test_config_path_follows_replay_config_env(monkeypatch, tmp_path):
    from scripts.stale_guard_replay import CONFIG, config_path

    monkeypatch.delenv("REPLAY_CONFIG", raising=False)
    assert config_path() == CONFIG
    other = tmp_path / "config.json"
    monkeypatch.setenv("REPLAY_CONFIG", str(other))
    assert config_path() == other


def test_ship_ratio_max_sets_the_bar():
    """A ratio of exactly 1.005 fails the guards' 1.00 bar and passes a 1.01 margin."""
    rows = []
    for arm, w in (("control", 0.100), ("guarded", 0.1005)):
        for anchor in ["2026-11-02", "2026-11-05"]:
            rows.append((arm, anchor, 3, "i0", 10.0, 10.0, 10.0 * (1 - w), 10.0 * (1 + w)))
    s = pd.DataFrame(rows, columns=["arm", "anchor", "h", "item_id", "current", "mid", "low", "high"])
    o = pd.DataFrame(
        {"anchor": ["2026-11-02", "2026-11-05"], "h": [3, 3], "item_id": ["i0", "i0"], "realised": [10.5, 10.5]}
    )
    cfg = {"horizons": [3], "scoring": {"bootstrap": {"resamples": 20, "seed": 1, "block_anchors": {"3": 1}}}}
    p = paired_frame(s, o)
    assert score(p, cfg)["verdict"]["3"] == "FAIL"
    assert score(p, {**cfg, "ship_ratio_max": 1.01})["verdict"]["3"] == "PASS"
