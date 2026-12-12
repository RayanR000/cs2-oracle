"""Tests for the gated tier-lead instrument added 2026-08-10.

- `tier_lead_return_1d`: the expensive->cheap lead-lag feature (z = 9.1 in
  docs/research/2026-08-07-cs2-forecasting-research.md).

It is off by default. The tests that matter most here are the ones pinning
that: a gated instrument that silently turns itself on is worse than one that
does not exist, because every stored A/B becomes uninterpretable.
"""

import numpy as np
import pandas as pd
import pytest
from models.forecaster import ItemForecaster, _feature_group

from tests._source import method_closure_source

# ----------------------------------------------------------------------
# Gating
# ----------------------------------------------------------------------


def test_the_instrument_is_off_by_default(monkeypatch):
    monkeypatch.delenv("TIER_LEAD_FEATURE", raising=False)
    assert ItemForecaster.tier_lead_enabled() is False


def test_only_the_exact_flag_value_enables(monkeypatch):
    for value in ("0", "", "true", "yes", "TRUE"):
        monkeypatch.setenv("TIER_LEAD_FEATURE", value)
        assert ItemForecaster.tier_lead_enabled() is False
    monkeypatch.setenv("TIER_LEAD_FEATURE", "1")
    assert ItemForecaster.tier_lead_enabled() is True


def test_tier_lead_column_groups_to_its_own_group():
    assert _feature_group("tier_lead_return_1d") == "tier_lead"
    # Must NOT land in price_technicals: that group is allowlisted, so a
    # misgrouped column would reach the booster with the instrument off.
    assert _feature_group("tier_lead_return_1d") != "price_technicals"


def test_tier_lead_is_not_in_cross_sectional():
    """It must not inherit cross_sectional's PREDICT_TAIL_ITEM_DAYS problem.

    market_return_30d_percentile uses rolling(365) against a 240-item-day
    predict tail; PREDICT_TAIL_ITEM_DAYS documents that admitting
    `cross_sectional` requires raising the constant past 368. The tier lead is
    lag-1 and carries no such dependency, which is why it gets its own group
    rather than being folded into the existing one.
    """
    assert _feature_group("tier_lead_return_1d") != "cross_sectional"
    assert "tier_lead" in ItemForecaster.ALL_FEATURE_GROUPS


def test_allowlist_admits_tier_lead_only_when_enabled(monkeypatch):
    fc = ItemForecaster.__new__(ItemForecaster)
    cols = ["return_1d", "tier_lead_return_1d"]

    monkeypatch.delenv("TIER_LEAD_FEATURE", raising=False)
    assert fc._apply_feature_allowlist(cols, list(ItemForecaster.FEATURE_GROUP_ALLOWLIST)) == ["return_1d"]

    monkeypatch.setenv("TIER_LEAD_FEATURE", "1")
    allowlist = [*list(ItemForecaster.FEATURE_GROUP_ALLOWLIST), ItemForecaster.TIER_LEAD_GROUP]
    assert fc._apply_feature_allowlist(cols, allowlist) == cols


def test_skipped_groups_tracks_the_flag(monkeypatch):
    fc = ItemForecaster.__new__(ItemForecaster)

    monkeypatch.delenv("TIER_LEAD_FEATURE", raising=False)
    monkeypatch.delenv("BYMYKEL_METADATA", raising=False)
    assert ItemForecaster.TIER_LEAD_GROUP in fc._skipped_feature_groups()

    monkeypatch.setenv("TIER_LEAD_FEATURE", "1")
    assert ItemForecaster.TIER_LEAD_GROUP not in fc._skipped_feature_groups()


def test_engineering_and_allowlist_cannot_disagree(monkeypatch):
    """The hazard _skipped_feature_groups documents, pinned for this group.

    A group that is allowlisted but skipped during engineering produces columns
    that are absent and median-filled to zero -- undetectably. Whatever the
    flag, the group must be on the same side of both decisions.
    """
    fc = ItemForecaster.__new__(ItemForecaster)
    for value in (None, "1"):
        if value is None:
            monkeypatch.delenv("TIER_LEAD_FEATURE", raising=False)
        else:
            monkeypatch.setenv("TIER_LEAD_FEATURE", value)
        skipped = ItemForecaster.TIER_LEAD_GROUP in fc._skipped_feature_groups()
        admitted = "tier_lead_return_1d" in fc._apply_feature_allowlist(
            ["tier_lead_return_1d"],
            list(ItemForecaster.FEATURE_GROUP_ALLOWLIST)
            + ([ItemForecaster.TIER_LEAD_GROUP] if ItemForecaster.tier_lead_enabled() else []),
        )
        assert skipped != admitted


# ----------------------------------------------------------------------
# Tier lead-lag mechanics
# ----------------------------------------------------------------------


def _panel(rows):
    """rows: (item_id, 'YYYY-MM-DD', price_tier, return_1d)."""
    return pd.DataFrame(rows, columns=["item_id", "date", "price_tier", "return_1d"]).assign(
        date=lambda d: pd.to_datetime(d["date"])
    )


def _fc():
    return ItemForecaster.__new__(ItemForecaster)


def test_cheap_item_receives_the_tier_above_lagged_one_day():
    df = _panel(
        [
            # tier 2 moved +6% on d1, tier 1 moved +1%.
            ("a", "2026-01-01", 1, 1.0),
            ("b", "2026-01-01", 2, 6.0),
            ("a", "2026-01-02", 1, 0.0),
            ("b", "2026-01-02", 2, 0.0),
        ]
    )
    fc = _fc()
    out = fc._add_tier_lead_features(df.copy())

    d2 = out[out["date"] == "2026-01-02"].set_index("item_id")
    # The tier-1 item on d2 gets tier 2's d1 return.
    assert d2.loc["a", "tier_lead_return_1d"] == pytest.approx(6.0)
    # The tier-2 item has no tier 3 in the frame, so NaN.
    assert np.isnan(d2.loc["b", "tier_lead_return_1d"])
    # First date has no predecessor.
    d1 = out[out["date"] == "2026-01-01"]
    assert d1["tier_lead_return_1d"].isna().all()


def test_direction_is_expensive_to_cheap_not_the_reverse():
    """The folk direction is backwards and the sign of this test is the point.

    Cheap -> expensive measured +0.043, inside the noise band; expensive ->
    cheap measured +0.213 at z = 9.1. If this feature ever starts handing the
    cheap tier's return to expensive items, the measured effect it was built on
    no longer applies.
    """
    df = _panel(
        [
            ("cheap", "2026-01-01", 0, 99.0),
            ("rich", "2026-01-01", 4, 1.0),
            ("cheap", "2026-01-02", 0, 0.0),
            ("rich", "2026-01-02", 4, 0.0),
        ]
    )
    out = _fc()._add_tier_lead_features(df.copy())
    d2 = out[out["date"] == "2026-01-02"].set_index("item_id")
    # Tier 4 must NOT receive tier 0's +99%.
    assert np.isnan(d2.loc["rich", "tier_lead_return_1d"])


def test_lag_is_over_observed_dates_not_the_calendar():
    """The archive is missing whole days (aggregator-archive-day-gaps).

    A calendar shift would emit NaN for the day after a gap; a positional shift
    over observed dates carries the last observation across it, which is the
    convention every other lag in the forecaster uses.
    """
    df = _panel(
        [
            ("a", "2026-01-01", 1, 0.0),
            ("b", "2026-01-01", 2, 5.0),
            # 2026-01-02 .. 01-09 missing entirely.
            ("a", "2026-01-10", 1, 0.0),
            ("b", "2026-01-10", 2, 0.0),
        ]
    )
    out = _fc()._add_tier_lead_features(df.copy())
    d10 = out[out["date"] == "2026-01-10"].set_index("item_id")
    assert d10.loc["a", "tier_lead_return_1d"] == pytest.approx(5.0)


def test_chunked_partials_reproduce_the_whole_frame_result():
    """The property _engineer_features_chunked's docstring promises.

    Predict runs in item chunks of PREDICT_CHUNK_ITEMS (1000 by default, against
    ~5,600 eligible items), so this is the production path -- a tier index over
    one chunk would be an index over the wrong cross-section.
    """
    rows = []
    for i in range(12):
        for d in ("2026-01-01", "2026-01-02"):
            rows.append((f"i{i}", d, i % 4, float(i) + (0.5 if d.endswith("2") else 0.0)))
    df = _panel(rows)
    fc = _fc()

    whole = fc._tier_lead_from_partials([fc._accumulate_tier_partials(df)])

    items = sorted(df["item_id"].unique())
    chunks = [items[:5], items[5:9], items[9:]]
    chunked = fc._tier_lead_from_partials([fc._accumulate_tier_partials(df[df["item_id"].isin(c)]) for c in chunks])

    pd.testing.assert_frame_equal(whole, chunked)


def test_missing_columns_yield_nan_not_a_crash():
    df = pd.DataFrame(
        {
            "item_id": ["a"],
            "date": pd.to_datetime(["2026-01-01"]),
        }
    )
    out = _fc()._add_tier_lead_features(df.copy())
    assert out["tier_lead_return_1d"].isna().all()


def test_row_count_and_order_are_preserved():
    """_apply_tier_lead merges, and a merge can duplicate or reorder rows.

    Every caller downstream of the feature builders assumes positional
    alignment with the frame it passed in.
    """
    df = _panel(
        [
            ("a", "2026-01-01", 1, 1.0),
            ("b", "2026-01-01", 2, 2.0),
            ("a", "2026-01-02", 1, 3.0),
            ("b", "2026-01-02", 2, 4.0),
        ]
    )
    out = _fc()._add_tier_lead_features(df.copy())
    assert len(out) == len(df)
    assert list(out["item_id"]) == list(df["item_id"])
    assert list(out["return_1d"]) == list(df["return_1d"])


# ----------------------------------------------------------------------
# Cross-sectional rank transform
# ----------------------------------------------------------------------




















# ----------------------------------------------------------------------
# The wiring seam: allowlist -> prune -> transform, in that order
# ----------------------------------------------------------------------


def _realistic_frame(n_items=8, dates=("2026-01-01", "2026-01-02")):
    """A frame shaped like the one _build_feature_frame hands to the reducer."""
    rng = np.random.default_rng(7)
    rows = []
    for i in range(n_items):
        for d in dates:
            rows.append(
                {
                    "item_id": f"i{i}",
                    "date": pd.Timestamp(d),
                    "price": 5.0 + i,
                    "volume": 10.0,
                    "price_tier": i % 4,
                    "return_1d": float(rng.normal()),
                    "rsi_14": float(rng.uniform(20, 80)),
                    # A cross_sectional column, which the allowlist must still drop.
                    "market_return_1d": 0.5,
                    "target_7d": float(rng.normal()),
                }
            )
    return pd.DataFrame(rows)


def test_tier_lead_survives_selection_and_the_allowlist(monkeypatch):
    """End-to-end through the reducer, which is where a misgrouped name dies."""
    monkeypatch.setenv("TIER_LEAD_FEATURE", "1")
    monkeypatch.delenv("BYMYKEL_METADATA", raising=False)

    fc = ItemForecaster.__new__(ItemForecaster)
    fc.prune_failed_groups = False
    df = _realistic_frame()
    df = fc._add_tier_lead_features(df)

    fc.feature_cols = fc._select_feature_cols(df, ItemForecaster.HORIZONS, ItemForecaster.SHELVED_FEATURES)
    assert "tier_lead_return_1d" in fc.feature_cols

    fc._reduce_feature_cols(df)
    assert "tier_lead_return_1d" in fc.feature_cols, (
        "the tier-lead column was dropped by the allowlist even with the flag "
        "on — check _feature_group and _reduce_feature_cols agree on the group"
    )
    # The allowlist must still be doing its job on everything else.
    assert "market_return_1d" not in fc.feature_cols
    assert "target_7d" not in fc.feature_cols


def test_tier_lead_is_dropped_by_the_allowlist_when_the_flag_is_off(monkeypatch):
    monkeypatch.delenv("TIER_LEAD_FEATURE", raising=False)
    monkeypatch.delenv("BYMYKEL_METADATA", raising=False)

    fc = ItemForecaster.__new__(ItemForecaster)
    fc.prune_failed_groups = False
    df = _realistic_frame()
    df = fc._add_tier_lead_features(df)
    fc.feature_cols = fc._select_feature_cols(df, ItemForecaster.HORIZONS, ItemForecaster.SHELVED_FEATURES)
    fc._reduce_feature_cols(df)
    assert "tier_lead_return_1d" not in fc.feature_cols




# ----------------------------------------------------------------------
# Artifact-over-environment on the serving path
# ----------------------------------------------------------------------


def test_served_flags_follow_the_artifact_over_the_environment(monkeypatch):
    """A booster fitted on ranks must not be served raw values, whatever the env.

    This is the divergence that makes an env-only gate unsafe: the training run
    records what it did, and predict obeys the record.
    """
    fc = ItemForecaster.__new__(ItemForecaster)
    monkeypatch.setenv("TIER_LEAD_FEATURE", "1")

    fc._artifact_tier_lead = False
    assert fc._tier_lead_served() is False

    fc._artifact_tier_lead = True
    monkeypatch.delenv("TIER_LEAD_FEATURE", raising=False)
    assert fc._tier_lead_served() is True


def test_no_artifact_falls_back_to_the_environment(monkeypatch):
    """None means "this artifact does not say", which is not the same as False.

    Artifacts written before these flags existed carry no key, and a bare
    forecaster with no model loaded has to read something.
    """
    fc = ItemForecaster.__new__(ItemForecaster)
    fc._artifact_tier_lead = None

    monkeypatch.delenv("TIER_LEAD_FEATURE", raising=False)
    assert fc._tier_lead_served() is False

    monkeypatch.setenv("TIER_LEAD_FEATURE", "1")
    assert fc._tier_lead_served() is True


# ----------------------------------------------------------------------
# The reference cohort: training ranks 916 items, predict sees 5,536
#
# `_filter_by_median_price` runs before the transform on the training path, so
# the booster is fitted on percentiles within the >= $1 cohort. `predict`
# applies no floor. Ranking the served frame over all 5,536 items would hand
# the booster percentiles from a 6x larger, ~72% sub-$1 population -- silently,
# because every column still exists and still lies in [-1, 1].
# ----------------------------------------------------------------------


def _cohort_panel():
    """Four >= $1 items and four penny items, two dates.

    The penny values are interleaved with the cohort's on purpose: if they
    voted, they would move every cohort percentile rather than merely extend
    the tails.
    """
    rows = []
    for date in ("2026-01-01", "2026-01-02"):
        for _i, (item, price, f) in enumerate(
            [
                ("rich_a", 10.0, 1.0),
                ("rich_b", 20.0, 2.0),
                ("rich_c", 30.0, 3.0),
                ("rich_d", 40.0, 4.0),
                ("penny_a", 0.03, 1.5),
                ("penny_b", 0.04, 2.5),
                ("penny_c", 0.05, 3.5),
                ("penny_d", 0.06, 0.5),
            ]
        ):
            rows.append({"item_id": item, "date": pd.Timestamp(date), "price": price, "f": f})
    return pd.DataFrame(rows)






















# ----------------------------------------------------------------------
# The skip set must follow the artifact, not the served frame
#
# Training ranked 32/32 columns; serving ranked 31/32, because macd_missing is
# within-date constant on the predict frame and the date-constant skip fired
# there only (run 31440424106). The column then reaches the booster raw where
# it was fitted ranked.
# ----------------------------------------------------------------------










