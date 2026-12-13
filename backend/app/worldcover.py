"""ESA WorldCover 2021 (official free 10 m land-cover map) for a box, read from Microsoft Planetary Computer.

This is the reference answer of the Land cover page: official class shares, a Full HD map and the
official legend. Our own Sentinel-2 model stays beside it as the "latest date" estimate.
"""

from __future__ import annotations

import base64
import hashlib
import io
import logging
import threading

import numpy as np

from . import providers

log = logging.getLogger("satquery.worldcover")

COLLECTION = "esa-worldcover"
YEAR = 2021
VERSION = "2.0.0"
SOURCE_URL = "https://esa-worldcover.org/en"
CITATION = "ESA WorldCover 2021, © ESA WorldCover project, CC BY 4.0"
# ESA's own validation of the 2021 map (WorldCover 2021 v200 product validation report: 76.7% global overall accuracy).
OFFICIAL_ACCURACY = 0.767

# Official classes, names and colours (from the product's own legend).
CLASSES = [
    (10, "Tree cover", "#006400"),
    (20, "Shrubland", "#ffbb22"),
    (30, "Grassland", "#ffff4c"),
    (40, "Cropland", "#f096ff"),
    (50, "Built-up", "#fa0000"),
    (60, "Bare / sparse vegetation", "#b4b4b4"),
    (70, "Snow and ice", "#f0f0f0"),
    (80, "Permanent water bodies", "#0064c8"),
    (90, "Herbaceous wetland", "#0096a0"),
    (95, "Mangroves", "#00cf75"),
    (100, "Moss and lichen", "#fae6a0"),
]
# Same grouping our own model was trained with (backend/eval/landcover/common.py):
# 0 other land, 1 built-up, 2 trees and shrubs, 3 water.
TO_MODEL_CLASS = {10: 2, 20: 2, 95: 2, 50: 1, 80: 3, 30: 0, 40: 0, 60: 0, 70: 0, 90: 0, 100: 0}


def _png(rgba: np.ndarray) -> str:
    from PIL import Image

    buffer = io.BytesIO()
    Image.fromarray(rgba, "RGBA").save(buffer, format="PNG", optimize=True)
    return "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode()


def _rgb(hex_colour: str) -> tuple[int, int, int]:
    return tuple(int(hex_colour[i : i + 2], 16) for i in (1, 3, 5))  # type: ignore[return-value]


def read_codes(bbox, size: int = 1920) -> np.ndarray | None:
    """WorldCover class codes on the request grid (0 = no data), or None when nothing could be read."""
    items = providers._stac_search(
        providers.PC_STAC,
        {
            "collections": [COLLECTION],
            "bbox": list(bbox),
            "limit": 20,
            "query": {"esa_worldcover:product_version": {"eq": VERSION}},
        },
    )
    out = np.full((size, size), np.nan, dtype="float32")
    for item in items:
        asset = item.get("assets", {}).get("map")
        if not asset:
            continue
        values = providers.read_window(
            f"{asset['href']}?{providers.SAS.get(COLLECTION)}", tuple(bbox), size, size, "nearest"
        )
        if values is not None:
            out = np.where(np.isnan(out), values, out)
    if not np.isfinite(out).any():
        return None
    return np.nan_to_num(out, nan=0).astype("uint8")


def area_weights(bbox, size: int) -> np.ndarray:
    """Relative ground area of each row of a lat/lon grid (rows near the pole are smaller)."""
    south, north = bbox[1], bbox[3]
    lat = north - (np.arange(size) + 0.5) * (north - south) / size
    return np.cos(np.radians(lat))


def summarise(codes: np.ndarray, bbox) -> dict:
    """Official class shares (area weighted), the Full HD map and the four-group shares."""
    size = codes.shape[0]
    weights = np.broadcast_to(area_weights(bbox, size)[:, None], codes.shape)
    valid = codes > 0
    total = float(weights[valid].sum())
    if total <= 0:
        raise ValueError("no WorldCover pixels in this box")
    classes = []
    rgba = np.zeros((*codes.shape, 4), dtype="uint8")
    for code, name, colour in CLASSES:
        hit = codes == code
        share = float(weights[hit].sum()) / total
        if hit.any():
            rgba[hit] = (*_rgb(colour), 255)
        if share > 0:
            classes.append({"code": code, "name": name, "color": colour, "fraction": round(share, 4)})
    classes.sort(key=lambda c: -c["fraction"])
    groups = np.zeros(4)
    for code, group in TO_MODEL_CLASS.items():
        groups[group] += float(weights[codes == code].sum())
    groups /= total
    map_png = _png(rgba)
    return {
        "source": CITATION,
        "source_url": SOURCE_URL,
        "year": YEAR,
        "official_accuracy": OFFICIAL_ACCURACY,
        "valid_fraction": round(float(valid.mean()), 4),
        "classes": classes,
        "group_fractions": [round(float(v), 4) for v in groups],
        "map_png": map_png,
        "map_sha256": hashlib.sha256(base64.b64decode(map_png.split(",", 1)[1])).hexdigest(),
    }


def model_groups(codes: np.ndarray) -> np.ndarray:
    """WorldCover codes mapped to the four groups of our own model (255 = no data)."""
    lut = np.full(256, 255, dtype="uint8")
    for code, group in TO_MODEL_CLASS.items():
        lut[code] = group
    return lut[codes]


def agreement(codes: np.ndarray, labels: np.ndarray, clear: np.ndarray) -> float | None:
    """Share of pixels where our model's group equals WorldCover's group (both have data)."""
    if labels.shape != codes.shape:
        return None
    groups = model_groups(codes)
    both = clear & (groups != 255)
    if not both.any():
        return None
    return round(float((groups[both] == labels[both]).mean()), 4)


_CACHE: dict[tuple, tuple[dict, np.ndarray]] = {}
_CACHE_LOCK = threading.Lock()


def reference(bbox, size: int = 1920) -> tuple[dict | None, np.ndarray | None]:
    """(summary, codes) for the box; (None, None) when WorldCover is not reachable (page still works)."""
    key = (tuple(round(float(v), 6) for v in bbox), size)
    with _CACHE_LOCK:
        hit = _CACHE.get(key)
    if hit is not None:
        return hit
    try:
        codes = read_codes(bbox, size)
        if codes is None:
            return None, None
        value = (summarise(codes, bbox), codes)
        with _CACHE_LOCK:
            if len(_CACHE) >= 8:  # each entry holds a Full HD map: keep only a few
                _CACHE.pop(next(iter(_CACHE)))
            _CACHE[key] = value
        return value
    except Exception as exc:  # the reference map is optional: the model estimate still answers
        log.warning("WorldCover reference failed: %s: %s", type(exc).__name__, str(exc)[:200])
        return None, None


def water_reference(bbox, size: int = 1920) -> np.ndarray | None:
    """Permanent water (rivers, lakes, sea) from ESA WorldCover on the request grid, or None.

    Rivers covered with floating plants (water hyacinth on the Tapi in Surat) look like vegetation in
    every colour index, so the vegetation measure also leaves out the official water pixels."""
    _, codes = reference(bbox, size)
    return None if codes is None else codes == 80
