"""Aligned RGB pair comparison; radiometric differences are not land-cover truth."""

import hashlib

import numpy as np
from fastapi import HTTPException
from rasterio.io import MemoryFile

from .landcover import CLASS_NAMES, MODEL_SHA256, png_data_uri, predict_labels, read_rgb


def analyze_pair(before: bytes, after: bytes) -> dict:
    """Compare land cover between two aligned uploaded rasters."""
    with MemoryFile(before) as bm, bm.open() as b, MemoryFile(after) as am, am.open() as a:
        if not b.crs or b.crs != a.crs or b.transform != a.transform or b.shape != a.shape:
            raise HTTPException(
                422,
                "Both images must share an identical CRS, pixel grid, dimensions and bounds. Align them before uploading.",
            )
        grid = {"crs": str(b.crs), "transform": list(b.transform), "width": b.width, "height": b.height}
    b, bv = read_rgb(before)
    a, av = read_rgb(after)
    valid = bv & av
    if not valid.any():
        raise HTTPException(422, "The pair has no common valid pixels.")
    delta = np.abs(a.astype("float32") - b.astype("float32")).mean(axis=0) / 255
    changed = delta > 0.1
    before_labels, after_labels = predict_labels(b), predict_labels(a)
    transitions = np.bincount(
        (before_labels[valid] * len(CLASS_NAMES) + after_labels[valid]).astype("int64"),
        minlength=len(CLASS_NAMES) ** 2,
    ).reshape(len(CLASS_NAMES), len(CLASS_NAMES))
    before_fractions = transitions.sum(axis=1) / valid.sum()
    after_fractions = transitions.sum(axis=0) / valid.sum()
    class_changes = [
        {
            "label": name,
            "before_fraction": float(before_fractions[i]),
            "after_fraction": float(after_fractions[i]),
            "delta_percentage_points": float((after_fractions[i] - before_fractions[i]) * 100),
        }
        for i, name in enumerate(CLASS_NAMES)
    ]
    alpha = (valid.astype("uint8") * 255)[None]
    mask = np.zeros_like(b)
    mask[0, changed] = 255
    fraction = float(changed[valid].mean())
    return {
        "answer": f"{fraction:.1%} of common valid sampled pixels exceed the RGB difference threshold.",
        "changed_fraction": fraction,
        "mean_absolute_rgb_difference": float(delta[valid].mean()),
        "threshold": 0.1,
        "units": "mean absolute RGB channel difference / 255",
        "experimental_class_changes": class_changes,
        "class_transition_pixel_counts": transitions.tolist(),
        "class_order": list(CLASS_NAMES),
        "model_sha256": MODEL_SHA256,
        "valid_fraction": float(valid.mean()),
        "grid": grid,
        "before_sha256": hashlib.sha256(before).hexdigest(),
        "after_sha256": hashlib.sha256(after).hexdigest(),
        "before_png": png_data_uri(np.concatenate((b, alpha)), smooth=True),
        "after_png": png_data_uri(np.concatenate((a, alpha)), smooth=True),
        "change_png": png_data_uri(np.concatenate((mask, alpha))),
        "limitations": [
            "RGB radiometric differences can reflect clouds, exposure, season or shadows.",
            "Class transitions use the experimental aerial RGB model; predictions are not validated change ground truth and are unreliable for Sentinel-2 mapping.",
            "Both aligned sources are bilinearly sampled to 512×512 for measuring (pictures are enlarged to 1920 px for display); alpha and no-data are excluded. No area or individual-object change is inferred.",
        ],
    }
