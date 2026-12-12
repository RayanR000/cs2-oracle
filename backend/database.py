"""
ORM table classes: the test-only SQL schema. Production state lives in the Parquet partitions
(`db/ops_store.py`); there is no engine, session factory or migration chain.
"""

from datetime import UTC, datetime

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import declarative_base, relationship

Base = declarative_base()


def utcnow_naive():
    """Return a naive UTC timestamp for compatibility with the current schema."""
    return datetime.now(UTC).replace(tzinfo=None)


class Item(Base):
    """Item model - skins, cases, stickers"""

    __tablename__ = "items"

    id = Column(Integer, primary_key=True)
    item_id = Column(String(255), unique=True, nullable=False)
    name = Column(String(255), nullable=False, index=True)
    type = Column(String(50), nullable=False)  # skin, case, sticker
    icon_url = Column(String(512), nullable=True)
    classid = Column(String(64), nullable=True)
    instanceid = Column(String(64), nullable=True)
    release_date = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=utcnow_naive)
    updated_at = Column(DateTime, default=utcnow_naive, onupdate=utcnow_naive)
    is_backfilled = Column(Integer, default=0)  # boolean: has CSMarketAPI historical series
    is_trainable = Column(Integer, default=0)  # boolean: eligible for the TRAIN universe (non-iflow pre-2026 history)

    # Supply-side metadata (populated from Steam Market type field)
    rarity = Column(
        String(50), nullable=True
    )  # e.g. covert, milspec, restricted, classified, consumer, industrial, base, etc.
    rarity_rank = Column(Integer, nullable=True)  # ordinal 0-6 (higher = rarer)
    weapon_type = Column(String(50), nullable=True)  # e.g. rifle, pistol, smg, knife, glove, sticker, case, charm, etc.

    price_histories = relationship("PriceHistory", back_populates="item", cascade="all, delete-orphan")
    forecasts = relationship("ItemForecast", back_populates="item", cascade="all, delete-orphan")

    __table_args__ = (
        Index("idx_item_type", "type"),
        Index("idx_item_rarity", "rarity"),
        Index("idx_item_weapon_type", "weapon_type"),
    )


class PriceHistory(Base):
    """Price history model - time-series price data"""

    __tablename__ = "price_history"

    # Composite natural primary key — no surrogate id. Saves the pkey index
    # (~80 MB at 2.8M rows) and lets the PK arbitrate the
    # ON CONFLICT (item_id, timestamp, source) upserts used by all writers.
    item_id = Column(Integer, ForeignKey("items.id"), primary_key=True)
    timestamp = Column(DateTime, primary_key=True, index=True)
    price = Column(Float, nullable=False)
    volume = Column(Integer, nullable=True)
    median_price = Column(Float, nullable=True)
    source = Column(String(255), primary_key=True, default="steam")
    created_at = Column(DateTime, default=utcnow_naive)

    item = relationship("Item", back_populates="price_histories")

    __table_args__ = (Index("idx_price_history_source", "source"),)


def backfilled_item_clause():
    """SQLAlchemy filter expression: item has backfilled history.

    Listing endpoints filter on this so the site only surfaces items with
    enough data for charts and analysis; snapshot-tier items stay reachable
    by direct link but are not listed.
    """
    return Item.is_backfilled == 1


class Event(Base):
    """Event model - market-moving events"""

    __tablename__ = "events"

    id = Column(Integer, primary_key=True)
    type = Column(String(50), nullable=False)  # major, update, case_drop, operation
    timestamp = Column(DateTime, nullable=False, index=True)
    description = Column(String(500), nullable=False)
    created_at = Column(DateTime, default=utcnow_naive)

    __table_args__ = (Index("idx_event_type_timestamp", "type", "timestamp"),)


class ItemForecast(Base):
    """ML model forecasts - LightGBM quantile regression predictions"""

    __tablename__ = "item_forecasts"

    id = Column(Integer, primary_key=True)
    item_id = Column(Integer, ForeignKey("items.id"), nullable=False)
    forecast_date = Column(Date, nullable=False)
    horizon_days = Column(Integer, nullable=False)  # 3, 7, 14, or 30
    price_low = Column(Float, nullable=True)  # p10 quantile
    price_mid = Column(Float, nullable=True)  # p50 quantile (median)
    price_high = Column(Float, nullable=True)  # p90 quantile
    current_price = Column(Float, nullable=True)
    direction = Column(String(10), nullable=True)  # up, down, flat
    confidence = Column(String(10), nullable=True)  # low, medium, high
    model_version = Column(String(50), nullable=True)
    # Did the quote this forecast was built from equal its own local median?
    # The cohort split every 2026-08-11 served-signal figure was measured on:
    # rank IC +0.13/+0.16/+0.17 at 3/7/14d where True, ~0 or negative where
    # False. NULL means "not recorded" -- every row predating the column -- and
    # api/serving_policy.py treats it as passing rather than as deviating.
    # `anchor_wedge_pct` is (raw quote / smoothed anchor - 1) * 100, published
    # because the split at exact equality is what was measured and whether the
    # effect is a cliff there or monotone in |p/S - 1| is not.
    anchor_clean = Column(Boolean, nullable=True)
    anchor_wedge_pct = Column(Float, nullable=True)
    # P(the h-day move clears the round-trip cost), ONE-SIDED: the upside
    # exceedance-head probability (`target_exceed_{h}d = ret > thr`, not
    # `|move| > thr`). A disclosed magnitude signal, never a directional call
    # (invariant 4) — the market-orthogonal quantity, served as its own field
    # rather than folded into the band width. NULL means "not recorded": every
    # row predating this column, and every row from an artifact with no
    # exceedance head (EXCEEDANCE_HEAD off, or a degenerate <2-class horizon).
    exceed_p = Column(Float, nullable=True)
    anomaly_p = Column(Float, nullable=True)
    # The served-coverage q_hat multiplier this band was served at, AFTER the
    # prior-day blend (so a transition day records the blended 0.85*m + 0.15*prior,
    # not m). The feedback refit multiplies each row's score by it to recover the
    # BASE-band score; without it a refit over rows served at different multipliers
    # does not converge (docs/changelog/2026-09-23-feedback-factor-refit-composes.md).
    # NULL means "not recorded" -- see served_recalibration.resolve_band_multiplier.
    band_multiplier = Column(Float, nullable=True)
    created_at = Column(DateTime, default=utcnow_naive)

    item = relationship("Item", back_populates="forecasts")

    __table_args__ = (
        UniqueConstraint("item_id", "forecast_date", "horizon_days", name="uq_item_forecast_date_horizon"),
        # Serves "latest forecast per item at horizon h" (the API's distinct-on
        # reads). The unique constraint leads on item_id, so it cannot. The
        # DESC/INCLUDE spelling lives in migration 0030; the model keeps the
        # portable column list.
        Index("idx_forecast_horizon_date", "horizon_days", "forecast_date"),
    )


class User(Base):
    """User model - Steam authentication"""

    __tablename__ = "users"

    id = Column(Integer, primary_key=True)
    steam_id = Column(String(50), unique=True, nullable=False, index=True)
    username = Column(String(255), nullable=True)
    avatar_url = Column(String(500), nullable=True)
    created_at = Column(DateTime, default=utcnow_naive)
    last_login = Column(DateTime, default=utcnow_naive, onupdate=utcnow_naive)


class PredictionAccuracy(Base):
    """Accuracy tracking for ML forecasts.

    Stores aggregated accuracy metrics computed by the backtesting system.
    prediction_type: forecast
    metrics JSON schema:
      - forecast: {mae, rmse, mape, wmape, mape_by_tier, directional_accuracy,
                   interval_coverage, interval_coverage_dollar_basis,
                   interval_n_served_basis, interval_n_fallback_basis,
                   baseline_directional_accuracy,
                   improvement_over_baseline_pp, skill_vs_baseline,
                   conf_gap_pp, conf_high_interval_cov, conf_calibration_error,
                   directional_accuracy_ci_lower, directional_accuracy_ci_upper,
                   mae_ci_lower, mae_ci_upper, sample_count, horizon_days}
    """

    __tablename__ = "prediction_accuracy"

    id = Column(Integer, primary_key=True)
    prediction_type = Column(String(50), nullable=False, index=True)
    evaluation_date = Column(Date, nullable=False, index=True)
    horizon_days = Column(Integer, nullable=True)
    # Price tier of the cohort (0 = <$1 ... 4 = >=$100), or NULL for the
    # all-tiers aggregate row.
    price_tier = Column(Integer, nullable=True)
    model_version = Column(String(50), nullable=True)
    evaluation_window_days = Column(Integer, nullable=True)
    sample_count = Column(Integer, nullable=False, default=0)
    metrics = Column(JSON, nullable=False)
    created_at = Column(DateTime, default=utcnow_naive)

    __table_args__ = (
        Index("idx_accuracy_type_date", "prediction_type", "evaluation_date"),
        UniqueConstraint(
            "prediction_type",
            "evaluation_date",
            "horizon_days",
            "model_version",
            "price_tier",
            name="uq_accuracy_type_date_horizon_model_tier",
        ),
    )


class ForecastOutcome(Base):
    """Per-forecast correctness record.

    Stores whether each individual forecast was correct/wrong when the
    actual price becomes known. Written by backtest_forecasts() during
    the daily accuracy evaluation.
    """

    __tablename__ = "forecast_outcomes"

    id = Column(Integer, primary_key=True)
    forecast_id = Column(Integer, ForeignKey("item_forecasts.id"), nullable=False, index=True)
    item_id = Column(Integer, ForeignKey("items.id"), nullable=False, index=True)
    forecast_date = Column(Date, nullable=False)
    horizon_days = Column(Integer, nullable=False)
    target_date = Column(Date, nullable=False)
    # Nullable: written straight through from item_forecasts.current_price
    # (itself nullable), which may be unset. Never synthesized — a null here
    # means the serving-time snapshot is genuinely missing, distinct from
    # base_price which is always archive-resolved when the row exists.
    current_price = Column(Float, nullable=True)
    predicted_price_low = Column(Float, nullable=True)
    predicted_price_mid = Column(Float, nullable=False)
    predicted_price_high = Column(Float, nullable=True)
    actual_price = Column(Float, nullable=False)
    # The forecast-time leg of actual_ret, resolved by the backtest with the
    # same estimator as actual_price. Distinct from current_price, which is
    # whatever the serving run happened to write and is no longer scored on.
    base_price = Column(Float, nullable=True)
    # Length of the frozen (bit-identical) price run the forecast-date anchor
    # sat on, over the UNSMOOTHED voted series; 0 means a fresh price level.
    # A frozen anchor under-reports, so the return measured from it is the
    # Getmansky-Lo-Makarov MA(k) artifact rather than a market move.
    #
    # A frozen observation, like base_price: resolved from the archive at the
    # same moment, never in _REFRESH_VERDICTS_SQL's SET clause, moved only by
    # --reresolve. NULL means "unknown", NOT zero — every row resolved before
    # 2026-08-08 carries NULL and backtest.scoring buckets those as `unknown`
    # rather than pooling them with the fresh ones.
    #
    # Do not compare this against the raw-series staleness rates: this is a
    # property of a SMOOTHED anchor. The >=$1 cohort reads 0-1.8% stale here
    # and 12-27% on the unsmoothed series the label path sees.
    base_stale_run_days = Column(Integer, nullable=True)
    direction_predicted = Column(String(10), nullable=True)
    # --- DERIVED VERDICTS, REFRESHED TO MATCH CURRENT SCORING ---------------
    # direction_actual, direction_correct, in_interval, abs_error and pct_error
    # are NOT observations. They are metrics derived from base_price /
    # actual_price plus the prediction legs, and the number the backtest reports
    # is re-derived from those actuals on every run by
    # scripts/backtest_accuracy.py::_records_from_frozen_outcomes, which
    # deliberately does not read these columns.
    #
    # The freeze applies to the actuals, not the metrics: a later scoring change
    # (a different FLAT_TOLERANCE, a different interval rule) must land on
    # historical rows with no archive access. So that these stored copies cannot
    # drift away from the reported metric, every scoring run also calls
    # backtest_accuracy._refresh_verdict_columns, which UPDATEs exactly these
    # five columns (plus evaluated_at) wherever they disagree with the current
    # derivation. base_price, actual_price and resolved_at are never in that
    # UPDATE's SET clause — only --reresolve moves them.
    #
    # Consequence for readers: these columns are safe to read as the verdict as
    # of the last backtest run, and no longer go permanently stale awaiting a
    # --reresolve. Two places read them — models/forecaster.py::
    # update_bias_corrections_from_outcomes, which feeds production predict()
    # thresholds and which run_backtest() invokes in the same process right
    # after the refresh (so it sees no staleness at all), and the manual
    # scripts/tiered_breakdown.py, which sees whatever the last backtest run
    # left behind.
    direction_actual = Column(String(10), nullable=True)
    direction_correct = Column(Integer, nullable=False, default=0)
    in_interval = Column(Integer, nullable=True)
    abs_error = Column(Float, nullable=False)
    pct_error = Column(Float, nullable=True)
    model_version = Column(String(50), nullable=True)
    evaluated_at = Column(DateTime, nullable=False, default=utcnow_naive)
    # Set once, when the outcome is first resolved. base_price and
    # actual_price are frozen from that moment; only --reresolve moves them.
    resolved_at = Column(DateTime, nullable=True)

    __table_args__ = (
        Index("idx_outcome_item_eval", "item_id", "evaluated_at"),
        Index("idx_outcome_correct", "direction_correct", "evaluated_at"),
        Index("idx_outcome_evaluated_at", "evaluated_at"),
    )


class ForecastCandidate(Base):
    """Shadow prediction record — exact served challenger predictions.

    Production (`item_forecasts`) is authoritative and unchanged. Candidates
    are never exposed through public schemas. Centre intervals reuse the
    final production interval's percentage offsets (equal geometry).
    """

    __tablename__ = "forecast_candidates"

    id = Column(Integer, primary_key=True)
    item_id = Column(Integer, ForeignKey("items.id"), nullable=False)
    forecast_date = Column(Date, nullable=False)
    horizon_days = Column(Integer, nullable=False)
    component = Column(String(20), nullable=False)  # centre | ranking
    candidate_name = Column(String(50), nullable=False)  # last_price | gbm_q50 | lambdarank_v1
    candidate_version = Column(String(50), nullable=False)
    centre_price = Column(Float, nullable=True)  # centre candidates only
    predicted_price_low = Column(Float, nullable=True)  # centre candidates only
    predicted_price_high = Column(Float, nullable=True)  # centre candidates only
    score = Column(Float, nullable=True)  # ranking candidates only
    anchor_price = Column(Float, nullable=False)
    feature_cutoff_at = Column(DateTime, nullable=False)
    artifact_version = Column(String(50), nullable=True)  # null for featureless candidates
    config_fingerprint = Column(String(64), nullable=False)
    created_at = Column(DateTime, default=utcnow_naive, nullable=False)

    __table_args__ = (
        UniqueConstraint(
            "item_id",
            "forecast_date",
            "horizon_days",
            "component",
            "candidate_name",
            "candidate_version",
            name="uq_forecast_candidate_identity",
        ),
        CheckConstraint("horizon_days IN (3, 7, 14, 30)", name="ck_forecast_candidate_horizon"),
        CheckConstraint("component IN ('centre', 'ranking')", name="ck_forecast_candidate_component"),
        CheckConstraint(
            "(component = 'centre' AND centre_price IS NOT NULL AND predicted_price_low IS NOT NULL "
            "AND predicted_price_high IS NOT NULL AND score IS NULL) OR "
            "(component = 'ranking' AND score IS NOT NULL AND centre_price IS NULL "
            "AND predicted_price_low IS NULL AND predicted_price_high IS NULL)",
            name="ck_forecast_candidate_payload",
        ),
        CheckConstraint(
            "component <> 'centre' OR (predicted_price_low > 0 AND "
            "predicted_price_low <= centre_price AND centre_price <= predicted_price_high)",
            name="ck_forecast_candidate_ordering",
        ),
        Index("idx_candidate_date_horizon_component", "forecast_date", "horizon_days", "component"),
        Index("idx_candidate_item_date", "item_id", "forecast_date"),
    )


class ForecastCandidateOutcome(Base):
    """Frozen candidate outcome — immutable after first successful resolution.

    `base_price`, `actual_price`, and `resolved_at` must be byte-identical to
    the shared production outcome. Only an explicit `--reresolve` maintenance
    path may replace them.
    """

    __tablename__ = "forecast_candidate_outcomes"

    candidate_id = Column(Integer, ForeignKey("forecast_candidates.id", ondelete="CASCADE"), primary_key=True)
    base_price = Column(Float, nullable=False)
    actual_price = Column(Float, nullable=False)
    resolved_at = Column(DateTime, nullable=False)
    absolute_error = Column(Float, nullable=True)
    percentage_error = Column(Float, nullable=True)
    in_interval = Column(Boolean, nullable=True)
    resolution_version = Column(String(50), nullable=False)
