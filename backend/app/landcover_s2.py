"""Sentinel-2 land-cover classifier trained on ESA WorldCover 2021 (four app classes).

Why this exists: the earlier compact U-Net (48 Dynamic World scenes) called dusty city trees,
dry fields and bare soil "built-up" (Delhi 98.7 %, Ludhiana 99.3 %, Nairobi ~91 %). This model is
a gradient-boosted classifier over spectral indices (NDVI, NDBI, MNDWI, BSI ...) plus their local
neighbourhood (about 85 m and 250 m), trained on 2021 WorldCover labels from cities and farms in
many countries and checked on held-out places (see backend/eval/landcover/results.json).

ESA WorldCover 2021 (c) ESA WorldCover project / Contains modified Copernicus Sentinel data, CC BY 4.0.
"""

import hashlib
import json
from functools import lru_cache
from pathlib import Path

import numpy as np

MODEL_DIR = Path(__file__).resolve().parents[1] / "models" / "landcover_s2"
MODEL_PATH = MODEL_DIR / "model.txt"
CARD_PATH = MODEL_DIR / "model_card.json"
CLASSES = ("other_land", "artificial_surface", "woody_vegetation", "water")
BAND_ORDER = ("B02", "B03", "B04", "B08", "B11", "B12")


def _ratio(a, b):
    return np.divide(a - b, a + b, out=np.zeros_like(a), where=np.abs(a + b) > 1e-6)


def _box_mean(x, size):
    """Mean over a size x size window (edges use the available pixels)."""
    from scipy.ndimage import uniform_filter

    return uniform_filter(x, size=size, mode="nearest")


def feature_stack(reflectance: np.ndarray, clear: np.ndarray) -> np.ndarray:
    """Per-pixel features (n_features, H, W) from six reflectance bands and the clear mask."""
    refl = np.clip(np.nan_to_num(reflectance.astype("float32")), 0, 1)
    blue, green, red, nir, swir1, swir2 = refl
    ndvi = _ratio(nir, red)
    ndwi = _ratio(green, nir)
    mndwi = _ratio(green, swir1)
    ndbi = _ratio(swir1, nir)
    bsi = _ratio(swir1 + red, nir + blue)
    swir_ratio = np.divide(swir2, swir1, out=np.zeros_like(swir1), where=swir1 > 1e-4)
    bright = refl.mean(0)
    base = [*refl, ndvi, ndwi, mndwi, ndbi, bsi, swir_ratio, bright]
    # Fill cloudy pixels with the clear-area mean so neighbourhood features are not dragged to zero.
    weight = clear.astype("float32")
    context = []
    for layer in (ndvi, ndbi, mndwi, bright):
        for size in (3, 9):
            w = _box_mean(weight, size)
            mean = np.divide(_box_mean(layer * weight, size), w, out=np.zeros_like(layer), where=w > 1e-3)
            sq = np.divide(
                _box_mean(layer * layer * weight, size), w, out=np.zeros_like(layer), where=w > 1e-3
            )
            context += [mean, np.sqrt(np.maximum(sq - mean * mean, 0))]
    return np.stack(base + context).astype("float32")


@lru_cache(maxsize=1)
def load():
    """Load the booster once and verify it against its model card."""
    import lightgbm

    card = json.loads(CARD_PATH.read_text())
    text = MODEL_PATH.read_bytes()
    if hashlib.sha256(text).hexdigest() != card["model_sha256"]:
        raise ValueError("land-cover model hash mismatch")
    booster = lightgbm.Booster(model_str=text.decode())
    return booster, card


# Training grid: 512 pixels across a 0.13 degree box (about 28 m per pixel at the equator).
# The neighbourhood features (3 x 3 and 9 x 9 windows = about 85 m and 250 m) only mean the
# same thing when the app classifies on this same pixel size. Classifying a Full HD grid
# (about 7 m per pixel) shrank those windows four times: dusty trees, dry fields and bare
# ground then looked like roofs (Delhi, Ludhiana, Nairobi too built-up) and LightGBM had to
# score 3.7 million pixels instead of about 0.26 million (the slow part).
TRAIN_DEG_PER_PIXEL = 0.13 / 512
MIN_GRID, MAX_GRID = 128, 1024
# The scoring of 1,200 trees per pixel is the slow part of a big box (about 36 s for a 50 km box on
# 2 threads). Land-cover runs one at a time (landcover_jobs), so 4 threads (the M4's performance
# cores) halve the wait without starving the rest of the app. Results are identical.
PREDICT_THREADS = 4
PREDICT_ROWS = 1 << 30  # pixels scored in one go (the light server: fewer, for less memory; same result)


def model_grid(bbox) -> tuple[int, int]:
    """(width, height) in pixels that matches the training pixel size for this box."""
    west, south, east, north = bbox
    width = int(round((east - west) / TRAIN_DEG_PER_PIXEL))
    height = int(round((north - south) / TRAIN_DEG_PER_PIXEL))
    return (min(MAX_GRID, max(MIN_GRID, width)), min(MAX_GRID, max(MIN_GRID, height)))


def probabilities(reflectance: np.ndarray, clear: np.ndarray) -> np.ndarray:
    """Class probabilities (4, H, W), smoothed over 3 x 3."""
    booster, _ = load()
    features = feature_stack(reflectance, clear)
    n, h, w = features.shape
    rows = features.reshape(n, -1).T
    probs = np.concatenate(
        [
            booster.predict(rows[start : start + PREDICT_ROWS], num_threads=PREDICT_THREADS)
            for start in range(0, len(rows), PREDICT_ROWS)
        ]
    ).T.reshape(len(CLASSES), h, w)
    return np.stack([_box_mean(p.astype("float32"), 3) for p in probs])


def predict(reflectance: np.ndarray, clear: np.ndarray) -> np.ndarray:
    """Class index (0-3) for every pixel; probabilities are smoothed over 3 x 3 before argmax."""
    return probabilities(reflectance, clear).argmax(0).astype("uint8")


def upsample(array: np.ndarray, height: int, width: int, order: int = 1) -> np.ndarray:
    """Resize (C, h, w) or (h, w) to the output size (order 1 = smooth, 0 = nearest)."""
    from scipy.ndimage import zoom

    if array.shape[-2:] == (height, width):
        return array
    factors = (height / array.shape[-2], width / array.shape[-1])
    if array.ndim == 3:
        factors = (1, *factors)
    return zoom(array, factors, order=order, mode="nearest", grid_mode=True)


def predict_full_hd(reflectance: np.ndarray, clear: np.ndarray, height: int, width: int) -> np.ndarray:
    """Classify on the training grid, then draw smooth Full HD class edges.

    Probabilities (not labels) are upsampled, so boundaries follow the model's confidence
    instead of showing blocky 28 m squares.
    """
    probs = probabilities(reflectance, clear)
    return upsample(probs, height, width, order=1).argmax(0).astype("uint8")


def to_model_grid(reflectance: np.ndarray, clear: np.ndarray, bbox) -> tuple[np.ndarray, np.ndarray]:
    """Nearest-neighbour resample of a Full HD download onto the training grid (as training read it)."""
    width, height = model_grid(bbox)
    h, w = clear.shape
    if (h, w) == (height, width):
        return reflectance, clear
    rows = np.minimum(((np.arange(height) + 0.5) * h / height).astype(int), h - 1)
    cols = np.minimum(((np.arange(width) + 0.5) * w / width).astype(int), w - 1)
    return reflectance[:, rows][:, :, cols], clear[rows][:, cols]


def predict_for_bbox(reflectance: np.ndarray, clear: np.ndarray, bbox) -> np.ndarray:
    """What the app runs: classify on the training pixel size, draw on the download's own (Full HD) grid."""
    small_refl, small_clear = to_model_grid(reflectance, clear, bbox)
    if not small_clear.any():
        small_clear = np.ones_like(small_clear)
    h, w = clear.shape
    return predict_full_hd(small_refl, small_clear, h, w)
