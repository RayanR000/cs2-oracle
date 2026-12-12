"""The ByMykel metadata features were removed (refuted 2026-08-06). An artifact
that was trained with them needs a feature matrix this code can no longer build,
so it must refuse to load rather than serve a booster against missing columns."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

from models.forecaster import IncompatibleModelArtifact, ItemForecaster


def _forecaster():
    return ItemForecaster.__new__(ItemForecaster)


def test_an_artifact_trained_with_the_bundle_refuses_to_load():
    meta = {"model_artifact_version": ItemForecaster.MODEL_ARTIFACT_VERSION, "bymykel_metadata": True}
    with pytest.raises(IncompatibleModelArtifact, match="BYMYKEL_METADATA"):
        _forecaster()._check_artifact_version(meta)


def test_an_artifact_without_the_bundle_loads():
    meta = {"model_artifact_version": ItemForecaster.MODEL_ARTIFACT_VERSION, "bymykel_metadata": False}
    _forecaster()._check_artifact_version(meta)


def test_a_pre_flag_artifact_reads_as_trained_without_it():
    meta = {"model_artifact_version": ItemForecaster.MODEL_ARTIFACT_VERSION}
    _forecaster()._check_artifact_version(meta)


def test_an_artifact_trained_on_rank_transformed_features_refuses_to_load():
    """CROSS_SECTIONAL_RANK was removed (refuted 2026-08-11); serving such an
    artifact would feed its booster raw values from a different input space."""
    meta = {"model_artifact_version": ItemForecaster.MODEL_ARTIFACT_VERSION, "cross_sectional_rank": True}
    with pytest.raises(IncompatibleModelArtifact, match="CROSS_SECTIONAL_RANK"):
        _forecaster()._check_artifact_version(meta)
