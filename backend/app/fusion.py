"""Joint optical/radar evidence; no unvalidated semantic fusion."""

import numpy as np
from fastapi import HTTPException


def joint_statistics(ndwi, optical_mask, vv, vh, radar_mask):
    """Summarise how optical water (NDWI) and radar (VV) agree over the same pixels."""
    if (
        ndwi.shape != vv.shape
        or vv.shape != vh.shape
        or any(mask.shape != ndwi.shape for mask in (optical_mask, radar_mask))
    ):
        raise HTTPException(502, "Optical and SAR grids differ.")
    valid = optical_mask & radar_mask & np.isfinite(ndwi) & np.isfinite(vv) & np.isfinite(vh)
    if not valid.any():
        raise HTTPException(422, "No jointly valid optical and SAR pixels.")
    water = ndwi[valid] > 0.2
    low = vv[valid] < -17
    return {
        "joint_valid_fraction": float(valid.mean()),
        "joint_valid_pixels": int(valid.sum()),
        "optical_water_fraction": float(water.mean()),
        "low_vv_fraction": float(low.mean()),
        "joint_water_signal_fraction": float((water & low).mean()),
        "signal_agreement_fraction": float((water == low).mean()),
        "mean_ndwi": float(ndwi[valid].mean()),
        "mean_vv_db": float(vv[valid].mean()),
        "mean_vh_db": float(vh[valid].mean()),
    }
