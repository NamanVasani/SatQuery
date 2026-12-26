"""Crop-type classifier for Indian farmland (rabi season), trained on AgriFieldNet field labels.

Imagery comes from the free AWS Open Data Sentinel-2 L2A COGs found through the Element84
Earth Search STAC API (no key, no Copernicus processing quota). The same feature code is used
for training (backend/eval/crop_type/) and for the API, so training and serving cannot drift.
"""

from __future__ import annotations

import hashlib
import json
import math
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from functools import lru_cache
from pathlib import Path

import numpy as np

from . import heavy_work

EARTH_SEARCH_URL = "https://earth-search.aws.element84.com/v1/search"
COLLECTION = "sentinel-2-l2a"
MODEL_DIR = Path(__file__).resolve().parents[1] / "models" / "crop_type"
MODEL_PATH = MODEL_DIR / "model.joblib"  # v2 random forest (v1 was LightGBM model.txt)
META_PATH = MODEL_DIR / "model_card.json"

# Rabi season: 1 November of the previous year to 30 April of the season year.
SEASON_START = (11, 1)
SEASON_DAYS = 181
GRID_STEP = 10
GRID = np.arange(0, SEASON_DAYS, GRID_STEP)  # 19 points, day-of-season
SCENE_BIN_DAYS = 20  # keep the clearest scene in each 20-day window
MAX_SCENE_CLOUD = 60
# All reads are at 20 m: red from the COG's 2x overview, narrow NIR (B8A), SWIR (B11), scene classes.
# One 20 m tile covers ~20 km, so many fields share one download (important on slow links).
BANDS = ("red", "nir08", "swir16", "scl")
CLEAR_SCL = (4, 5, 6)  # vegetation, bare soil, water
MIN_CLEAR_OBS = 4

CLASSES = ("wheat", "mustard", "sugarcane", "rice", "maize", "other_crop", "fallow")
# Below this season-peak NDVI nothing is growing at the point (no crop, and not a fallow field either).
NO_CROP_PEAK_NDVI = 0.25
CLASS_LABELS = {
    "wheat": "Wheat",
    "mustard": "Mustard",
    "sugarcane": "Sugarcane",
    "rice": "Rice",
    "maize": "Maize",
    "other_crop": "Other crop (lentil, gram, pea, potato, garlic, coriander, berseem)",
    "fallow": "No crop / fallow",
}
# AgriFieldNet raster label value -> our class.
AGRIFIELDNET_MAP = {
    1: "wheat",
    2: "mustard",
    3: "other_crop",
    4: "fallow",
    5: "other_crop",
    6: "sugarcane",
    8: "other_crop",
    9: "maize",
    13: "other_crop",
    14: "other_crop",
    15: "other_crop",
    16: "other_crop",
    36: "rice",
}

CAVEATS = [
    "Learned from fields in eastern Uttar Pradesh and western Bihar in one winter (rabi) season. "
    "In other states, years or the monsoon (kharif) season, treat answers as guesses.",
    "Rice and maize could not be checked (too few known fields), so those answers are marked 'not tested'. "
    "Cotton cannot be detected.",
    "It reads one small 20 m spot at the point you pick, so small or mixed fields and field edges are often wrong.",
    "Cloudy seasons leave gaps in the curve; with fewer than 4 clear dates no answer is given.",
    "The percentages show how sure SatQuery is, not a guarantee.",
]


# Rough box around the labelled AgriFieldNet fields the model learned from (mostly Uttar Pradesh and
# Bihar, a few test fields further south and west): west, south, east, north.
TRAINED_AREA = (76.0, 18.5, 88.5, 29.5)
TRAINED_AREA_TEXT = "mainly Uttar Pradesh and Bihar"


def in_trained_area(lon: float, lat: float) -> bool:
    """True when the point lies in the area the model learned from."""
    west, south, east, north = TRAINED_AREA
    return west <= lon <= east and south <= lat <= north


def _with_area(result: dict, lon: float, lat: float) -> dict:
    """Add the trained-area flag (and a plain note when the point is outside it)."""
    inside = in_trained_area(lon, lat)
    out = {**result, "in_trained_area": inside}
    if not inside:
        out["trained_area_note"] = (
            f"This point is outside the area the model learned from ({TRAINED_AREA_TEXT}). "
            "Crops and sowing dates differ here, so the answer below is only a rough guess."
        )
    return out


def season_window(season_year: int) -> tuple[date, date]:
    """Return the first and last day of the rabi season that ends in season_year."""
    start = date(season_year - 1, *SEASON_START)
    return start, start + timedelta(days=SEASON_DAYS - 1)


def latest_complete_season(today: date | None = None) -> int:
    """Return the most recent season year whose season has ended."""
    today = today or date.today()
    _, end = season_window(today.year)
    return today.year if today > end else today.year - 1


# ---------------------------------------------------------------- scene search


def _point_in_ring(lon: float, lat: float, ring: list) -> bool:
    inside = False
    for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1]):
        if (y1 > lat) != (y2 > lat) and lon < (x2 - x1) * (lat - y1) / (y2 - y1) + x1:
            inside = not inside
    return inside


def covers(geometry: dict, lon: float, lat: float) -> bool:
    """True when a GeoJSON Polygon/MultiPolygon contains the point (outer rings only)."""
    if geometry.get("type") == "Polygon":
        polys = [geometry["coordinates"]]
    elif geometry.get("type") == "MultiPolygon":
        polys = geometry["coordinates"]
    else:
        return False
    return any(_point_in_ring(lon, lat, [tuple(p[:2]) for p in poly[0]]) for poly in polys)


def search_items(client, bbox: list[float], season_year: int) -> list[dict]:
    """Search Earth Search for all season scenes touching bbox (paginates)."""
    start, end = season_window(season_year)
    body = {
        "collections": [COLLECTION],
        "bbox": bbox,
        "datetime": f"{start.isoformat()}T00:00:00Z/{end.isoformat()}T23:59:59Z",
        "limit": 200,
        "query": {"eo:cloud_cover": {"lt": MAX_SCENE_CLOUD}},
    }
    items: list[dict] = []
    url, payload = EARTH_SEARCH_URL, body
    for _ in range(20):
        response = client.post(url, json=payload, timeout=60)
        response.raise_for_status()
        page = response.json()
        items += page.get("features", [])
        nxt = next((link for link in page.get("links", []) if link.get("rel") == "next"), None)
        if not nxt:
            break
        url, payload = nxt["href"], nxt.get("body") or body
    return items


def select_scenes(items: list[dict], lon: float, lat: float, season_year: int) -> list[dict]:
    """Pick the clearest scene per 15-day window from the single MGRS tile with most cover.

    Using one tile keeps the pixel grid fixed across dates.
    """
    start, _ = season_window(season_year)
    usable = [i for i in items if covers(i.get("geometry", {}), lon, lat)]
    if not usable:
        return []
    tiles: dict[str, list[dict]] = {}
    for item in usable:
        tiles.setdefault(item["properties"].get("grid:code", item["id"][4:9]), []).append(item)
    best_tile = max(tiles.values(), key=len)
    chosen: dict[int, dict] = {}
    for item in best_tile:
        when = datetime.fromisoformat(item["properties"]["datetime"].replace("Z", "+00:00")).date()
        day = (when - start).days
        if not 0 <= day < SEASON_DAYS:
            continue
        slot = day // SCENE_BIN_DAYS
        cloud = item["properties"].get("eo:cloud_cover", 100)
        if slot not in chosen or cloud < chosen[slot]["properties"].get("eo:cloud_cover", 100):
            chosen[slot] = item
    return [chosen[k] for k in sorted(chosen)]


# ---------------------------------------------------------------- pixel reading


def _scale_offset(item: dict, band: str) -> tuple[float, float]:
    """Scale and offset that turn a COG value into surface reflectance.

    Earth Search lists offset -0.1 for processing baseline 04.00+, but when it has already removed
    that offset from the pixel values (earthsearch:boa_offset_applied = true) it must not be applied
    again. Applying it twice makes red reflectance negative and breaks NDVI.
    """
    meta = (item["assets"][band].get("raster:bands") or [{}])[0]
    scale, offset = float(meta.get("scale", 0.0001)), float(meta.get("offset", 0.0))
    if item.get("properties", {}).get("earthsearch:boa_offset_applied") is True:
        offset = 0.0
    return scale, offset


GDAL_ENV = dict(
    GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR",
    CPL_VSIL_CURL_ALLOWED_EXTENSIONS=".tif",
    GDAL_HTTP_MAX_RETRY=3,
    GDAL_HTTP_TIMEOUT=60,
    GDAL_HTTP_RETRY_DELAY=1,
    VSI_CACHE="TRUE",
    GDAL_CACHEMAX=256,
)


def read_points(item: dict, points: list[tuple[float, float]]) -> np.ndarray:
    """Read red, NIR (B8A) and SWIR (B11) reflectance of the 20 m pixel at each lon/lat.

    Returns an array (n_points, 3) with NaN where the pixel is cloudy, shadowed or outside the scene.
    """
    import rasterio
    from rasterio.warp import transform
    from rasterio.windows import Window

    out = np.full((len(points), 3), np.nan, dtype="float32")
    heavy_work.check_time()
    with rasterio.Env(**GDAL_ENV):
        handles = {
            b: rasterio.open(item["assets"][b]["href"], **({"overview_level": 0} if b == "red" else {}))
            for b in BANDS
        }
        try:
            scl_ds = handles["scl"]
            xs, ys = transform("EPSG:4326", scl_ds.crs, [p[0] for p in points], [p[1] for p in points])
            for k, (x, y) in enumerate(zip(xs, ys)):
                row, col = scl_ds.index(x, y)
                if not (0 <= row < scl_ds.height and 0 <= col < scl_ds.width):
                    continue
                win = Window(col, row, 1, 1)
                if int(scl_ds.read(1, window=win)[0, 0]) not in CLEAR_SCL:
                    continue
                values = []
                for band in ("red", "nir08", "swir16"):
                    ds = handles[band]
                    r, c = (row, col) if ds.shape == scl_ds.shape else ds.index(x, y)
                    dn = float(ds.read(1, window=Window(c, r, 1, 1))[0, 0])
                    scale, offset = _scale_offset(item, band)
                    values.append(dn * scale + offset if dn > 0 else np.nan)
                out[k] = values
        finally:
            for handle in handles.values():
                handle.close()
    return out


def item_day(item: dict, season_year: int) -> int:
    """Day of season (0 = 1 November) of a STAC item."""
    start, _ = season_window(season_year)
    when = datetime.fromisoformat(item["properties"]["datetime"].replace("Z", "+00:00")).date()
    return (when - start).days


# ---------------------------------------------------------------- features


def indices(obs: np.ndarray) -> dict[str, np.ndarray]:
    """NDVI, EVI2 and NDMI (Gao's NDWI from NIR and SWIR) from red/nir/swir16 rows."""
    # L2A reflectance can dip slightly below zero over dark targets; clip so indices stay in range.
    clipped = np.clip(obs, 0.001, None)
    red, nir, swir = clipped[:, 0], clipped[:, 1], clipped[:, 2]
    with np.errstate(divide="ignore", invalid="ignore"):
        ndvi = (nir - red) / (nir + red)
        evi2 = 2.5 * (nir - red) / (nir + 2.4 * red + 1.0)
        ndmi = (nir - swir) / (nir + swir)
    return {"ndvi": ndvi, "evi2": evi2, "ndmi": ndmi}


def _interp(days: np.ndarray, values: np.ndarray) -> np.ndarray:
    ok = np.isfinite(values)
    return np.interp(GRID, days[ok], values[ok])


def _crossing(curve: np.ndarray, level: float, peak: int, rising: bool) -> float:
    rng = range(0, peak + 1) if rising else range(peak, len(curve))
    for i in rng:
        if (curve[i] >= level) if rising else (curve[i] <= level):
            return float(GRID[i])
    return float(GRID[peak] if rising else GRID[-1])


FEATURE_NAMES: list[str] = (
    [f"ndvi_d{d:03d}" for d in GRID]
    + [f"evi2_d{d:03d}" for d in GRID]
    + [f"ndmi_d{d:03d}" for d in GRID]
    + [
        "ndvi_max",
        "ndvi_min",
        "ndvi_mean",
        "ndvi_std",
        "ndvi_amplitude",
        "ndvi_peak_day",
        "green_up_day",
        "senescence_day",
        "season_length",
        "ndvi_area",
        "ndmi_mean",
        "ndmi_max",
        "red_median",
        "nir_median",
        "swir16_median",
        "clear_obs",
    ]
)
SIMPLE_FEATURES = ["ndvi_max", "ndvi_min", "ndvi_mean", "ndvi_std", "ndmi_mean", "red_median", "nir_median"]


def build_features(days: np.ndarray, obs: np.ndarray) -> tuple[np.ndarray, dict] | None:
    """Turn one spot's dated observations into the model's feature vector.

    Returns None if there are fewer than MIN_CLEAR_OBS clear dates.
    """
    days = np.asarray(days, dtype=float)
    obs = np.asarray(obs, dtype="float32")
    ok = np.isfinite(obs).all(axis=1)
    if ok.sum() < MIN_CLEAR_OBS:
        return None
    days, obs = days[ok], obs[ok]
    order = np.argsort(days)
    days, obs = days[order], obs[order]
    idx = indices(obs)
    curves = {k: _interp(days, v) for k, v in idx.items()}
    ndvi = curves["ndvi"]
    peak = int(np.argmax(ndvi))
    lo, hi = float(ndvi.min()), float(ndvi.max())
    half = lo + 0.5 * (hi - lo)
    green_up = _crossing(ndvi, half, peak, True)
    senescence = _crossing(ndvi, half, peak, False)
    extra = [
        hi,
        lo,
        float(ndvi.mean()),
        float(ndvi.std()),
        hi - lo,
        float(GRID[peak]),
        green_up,
        senescence,
        senescence - green_up,
        float(np.trapezoid(np.clip(ndvi, 0, None), GRID) / GRID[-1]),
        float(curves["ndmi"].mean()),
        float(curves["ndmi"].max()),
        float(np.median(obs[:, 0])),
        float(np.median(obs[:, 1])),
        float(np.median(obs[:, 2])),
        float(len(days)),
    ]
    vector = np.concatenate([curves["ndvi"], curves["evi2"], curves["ndmi"], np.array(extra)]).astype(
        "float32"
    )
    info = {
        "ndvi_curve": [round(float(v), 4) for v in ndvi],
        "observations": [
            {"day": int(d), "ndvi": round(float(v), 4)} for d, v in zip(days, idx["ndvi"]) if np.isfinite(v)
        ],
        "phenology": {
            "green_up_day": green_up,
            "peak_day": float(GRID[peak]),
            "senescence_day": senescence,
            "peak_ndvi": round(hi, 4),
        },
    }
    return vector, info


# ---------------------------------------------------------------- model


class ModelMissing(RuntimeError):
    """The trained model file is not available or failed its checksum."""


class _Model:
    """Uniform predict(X) -> class probabilities for a LightGBM booster or a scikit-learn forest."""

    def __init__(self, inner, fmt: str, n_classes: int):
        self.inner, self.fmt, self.n_classes = inner, fmt, n_classes

    def num_feature(self) -> int:
        return self.inner.num_feature() if self.fmt == "lightgbm" else int(self.inner.n_features_in_)

    def predict(self, X, num_threads: int = 1):
        if self.fmt == "lightgbm":
            return self.inner.predict(X, num_threads=num_threads)
        probs = np.zeros((len(X), self.n_classes))
        probs[:, self.inner.classes_] = self.inner.predict_proba(X)
        return probs


@lru_cache(maxsize=1)
def load_model():
    """Load the model and its card. The file must match the SHA-256 in the card before it is opened."""
    if not META_PATH.is_file():
        raise ModelMissing("The crop-type model files are missing (backend/models/crop_type).")
    card = json.loads(META_PATH.read_text())
    path = MODEL_DIR / card.get("model_file", "model.txt")
    if not path.is_file():
        raise ModelMissing("The crop-type model files are missing (backend/models/crop_type).")
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != card.get("model_sha256"):
        raise ModelMissing("The crop-type model failed its integrity check.")
    fmt = card.get("model_format", "lightgbm")
    if fmt == "lightgbm":
        import lightgbm as lgb

        inner = lgb.Booster(model_str=raw.decode())
    elif fmt == "sklearn_joblib":
        import joblib

        inner = joblib.load(path)  # only after the checksum above proved it is our own file
        inner.n_jobs = 1
    else:
        raise ModelMissing(f"Unknown crop-type model format {fmt!r}.")
    return _Model(inner, fmt, len(card["classes"])), card


MIN_TEST_FIELDS = 10


def tested_classes(card: dict) -> set[str]:
    """Classes with enough held-out test fields to have a measured accuracy."""
    if "tested_classes" in card:
        return set(card["tested_classes"])
    per_class = card.get("metrics", {}).get("model", {}).get("per_class", {})
    return {c for c, m in per_class.items() if m.get("support", 0) >= MIN_TEST_FIELDS}


def _named(names: list[str], prefix: str) -> list[int]:
    return [i for i, f in enumerate(names) if f.startswith(prefix)]


V3_EXTRA_NAMES = (
    [f"ndvi_step_d{int(d):03d}" for d in GRID[1:]]
    + [f"ndmi_minus_ndvi_d{int(d):03d}" for d in GRID]
    + ["late_minus_early_ndvi", "peak_minus_mid_ndvi", "lat", "lon"]
)


def v3_features(X: np.ndarray, lon, lat) -> np.ndarray:
    """v3 inputs = v2 features + curve steps, moisture-minus-greenness and the field's location.

    X is (n, len(FEATURE_NAMES)); lon/lat are scalars or (n,) arrays. Location is a hint about the
    local crop mix (the same box of India grows similar crops); it is known for every request.
    """
    X = np.atleast_2d(X)
    nd = X[:, _named(FEATURE_NAMES, "ndvi_d")]
    nm = X[:, _named(FEATURE_NAMES, "ndmi_d")]
    n = len(X)
    extra = np.column_stack(
        [
            np.diff(nd, axis=1),
            nm - nd,
            nd[:, 11:15].mean(1) - nd[:, 0:4].mean(1),
            nd[:, 13:16].mean(1) - nd[:, 9:12].mean(1),
            np.broadcast_to(np.asarray(lat, float), (n,)),
            np.broadcast_to(np.asarray(lon, float), (n,)),
        ]
    )
    return np.hstack([X, extra])


def model_input(vector: np.ndarray, lon: float, lat: float, card: dict) -> np.ndarray:
    """The row the loaded model expects (v2: base features; v3: base + extra + location)."""
    if card.get("feature_set") == "v3":
        return v3_features(vector.reshape(1, -1), lon, lat)
    return vector.reshape(1, -1)


def predict_vector(
    vector: np.ndarray, lon: float | None = None, lat: float | None = None
) -> list[tuple[str, float]]:
    """Return (class, probability) sorted from most to least likely."""
    booster, card = load_model()
    if card.get("feature_set") == "v3" and (lon is None or lat is None):
        raise ValueError("This crop model needs the field location.")
    row = model_input(vector, lon or 0.0, lat or 0.0, card)
    probs = booster.predict(row, num_threads=1)[0]
    classes = card["classes"]
    return sorted(zip(classes, (float(p) for p in probs)), key=lambda kv: -kv[1])


# ---------------------------------------------------------------- inference with cache

_cache_lock = threading.Lock()
_cache: dict[tuple, tuple[float, dict]] = {}
CACHE_SECONDS = 7 * 24 * 3600
CACHE_DIR: Path | None = None  # set by the app to persist results between restarts


def _cache_key(lon: float, lat: float, season_year: int) -> tuple:
    return (round(lon, 4), round(lat, 4), int(season_year))


def _disk_path(key: tuple) -> Path | None:
    if CACHE_DIR is None:
        return None
    name = hashlib.sha256(json.dumps(key).encode()).hexdigest()[:24]
    return CACHE_DIR / f"crop-{name}.json"


def cached(key: tuple) -> dict | None:
    """Return a stored result for key if it is fresh."""
    with _cache_lock:
        hit = _cache.get(key)
    if hit and time.time() - hit[0] < CACHE_SECONDS:
        return hit[1]
    path = _disk_path(key)
    if path and path.is_file() and time.time() - path.stat().st_mtime < CACHE_SECONDS:
        result = json.loads(path.read_text())
        with _cache_lock:
            _cache[key] = (path.stat().st_mtime, result)
        return result
    return None


def store(key: tuple, result: dict) -> None:
    """Remember a result in memory and, if configured, on disk."""
    heavy_work.check_whole()
    with _cache_lock:
        _cache[key] = (time.time(), result)
        if len(_cache) > 512:
            _cache.pop(next(iter(_cache)))
    path = _disk_path(key)
    if path:
        path.parent.mkdir(parents=True, exist_ok=True)
        heavy_work.save_whole(path, lambda file: file.write(json.dumps(result).encode()))


def fetch_series(
    client, lon: float, lat: float, season_year: int
) -> tuple[np.ndarray, np.ndarray, list[dict]]:
    """Find and read the season's Sentinel-2 observations at one spot."""
    pad = 0.01
    items = search_items(client, [lon - pad, lat - pad, lon + pad, lat + pad], season_year)
    scenes = select_scenes(items, lon, lat, season_year)
    if not scenes:
        return np.zeros(0), np.zeros((0, 3)), []
    with ThreadPoolExecutor(max_workers=4) as pool:
        rows = list(pool.map(heavy_work.carry(lambda it: read_points(it, [(lon, lat)])[0]), scenes))
    days = np.array([item_day(it, season_year) for it in scenes], dtype=float)
    used = [
        {
            "id": it["id"],
            "date": it["properties"]["datetime"][:10],
            "cloud_cover": round(float(it["properties"].get("eo:cloud_cover", 0)), 1),
            "clear_at_point": bool(np.isfinite(row).all()),
        }
        for it, row in zip(scenes, rows)
    ]
    return days, np.vstack(rows), used


def in_india(lon: float, lat: float) -> bool:
    """Rough bounding box for India (the model is only meant for Indian farmland)."""
    return 68.0 <= lon <= 97.5 and 6.5 <= lat <= 37.5


def no_crop_result(base: dict, peak: float) -> dict:
    """Nothing green all season (roof, road, water, bare ground): the classifier would still pick a crop,
    so say plainly that nothing is growing here (deep QA P28)."""
    keep = {
        k: v
        for k, v in base.items()
        if k not in {"prediction", "prediction_label", "confidence", "probabilities"}
    }
    return {
        **keep,
        "status": "not_vegetated",
        "peak_ndvi": peak,
        # Round the peak down so it never reads as equal to the limit (bug: "0.25; at least 0.25").
        "message": f"This spot never turned green this season (highest greenness {math.floor(peak * 100) / 100:.2f}, "
        f"below the {NO_CROP_PEAK_NDVI:.2f} a growing crop reaches), so no crop is growing: it is fallow or bare ground, or a "
        "building, road or water. To check a crop, click inside a green field.",
    }


def classify_point(client, lon: float, lat: float, season_year: int) -> dict:
    """Full pipeline: cache -> Earth Search -> features -> model. Raises ValueError for bad input."""
    if not (math.isfinite(lon) and math.isfinite(lat)) or not in_india(lon, lat):
        raise ValueError("Pick a point inside India.")
    if season_year < 2019 or season_year > latest_complete_season():
        raise ValueError(f"Season year must be between 2019 and {latest_complete_season()}.")
    key = _cache_key(lon, lat, season_year)
    booster, card = load_model()
    hit = cached(key)
    if hit is not None:
        peak = (hit.get("phenology") or {}).get("peak_ndvi")
        if peak is None:
            peak = hit.get("peak_ndvi")
        if peak is not None and peak < NO_CROP_PEAK_NDVI and hit.get("status") in ("ok", "not_vegetated"):
            # Answers cached before the no-crop rule, and older no-crop wording, get today's message.
            hit = no_crop_result(hit, hit.get("peak_ndvi", peak))
        # A crop label from an older model is predicted again; "no crop" / "no data" do not depend on the model.
        if hit.get("status") != "ok" or hit.get("model_version") == card.get("version"):
            return _with_area({**hit, "cached": True}, lon, lat)
    days, obs, used = fetch_series(client, lon, lat, season_year)
    start, end = season_window(season_year)
    base = {
        "lon": key[0],
        "lat": key[1],
        "season_year": season_year,
        "season": f"Rabi {season_year - 1}-{str(season_year)[2:]} ({start.isoformat()} to {end.isoformat()})",
        "imagery_source": "Sentinel-2 L2A COGs, AWS Open Data via Element84 Earth Search STAC",
        "scenes": used,
        "caveats": CAVEATS,
        "model_version": card.get("version"),
    }
    built = build_features(days, obs) if len(days) else None
    if built is None:
        clear = int(np.isfinite(obs).all(axis=1).sum()) if len(days) else 0
        result = {
            **base,
            "status": "insufficient_data",
            "message": f"Only {clear} clear Sentinel-2 dates at this spot this season "
            f"(need {MIN_CLEAR_OBS}). No prediction made.",
        }
    elif built[1]["phenology"]["peak_ndvi"] < NO_CROP_PEAK_NDVI:
        result = no_crop_result(base, built[1]["phenology"]["peak_ndvi"])
    else:
        vector, info = built
        ranked = predict_vector(vector, lon, lat)
        top, confidence = ranked[0]
        tested = tested_classes(card)
        result = {
            **base,
            "status": "ok",
            "prediction": top,
            "prediction_label": CLASS_LABELS[top],
            "confidence": round(confidence, 4),
            "low_confidence": confidence < 0.5,
            "prediction_tested": top in tested,
            "probabilities": [
                {"class": c, "label": CLASS_LABELS[c], "probability": round(p, 4), "tested": c in tested}
                for c, p in ranked
            ],
            "curve_days": [int(d) for d in GRID],
            **info,
        }
    store(key, result)
    return _with_area({**result, "cached": False}, lon, lat)
