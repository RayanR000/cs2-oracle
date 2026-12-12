import numpy as np
import pytest
from models.prediction_contracts import SignedIntervalOffsets


def test_offsets_require_ordered_finite_legs():
    with pytest.raises(ValueError, match="lower_pct"):
        SignedIntervalOffsets(np.array([5.0]), np.array([-5.0]))


def test_offsets_reject_unequal_and_nonfinite():
    with pytest.raises(ValueError, match="same length"):
        SignedIntervalOffsets(np.array([1.0, 2.0]), np.array([3.0]))
    with pytest.raises(ValueError, match="finite"):
        SignedIntervalOffsets(np.array([np.nan]), np.array([1.0]))
