import numpy as np
import pytest
from fastapi import HTTPException
from app.fusion import joint_statistics


def test_known_joint_evidence_uses_only_common_valid_pixels():
    a = np.array([[.4, .4], [0, 0]])
    vv = np.array([[-20, -10], [-20, -10]])
    mask = np.array([[True, True], [True, False]])
    result = joint_statistics(a, mask, vv, vv-3, np.ones((2, 2), bool))
    assert result["joint_valid_pixels"] == 3
    assert result["joint_water_signal_fraction"] == pytest.approx(1/3)
    assert result["optical_water_fraction"] == pytest.approx(2/3)


def test_empty_joint_mask_and_grid_mismatch_fail():
    a = np.ones((2, 2))
    with pytest.raises(HTTPException):
        joint_statistics(a, a.astype(bool), a, a, np.zeros((2, 2), bool))
    with pytest.raises(HTTPException):
        joint_statistics(a, a.astype(bool), np.ones((3, 2)), a, a.astype(bool))
