"""Worldwide flood-risk inputs for any box on land (about 1 km cells).

The same function builds the inputs for training (backend/ml/flood_global) and for the app, so
the model never sees inputs made a different way. Every source is free, global and needs no account:

* Copernicus DEM 90 m (public S3 COGs): slope and how low a cell sits compared with the land around it.
* ASF Global HAND 30 m (height above the nearest drainage channel; read from its built-in overview).
* ESA WorldCover 2021 (cropland, built-up, tree and wetland shares; read from its overview).
* WorldClim 2.1 monthly rain 1970-2000 (stored in the repo, 6 MB): rain in the wettest three months
  and in the whole year. The "Rainy season" tab uses the same file to find each place's wet season.

Absolute height above sea level is deliberately NOT an input: a 60 m floodplain in Bihar and a 60 m
plateau elsewhere have nothing in common, so it does not carry from one country to another.
"""

from __future__ import annotations

import math
import warnings
from functools import lru_cache
from pathlib import Path

import numpy as np

from . import heavy_work

CELL_DEG = 0.01
MARGIN_CELLS = 15  # broad relief looks ~15 km around each cell
HAND_LOW_M = 5.0
DRAIN_HAND_M = 0.2
MAX_DRAIN_KM = 30.0
SOURCES = {
    "dem": "https://copernicus-dem-90m.s3.amazonaws.com/",
    "hand": "https://glo-30-hand.s3.amazonaws.com/v1/2021/",
    "worldcover": "https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/map/",
}
CLIMATE = Path(__file__).resolve().parents[1] / "models" / "climate" / "rain_monthly_10m.npz"
WORLDCOVER = {"tree_share": [10], "cropland_share": [40], "built_share": [50], "wetland_share": [90, 95]}
FEATURES = [
    "slope_deg",
    "relief_5km_m",
    "relief_15km_m",
    "below_mean_15km_m",
    "hand_mean_m",
    "hand_low_share",
    "drainage_distance_km",
    "wet_season_rain_mm",
    "annual_rain_mm",
    "cropland_share",
    "built_share",
    "tree_share",
    "wetland_share",
]
GDAL = dict(
    GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR",
    GDAL_HTTP_MAX_RETRY="3",
    GDAL_HTTP_RETRY_DELAY="2",
    GDAL_HTTP_TIMEOUT="60",
    CPL_VSIL_CURL_ALLOWED_EXTENSIONS=".tif",
)


def snap(bbox) -> tuple:
    """Snap a box outwards to the 0.01-degree cell grid, so every cell is whole."""
    c = CELL_DEG
    w, s, e, n = bbox
    return (
        round(math.floor(w / c + 1e-6) * c, 2),
        round(math.floor(s / c + 1e-6) * c, 2),
        round(math.ceil(e / c - 1e-6) * c, 2),
        round(math.ceil(n / c - 1e-6) * c, 2),
    )


def grid(bbox, cell=CELL_DEG):
    from rasterio.transform import from_origin

    w, s, e, n = bbox
    return from_origin(w, n, cell, cell), (max(1, round((n - s) / cell)), max(1, round((e - w) / cell)))


def tile_name(lat: int, lon: int, res: str) -> str:
    ns = f"N{lat:02d}" if lat >= 0 else f"S{-lat:02d}"
    ew = f"E{lon:03d}" if lon >= 0 else f"W{-lon:03d}"
    return f"Copernicus_DSM_COG_{res}_{ns}_00_{ew}_00"


def tiles(bbox):
    w, s, e, n = bbox
    for lat in range(math.floor(s), math.ceil(n)):
        for lon in range(math.floor(w), math.ceil(e)):
            yield lat, lon


def warp_into(dst, transform, src, src_transform, src_crs, resampling, src_nodata=None):
    from rasterio.warp import reproject

    tmp = np.full(dst.shape, np.nan, "float32")
    reproject(
        src,
        tmp,
        src_transform=src_transform,
        src_crs=src_crs,
        src_nodata=src_nodata,
        dst_transform=transform,
        dst_crs="EPSG:4326",
        dst_nodata=np.nan,
        resampling=resampling,
    )
    ok = ~np.isnan(tmp)
    dst[ok] = tmp[ok]


def _read_window(url, bbox, overview_level=None):
    """Read the part of one COG inside bbox (None when the tile does not exist, e.g. over sea)."""
    import rasterio
    from rasterio.windows import Window, from_bounds

    heavy_work.check_time()
    try:
        with rasterio.Env(**GDAL), rasterio.open(url, overview_level=overview_level) as d:
            win = from_bounds(*bbox, d.transform).intersection(Window(0, 0, d.width, d.height))
            win = win.round_offsets().round_lengths()
            if win.width < 1 or win.height < 1:
                return None
            return d.read(1, window=win).astype("float32"), d.window_transform(win), d.crs, d.nodata
    except (rasterio.errors.RasterioIOError, rasterio.errors.WindowError):
        return None


def _parallel(jobs):
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(8) as pool:
        return list(pool.map(heavy_work.carry(lambda j: j[0](*j[1:])), jobs))


def terrain(bbox, transform, shape):
    from rasterio.enums import Resampling

    elev = np.full(shape, np.nan, "float32")
    slope = np.full(shape, np.nan, "float32")
    jobs = []
    for lat, lon in tiles(bbox):
        name = tile_name(lat, lon, "30")
        jobs.append((_read_window, f"/vsicurl/{SOURCES['dem']}{name}_DEM/{name}_DEM.tif", bbox))
    for got in _parallel(jobs):
        if got is None:
            continue
        z, t, crs, _ = got
        if min(z.shape) < 2:
            continue
        lat = t.f + z.shape[0] * t.e / 2
        dy = abs(t.e) * 111_320.0
        dx = t.a * 111_320.0 * math.cos(math.radians(lat))
        gy, gx = np.gradient(z, dy, dx)
        s = np.degrees(np.arctan(np.hypot(gx, gy))).astype("float32")
        warp_into(elev, transform, z, t, crs, Resampling.average)
        warp_into(slope, transform, s, t, crs, Resampling.average)
    return elev, slope


def hand(bbox, shape):
    """HAND mean, share of ground under 5 m, and distance to drainage (HAND under 0.2 m) per cell."""
    from rasterio.enums import Resampling
    from rasterio.transform import from_origin
    from scipy import ndimage

    h, w = shape
    fine_t = from_origin(bbox[0], bbox[3], CELL_DEG / 4, CELL_DEG / 4)
    fine = np.full((h * 4, w * 4), np.nan, "float32")
    jobs = [
        (_read_window, f"/vsicurl/{SOURCES['hand']}{tile_name(lat, lon, '10')}_HAND.tif", bbox, 2)
        for lat, lon in tiles(bbox)
    ]
    for got in _parallel(jobs):
        if got is not None:
            a, t, crs, _ = got
            warp_into(fine, fine_t, a, t, crs, Resampling.average)
    blocks = fine.reshape(h, 4, w, 4)
    with np.errstate(invalid="ignore"), warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        mean = np.nanmean(blocks, axis=(1, 3))
        low = np.nanmean(
            (blocks < HAND_LOW_M).astype("float32") + np.where(np.isnan(blocks), np.nan, 0), axis=(1, 3)
        )
    drain = np.nan_to_num(fine, nan=99.0) < DRAIN_HAND_M
    if drain.any():
        lat = math.radians((bbox[1] + bbox[3]) / 2)
        step = CELL_DEG / 4 * 111.32
        d = ndimage.distance_transform_edt(~drain, sampling=(step, step * math.cos(lat)))
        d = d.reshape(h, 4, w, 4).min(axis=(1, 3))
    else:
        d = np.full(shape, MAX_DRAIN_KM)
    return mean.astype("float32"), low.astype("float32"), np.minimum(d, MAX_DRAIN_KM).astype("float32")


def worldcover(bbox, transform, shape):
    from rasterio.enums import Resampling

    out = {k: np.full(shape, np.nan, "float32") for k in WORLDCOVER}
    w, s, e, n = bbox
    jobs = []
    for lat in range(math.floor(s / 3) * 3, math.ceil(n / 3) * 3, 3):
        for lon in range(math.floor(w / 3) * 3, math.ceil(e / 3) * 3, 3):
            ns = f"N{lat:02d}" if lat >= 0 else f"S{-lat:02d}"
            ew = f"E{lon:03d}" if lon >= 0 else f"W{-lon:03d}"
            url = f"/vsicurl/{SOURCES['worldcover']}ESA_WorldCover_10m_2021_v200_{ns}{ew}_Map.tif"
            jobs.append((_read_window, url, (max(w, lon), max(s, lat), min(e, lon + 3), min(n, lat + 3)), 2))
    for got in _parallel(jobs):
        if got is None:
            continue
        a, t, crs, _ = got
        for key, classes in WORLDCOVER.items():
            share = np.isin(a, classes).astype("float32")
            share[a == 0] = np.nan
            warp_into(out[key], transform, share, t, crs, Resampling.average)
    return out


NO_RAIN_RECORD = 65535


@lru_cache(maxsize=1)
def climate() -> tuple[np.ndarray, tuple]:
    """Monthly rain in whole mm as stored (16-bit, NO_RAIN_RECORD over the sea): kept in memory all day,
    so it is not widened to decimals until a small part of it is used."""
    with np.load(CLIMATE) as z:
        return z["rain_mm"], tuple(float(v) for v in z["transform"])


def _millimetres(cells: np.ndarray) -> np.ndarray:
    out = cells.astype("float32")
    out[cells == NO_RAIN_RECORD] = np.nan
    return out


def monthly_rain(lon: float, lat: float) -> list[float] | None:
    """Usual rain (mm) for each month at one place (nearest land cell within ~50 km)."""
    rain, t = climate()
    col = int((lon - t[2]) / t[0])
    row = int((lat - t[5]) / t[4])
    best = None
    for r in range(max(row - 3, 0), min(row + 4, rain.shape[1])):
        for c in range(max(col - 3, 0), min(col + 4, rain.shape[2])):
            if rain[0, r, c] != NO_RAIN_RECORD:
                d = (r - row) ** 2 + (c - col) ** 2
                if best is None or d < best[0]:
                    best = (d, r, c)
    if best is None:
        return None
    return [float(v) for v in _millimetres(rain[:, best[1], best[2]])]


def wettest_months(rain: list[float], count: int = 3) -> list[int]:
    """1-based months of the wettest `count` consecutive months (wrapping over New Year)."""
    sums = [sum(rain[(i + k) % 12] for k in range(count)) for i in range(12)]
    start = int(np.argmax(sums))
    return [(start + k) % 12 + 1 for k in range(count)]


def driest_months(rain: list[float], count: int = 3, lead: int = 2) -> list[int]:
    """1-based months of the driest `count` consecutive months, counting the `lead` months before them too.

    Rivers and fields stay wet for weeks after the rains stop, so the reference for "dry land" should
    come at the end of a long dry spell, not straight after the rainy season (e.g. Bihar: Jan-Mar,
    not Nov-Jan)."""
    sums = [sum(rain[(i - lead + k) % 12] for k in range(count + lead)) for i in range(12)]
    start = int(np.argmin(sums))
    return [(start + k) % 12 + 1 for k in range(count)]


def rain_grid(transform, shape):
    """Wettest-three-month and annual rain on the cell grid (nearest climate cell)."""
    rain, t = climate()
    h, w = shape
    lon = transform.c + (np.arange(w) + 0.5) * transform.a
    lat = transform.f + (np.arange(h) + 0.5) * transform.e
    cols = np.clip(((lon - t[2]) / t[0]).astype(int), 0, rain.shape[2] - 1)
    rows = np.clip(((lat - t[5]) / t[4]).astype(int), 0, rain.shape[1] - 1)
    block = _millimetres(rain[:, rows][:, :, cols])  # 12, h, w
    wrapped = np.concatenate([block, block[:2]])
    three = wrapped[:-2] + wrapped[1:-1] + wrapped[2:]
    with np.errstate(invalid="ignore"), warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        wet = np.nanmax(three, axis=0)
    return wet.astype("float32"), block.sum(axis=0).astype("float32")


def build(bbox) -> dict:
    """All inputs for the cells of bbox. Returns X (features, rows, cols), land mask and grid transform."""
    from scipy import ndimage

    bbox = snap(bbox)
    w, s, e, n = bbox
    m = MARGIN_CELLS * CELL_DEG
    big = (w - m, s - m, e + m, n + m)
    big_t, big_shape = grid(big)
    transform, shape = grid(bbox)
    (elev, slope), (hand_mean, hand_low, drain), lc = _parallel(
        [(terrain, big, big_t, big_shape), (hand, bbox, shape), (worldcover, bbox, transform, shape)]
    )
    filled = np.where(np.isnan(elev), np.nanmax(elev) if np.isfinite(elev).any() else 0, elev)
    relief5 = elev - ndimage.minimum_filter(filled, size=5)
    relief15 = elev - ndimage.minimum_filter(filled, size=2 * MARGIN_CELLS + 1)
    below15 = elev - ndimage.uniform_filter(filled, size=2 * MARGIN_CELLS + 1)
    crop = (slice(MARGIN_CELLS, MARGIN_CELLS + shape[0]), slice(MARGIN_CELLS, MARGIN_CELLS + shape[1]))

    def fit(a):
        a = a[crop]
        out = np.full(shape, np.nan, "float32")
        out[: a.shape[0], : a.shape[1]] = a[: shape[0], : shape[1]]
        return out

    wet, annual = rain_grid(transform, shape)
    cols = {
        "slope_deg": fit(slope),
        "relief_5km_m": fit(relief5),
        "relief_15km_m": fit(relief15),
        "below_mean_15km_m": fit(below15),
        "hand_mean_m": hand_mean,
        "hand_low_share": hand_low,
        "drainage_distance_km": drain,
        "wet_season_rain_mm": wet,
        "annual_rain_mm": annual,
        **lc,
    }
    X = np.stack([cols[k] for k in FEATURES]).astype("float32")
    land = ~np.isnan(cols["slope_deg"]) & ~np.isnan(hand_mean) & ~np.isnan(lc["tree_share"])
    return {"X": X, "land": land, "transform": np.array(transform[:6]), "features": FEATURES, "bbox": bbox}
