"""Text-selected land-cover mask and union extent, never an individual-object box."""

import base64
import hashlib
import re

import numpy as np
from fastapi import HTTPException
from rasterio.io import MemoryFile
from .landcover import png_data_uri


def target_class(question):
    """Find which land-cover class a 'highlight/where' question asks about, if any."""
    if not re.search(r"\b(highlight|outline|locate|where|show.*mask)\b", question, re.I):
        return None
    aliases = {
        "water": r"water|lakes?|rivers?",
        "woody_vegetation": r"forests?|woodland|trees?|vegetation",
        "artificial_surface": r"built.up|urban|buildings?|artificial",
        "other_land": r"other land",
    }
    matches = [
        name for name, pattern in aliases.items() if re.search(r"\b(?:" + pattern + r")\b", question, re.I)
    ]
    if len(matches) != 1:
        raise HTTPException(
            422,
            "Grounding supports one broad class at a time: water, woody vegetation, artificial surface or other land. Individual object grounding is unsupported.",
        )
    return matches[0]


def ground_mask(mask_uri, classes, target, bbox):
    """Build a highlight mask for the requested class in an image."""
    equivalent = {
        "woodland": "woody_vegetation",
        "building": "artificial_surface",
        "road": "artificial_surface",
        "background": "other_land",
    }
    colors = [
        bytes.fromhex(row["color"].removeprefix("#"))
        for row in classes
        if equivalent.get(row["label"], row["label"]) == target
    ]
    with MemoryFile(base64.b64decode(mask_uri.split(",", 1)[1])) as memory, memory.open() as raster:
        rgba = raster.read()
    valid = rgba[3] > 0
    selected = np.zeros(valid.shape, dtype=bool)
    for color in colors:
        selected |= (rgba[:3] == np.frombuffer(color, dtype="uint8")[:, None, None]).all(0)
    selected &= valid
    rgba[:3, ~selected] = 0
    rgba[3] = selected.astype("uint8") * 255
    preview = png_data_uri(rgba)
    digest = hashlib.sha256(base64.b64decode(preview.split(",", 1)[1])).hexdigest()
    rows, cols = np.nonzero(selected)
    pixel_bounds = (
        [int(cols.min()), int(rows.min()), int(cols.max()) + 1, int(rows.max()) + 1] if rows.size else None
    )
    bounds = None
    if pixel_bounds and bbox:
        west, south, east, north = bbox
        x0, y0, x1, y1 = pixel_bounds
        height, width = valid.shape
        bounds = [
            west + x0 / width * (east - west),
            north - y1 / height * (north - south),
            west + x1 / width * (east - west),
            north - y0 / height * (north - south),
        ]
    fraction = float(selected.sum() / valid.sum()) if valid.any() else 0
    return {
        "grounding_target": target,
        "grounding_fraction": fraction,
        "grounding_pixel_bounds": pixel_bounds,
        "grounding_wgs84_bounds": bounds,
        "mask_png": preview,
        "mask_sha256": digest,
        "grounding_mask_sha256": digest,
        "grounding_source_mask_sha256": hashlib.sha256(
            base64.b64decode(mask_uri.split(",", 1)[1])
        ).hexdigest(),
        "answer": f"Model-predicted {target.replace('_',' ')} occupies {fraction:.1%} of valid pixels; the selected-class mask is highlighted.",
        "grounding_limitations": [
            "Mask selects a broad predicted land-cover class. Bounds contain all selected pixels and are not individual-object detections.",
            "Model errors and source resolution limit grounding accuracy; no arbitrary object or phrase grounding is claimed.",
        ],
    }
