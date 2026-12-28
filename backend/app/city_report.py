"""City report card: built-up land, trees, water, farmland, green plants, summer heat, night lights and flood risk.

Everything is free and works for any city on Earth (none of it uses the Copernicus quota):
  * Land types per year (built-up, trees, water, farmland ...): the Esri / Impact Observatory 10 m yearly
    land-cover map (Sentinel-2, 2017-2023, CC BY 4.0) read from Microsoft Planetary Computer. One map per
    year from the same model, so changes between years are far steadier than any one-picture guess.
  * Pictures, green plants and summer ground heat for ANY year since 1985: Landsat Collection 2 Level-2
    (USGS, public domain), also from Planetary Computer. Up to 4 (sometimes 8) summer pictures per year are
    merged pixel by pixel (the middle value of the cloud-free ones), so one cloudy day no longer spoils a year.
  * Night lights: the Night lights page's own NASA Black Marble measurement (nightlights.change_between).
  * Flood risk: the Floods page's worldwide flood-risk model (flood_risk.analyze_area), same numbers.

The parts run at the same time; each year's merged picture and each land map is cached on disk.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import logging
import math
import threading
import time
import uuid
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from datetime import date, datetime
from pathlib import Path
from typing import Callable, ClassVar, Optional

import httpx
import numpy as np
from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from PIL import Image
from pydantic import Field, field_validator

from .box_limits import too_big
from . import heavy_work, light_server, nightlights
from .country_check import CountryChecked

log = logging.getLogger(__name__)

PC = "https://planetarycomputer.microsoft.com/api"
STAC = f"{PC}/stac/v1/search"
SAS = f"{PC}/sas/v1/token/landsat-c2-l2"
LANDMAP_COLLECTION = "io-lulc-annual-v02"
LANDMAP_SAS = f"{PC}/sas/v1/token/{LANDMAP_COLLECTION}"
LANDMAP_FIRST, LANDMAP_LAST = 2017, 2023
CACHE = Path(__file__).resolve().parents[1] / "data" / "cache" / "city_report"
CACHE_VERSION = "v8"  # v6: stricter cloud filter for the picture; merged pictures around the same month every year (v1 cached single scenes)
# Longest side of the analysed grid: 30 m pixels up to about 20 km, coarser for bigger boxes. Reading
# Landsat's own half-size copy (overview) for big cities cut the bytes four times (Lagos: 320 s -> see
# docs/MODEL_ACCURACY.md); the shares barely move because they are averages over thousands of pixels.
MAX_PIXELS = 560
MAX_SPAN_DEGREES = 0.6  # a city, not a region (about 65 km)
FIRST_YEAR = 1985
PART_WAIT = 60  # seconds the night lights and flood risk may take in all (they run alongside)
SCORE_WAIT = 150  # the land map and green plants make up the score, so a first run waits longer for them
MAX_SCENES = 3  # summer pictures merged per year (6 when the summer is very cloudy)
# Read at the same time: parts of the report, pictures of one year, bands of one picture, sharp pictures.
PARTS_AT_ONCE, SCENES_AT_ONCE, BANDS_AT_ONCE, SHARP_AT_ONCE = 8, 4, 7, 4
GREEN_NDVI = 0.4  # a pixel with clearly green plants (dry scrub is often 0.3)
FULL_HD = 1920

# Esri / Impact Observatory class codes.
LAND_CLASSES = {
    1: "water",
    2: "trees",
    4: "flooded_plants",
    5: "farmland",
    7: "built",
    8: "bare",
    9: "snow",
    11: "grass_scrub",
}
CLASS_WORDS = {
    "water": "water",
    "trees": "trees",
    "flooded_plants": "wetland plants",
    "farmland": "farmland",
    "built": "built-up land",
    "bare": "bare ground",
    "snow": "snow and ice",
    "grass_scrub": "grass and scrub",
}
NO_DATA_CODES = (0, 10)  # no data, clouds

SCORE_FORMULA = (
    "score = 50 + 1.5 x (tree cover change, % points) + 0.3 x (green plants change, % points) "
    "+ 1 x (water change, % points, limited to ±5) - 0.5 x (built-up change, % points) "
    "- 0.5 x (summer ground heat change, °C, limited to ±5) + 0.05 x (night-light change, %, limited to ±100), "
    "then kept between 0 and 100. 50 means 'about the same'. No score is given without the land map; any other "
    "missing measurement, or one from different seasons, is left out."
)
SCORE_EXPLAINED = (
    "How the score works: 50 means the city stayed about the same. More trees or water push the score up; "
    "losing trees or water, or a lot of new building, push it down. Green plants, summer heat and night lights "
    "count only a little, because the weather of one summer moves them. The score always stays between 0 and 100. It is a quick summary, not a "
    "ranking of how good a city is to live in."
)


class CityReportError(RuntimeError):
    def __init__(self, message: str, status: int = 502):
        super().__init__(message)
        self.status = status


# ---------------------------------------------------------------- grids and seasons


def grid_shape(bbox, longest: int = MAX_PIXELS) -> tuple[int, int]:
    """(rows, cols) of about 30 m pixels for the box, at most `longest` on the long side, true proportions."""
    west, south, east, north = bbox
    width_m = (east - west) * 111_320 * math.cos(math.radians((south + north) / 2))
    height_m = (north - south) * 110_570
    side = max(width_m, height_m)
    long_px = int(min(longest, max(64, round(side / 30))))
    scale = long_px / side
    return max(8, round(height_m * scale)), max(8, round(width_m * scale))


def box_area_km2(bbox) -> float:
    return nightlights.box_area_km2(bbox)


def summer_window(lat: float, year: int) -> tuple[str, str, str]:
    """Hottest, mostly dry months for land-surface heat, by hemisphere and latitude."""
    if 0 <= lat < 23.5:
        return f"{year}-03-01", f"{year}-05-31", "March-May (pre-monsoon heat)"
    if lat >= 23.5:
        return f"{year}-05-01", f"{year}-08-31", "May-August"
    if lat > -23.5:
        return f"{year}-09-01", f"{year}-11-30", "September-November"
    return f"{year - 1}-12-01", f"{year}-02-28", "December-February"


WINDOW_MONTHS = {
    "March-May (pre-monsoon heat)": (3, 4, 5),
    "May-August": (5, 6, 7, 8),
    "September-November": (9, 10, 11),
    "December-February": (12, 1, 2),
}
MONTH_NAMES = (
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)


def target_month(bbox) -> int:
    """The driest month of the hot season at this place (WorldClim usual rain), so every year is compared
    around the same, clearest weeks. Delhi: May (before the monsoon greens everything); Tokyo: May; Lagos: March."""
    lat, lon = (bbox[1] + bbox[3]) / 2, (bbox[0] + bbox[2]) / 2
    months = WINDOW_MONTHS[summer_window(lat, 2000)[2]]
    try:
        from .flood_features import monthly_rain

        rain = monthly_rain(lon, lat)
    except Exception:  # noqa: BLE001 - no rain record: the middle of the season
        rain = None
    if not rain:
        return months[len(months) // 2]
    return min(months, key=lambda m: rain[m - 1])


def green_month(bbox) -> int:
    """The month plants are usually greenest here: after the rains, with enough sun (WorldClim usual rain).

    Delhi: September; Athens: April; Berlin: July; Cape Town: September. Green plants used to be counted in
    the driest hot month, when fields and grass are brown and only the weather decides the number."""
    lat, lon = (bbox[1] + bbox[3]) / 2, (bbox[0] + bbox[2]) / 2
    try:
        from .flood_features import monthly_rain

        rain = monthly_rain(lon, lat)
    except Exception:  # noqa: BLE001 - no rain record
        rain = None
    if not rain:
        return target_month(bbox)

    def greenness(month: int) -> float:
        soil = rain[month - 2] + rain[month - 3]  # rain of the two months before
        clouds = 1.5 * max(0.0, rain[month - 1] - 100)  # a very wet month hides the ground
        sun = -23.44 * math.cos(math.radians(360 / 365 * (30.4 * (month - 1) + 25)))
        return max(1.0, soil - clouds) * max(0.05, math.cos(math.radians(lat - sun)))

    return max(range(1, 13), key=greenness)


def month_window(year: int, month: int, days: int = 40) -> tuple[str, str]:
    from datetime import timedelta

    # December belongs to the southern summer that ends in `year` (Dec 2022 - Feb 2023 is "2023").
    mid = date(year - 1 if month == 12 else year, month, 15)
    return (mid - timedelta(days=days)).isoformat(), (mid + timedelta(days=days)).isoformat()


def satellite_label(platform: str) -> str:
    """'landsat-8' -> 'satellite picture (Landsat 8)'; plain words for the page and the PDF."""
    name = (platform or "").replace("-", " ").replace("_", " ").strip()
    return f"satellite picture ({name.title()})" if name else "satellite picture"


def platforms(year: int) -> list[str]:
    if year >= 2013:
        return ["landsat-8", "landsat-9"]
    if year >= 2003:
        return ["landsat-5", "landsat-7"]  # Landsat 7 has striping gaps after 2003; merging fills them
    return ["landsat-5"]


def _polygon(bbox) -> dict:
    w, s, e, n = bbox
    return {"type": "Polygon", "coordinates": [[[w, s], [e, s], [e, n], [w, n], [w, s]]]}


# ---------------------------------------------------------------- Landsat access


class LandsatSource:
    """Reads Landsat Collection 2 Level-2 windows from Microsoft Planetary Computer."""

    kind = "landsat"
    BANDS = {
        "red": "red",
        "green": "green",
        "blue": "blue",
        "nir": "nir08",
        "swir": "swir16",
        "qa": "qa_pixel",
    }

    def __init__(self, client: httpx.Client | None = None):
        self.client = client or httpx.Client(timeout=60, follow_redirects=True)
        self._token: tuple[str, float] | None = None
        self._lock = threading.Lock()

    def _sas(self) -> str:
        with self._lock:
            if self._token and self._token[1] > time.time() + 300:
                return self._token[0]
            response = self.client.get(SAS)
            response.raise_for_status()
            token = response.json()["token"]
            self._token = (token, time.time() + 45 * 60)
            return token

    def search(self, bbox, year: int, whole_year: bool = False, month: int | None = None) -> list[dict]:
        """Least-cloudy scenes around `month`, else of that year's summer (or of the whole year)."""
        start, end, _ = summer_window((bbox[1] + bbox[3]) / 2, year)
        if month:
            start, end = month_window(year, month)
        if whole_year:
            start, end = f"{year}-01-01", f"{year}-12-31"
        body = {
            "collections": ["landsat-c2-l2"],
            "intersects": _polygon(bbox),
            "datetime": f"{start}T00:00:00Z/{end}T23:59:59Z",
            "query": {"eo:cloud_cover": {"lt": 60}, "platform": {"in": platforms(year)}},
            "sortby": [{"field": "eo:cloud_cover", "direction": "asc"}],
            "limit": 20,
        }
        response = self.client.post(STAC, json=body)
        response.raise_for_status()
        return response.json().get("features", [])

    def read(self, item: dict, bbox, shape: tuple[int, int]) -> dict[str, np.ndarray]:
        """All bands on the box's own grid (every scene lands on the same pixels, so they can be merged)."""
        import rasterio
        from rasterio.enums import Resampling
        from rasterio.warp import transform_bounds
        from rasterio.windows import from_bounds

        token = self._sas()
        assets = item["assets"]
        bands = dict(self.BANDS)
        thermal = "lwir11" if "lwir11" in assets else "lwir"
        if thermal in assets:
            bands["thermal"] = thermal
        env = {
            "GDAL_DISABLE_READDIR_ON_OPEN": "EMPTY_DIR",
            "GDAL_HTTP_MAX_RETRY": "3",
            "GDAL_HTTP_RETRY_DELAY": "2",
            "GDAL_HTTP_TIMEOUT": "60",
        }

        def one(key: str):
            href = assets[bands[key]]["href"]
            href = f"{href}{'&' if '?' in href else '?'}{token}"
            heavy_work.check_time()
            with _BAND_READS, rasterio.Env(**env), rasterio.open(href) as src:
                bounds = transform_bounds("EPSG:4326", src.crs, *bbox, densify_pts=21)
                window = from_bounds(*bounds, transform=src.transform)
                resampling = Resampling.nearest if key == "qa" else Resampling.average
                return src.read(
                    1, window=window, out_shape=shape, boundless=True, fill_value=0, resampling=resampling
                )

        with ThreadPoolExecutor(max_workers=min(len(bands), BANDS_AT_ONCE)) as pool:
            futures = {key: pool.submit(heavy_work.carry(one), key) for key in bands}
            return {key: future.result() for key, future in futures.items()}


# A read past a picture's edge goes through GDAL's shared pool of 100 open files. Four merged pictures of four
# scenes with seven bands ask for 112 at once, and GDAL then waits for itself for ever (seen 26 Dec 2026).
_BAND_READS = threading.BoundedSemaphore(28)


class LandMapSource:
    """Esri / Impact Observatory 10 m yearly land-cover map (2017-2023) from Planetary Computer."""

    kind = "esri-io-annual"

    def read(self, bbox, year: int, shape: tuple[int, int]) -> np.ndarray | None:
        from . import providers

        items = providers._stac_search(
            providers.PC_STAC,
            {
                "collections": [LANDMAP_COLLECTION],
                "bbox": list(bbox),
                "datetime": f"{year}-01-01T00:00:00Z/{year}-12-31T23:59:59Z",
                "limit": 20,
            },
        )
        rows, cols = shape
        out = np.full(shape, np.nan, dtype="float32")
        for item in items:
            asset = item.get("assets", {}).get("data")
            if not asset:
                continue
            values = providers.read_window(
                f"{asset['href']}?{providers.SAS.get(LANDMAP_COLLECTION)}", tuple(bbox), cols, rows, "nearest"
            )
            if values is not None:
                out = np.where(np.isnan(out), values, out)
        if not np.isfinite(out).any():
            return None
        return np.nan_to_num(out, nan=0).astype("uint8")


# ---------------------------------------------------------------- built-up check against ESA WorldCover
# The Esri map paints whole neighbourhoods (gardens, lawns, tree-lined streets) as built-up: Houston 94%,
# Phoenix suburbs 97%. ESA WorldCover 2021 (10 m, ESA-validated) maps roofs and paving much more tightly
# (Houston 48%, Phoenix suburbs 69%). A pixel built-up in BOTH compared years is kept as built-up only when
# WorldCover agrees; otherwise it takes WorldCover's own class (trees, grass, farmland ...). Pixels whose
# built-up label CHANGED between the two years are left exactly as Esri has them, so the change in built-up
# land (and the score) is the same as before - only the too-high level is corrected.
REFERENCE_COLLECTION = "esa-worldcover"
REFERENCE_VERSION = "2.0.0"
WORLDCOVER_BUILT = 50
# ESA WorldCover class -> Esri class code used by this report.
WORLDCOVER_TO_ESRI = {10: 2, 20: 11, 30: 11, 40: 5, 50: 7, 60: 8, 70: 9, 80: 1, 90: 4, 95: 2, 100: 11}


class BuiltReferenceSource:
    """ESA WorldCover 2021 class codes on the report grid, from Planetary Computer (0 = no data)."""

    kind = "esa-worldcover-2021"

    def read(self, bbox, shape: tuple[int, int]) -> np.ndarray | None:
        from . import providers

        items = providers._stac_search(
            providers.PC_STAC,
            {
                "collections": [REFERENCE_COLLECTION],
                "bbox": list(bbox),
                "limit": 20,
                "query": {"esa_worldcover:product_version": {"eq": REFERENCE_VERSION}},
            },
        )
        rows, cols = shape
        out = np.full(shape, np.nan, dtype="float32")
        for item in items:
            asset = item.get("assets", {}).get("map")
            if not asset:
                continue
            values = providers.read_window(
                f"{asset['href']}?{providers.SAS.get(REFERENCE_COLLECTION)}",
                tuple(bbox),
                cols,
                rows,
                "nearest",
            )
            if values is not None:
                out = np.where(np.isnan(out), values, out)
        if not np.isfinite(out).any():
            return None
        return np.nan_to_num(out, nan=0).astype("uint8")


def fetch_reference(bbox, shape, source=None) -> np.ndarray | None:
    key = hashlib.sha256(
        json.dumps(["worldcover2021", [round(v, 4) for v in bbox], list(shape)]).encode()
    ).hexdigest()[:24]
    path = CACHE / f"{key}.npy"
    if path.exists():
        try:
            return np.load(path)
        except (OSError, ValueError):
            pass
    codes = (source or BuiltReferenceSource()).read(bbox, shape)
    if codes is not None:
        CACHE.mkdir(parents=True, exist_ok=True)
        heavy_work.save_whole(path, lambda file: np.save(file, codes))
    return codes


def check_built(
    ca: np.ndarray, cb: np.ndarray, reference: np.ndarray | None
) -> tuple[np.ndarray, np.ndarray, int]:
    """Esri codes for both years with 'built-up in both years but not built-up in WorldCover' pixels given
    WorldCover's class. Returns the two corrected maps and how many pixels moved."""
    if reference is None or reference.shape != ca.shape:
        return ca, cb, 0
    lut = np.zeros(256, dtype="uint8")
    for wc, esri in WORLDCOVER_TO_ESRI.items():
        lut[wc] = esri
    move = (ca == 7) & (cb == 7) & (reference > 0) & (reference != WORLDCOVER_BUILT)
    if not move.any():
        return ca, cb, 0
    to = lut[reference]
    ca, cb = ca.copy(), cb.copy()
    ca[move] = to[move]
    cb[move] = to[move]
    return ca, cb, int(move.sum())


# ---------------------------------------------------------------- heavy-rain (street) flooding
# The Floods page model is about RIVER floods. Cities like Houston flood mostly from very heavy rain on flat,
# paved ground (Harvey 2017, Allison 2001, Tax Day 2016), which a river model rates low. This adds a second,
# simple and open measure: the usual wettest day of the year (median of the yearly 1-day maximum rain,
# 1995-2024, ERA5 reanalysis via the free Open-Meteo archive). The city's level is the higher of the two.
RAIN_ARCHIVE = "https://archive-api.open-meteo.com/v1/archive"
RAIN_YEARS = (1995, 2024)
# (lowest usual wettest day in mm, level id). For reference: Cairo 4 mm, London 26, Phoenix 29, Madrid 30,
# Jakarta 50, Houston 75-76, Dhaka 80, New Orleans 81, Mumbai 107, Ahmedabad 116. ERA5 smooths rain over
# ~25 km cells, so the 'high' line sits a little below Houston's value rather than exactly on it.
RAIN_LEVELS = [(70.0, "high"), (45.0, "medium"), (30.0, "low"), (0.0, "very_low")]
LEVEL_ORDER = ["very_low", "low", "medium", "high", "very_high"]
LEVEL_LABELS = {
    "very_low": "Very low",
    "low": "Low",
    "medium": "Medium",
    "high": "High",
    "very_high": "Very high",
}


def rain_level(wettest_day_mm: float) -> str:
    return next(level for floor, level in RAIN_LEVELS if wettest_day_mm >= floor)


def wettest_days(daily: dict) -> dict:
    """Median and highest yearly 1-day maximum rain (mm) from Open-Meteo's daily answer."""
    per_year: dict[str, float] = {}
    for day, mm in zip(daily.get("time") or [], daily.get("precipitation_sum") or []):
        if mm is None:
            continue
        per_year[day[:4]] = max(per_year.get(day[:4], 0.0), float(mm))
    if len(per_year) < 10:
        raise ValueError("too few years of rain")
    values = sorted(per_year.values())
    return {
        "usual_wettest_day_mm": round(float(np.median(values)), 1),
        "record_day_mm": round(values[-1], 1),
        "record_year": int(max(per_year, key=per_year.get)),
        "years": len(values),
    }


def _default_rain(bbox) -> dict:
    lon, lat = (bbox[0] + bbox[2]) / 2, (bbox[1] + bbox[3]) / 2
    key = hashlib.sha256(json.dumps(["rain", round(lon, 1), round(lat, 1), RAIN_YEARS]).encode()).hexdigest()[
        :24
    ]
    path = CACHE / f"{key}.json"
    if path.exists():
        try:
            return json.loads(path.read_text())
        except (OSError, ValueError):
            pass
    params = {
        "latitude": round(lat, 3),
        "longitude": round(lon, 3),
        "start_date": f"{RAIN_YEARS[0]}-01-01",
        "end_date": f"{RAIN_YEARS[1]}-12-31",
        "daily": "precipitation_sum",
        "timezone": "UTC",
    }
    out = None
    for attempt in range(3):
        resp = httpx.get(RAIN_ARCHIVE, params=params, timeout=40)
        if resp.status_code == 429 and attempt < 2:
            time.sleep(3 * (attempt + 1))
            continue
        resp.raise_for_status()
        out = wettest_days(resp.json().get("daily") or {})
        break
    CACHE.mkdir(parents=True, exist_ok=True)
    heavy_work.save_whole(path, lambda file: file.write(json.dumps(out).encode()))
    return out


def rain_flood(rain: dict) -> dict:
    mm = rain["usual_wettest_day_mm"]
    level = rain_level(mm)
    return {
        **rain,
        "level": level,
        "level_label": LEVEL_LABELS[level],
        "headline": (
            f"In a usual year the wettest day brings about {mm:.0f} mm of rain "
            f"(record {rain['record_day_mm']:.0f} mm in {rain['record_year']})."
        ),
    }


def combine_flood(river: dict, rain: dict | None) -> dict:
    """One flood answer for the city: the higher of the river-flood and heavy-rain levels, both kept."""
    if not rain:
        return {**river, "river": dict(river)} if river.get("level") else river
    if not river.get("level"):
        out = {k: v for k, v in rain.items() if k in ("level", "level_label")}
        out.update(
            {
                "headline": f"Heavy-rain flooding: {rain['level_label'].lower()}. {rain['headline']}",
                "meaning": river.get("note") or "",
                "rain": rain,
                "note": river.get("note"),
            }
        )
        return out
    level = max(river["level"], rain["level"], key=LEVEL_ORDER.index)
    rain_words = f"heavy-rain flooding {rain['level_label'].lower()}"
    river_words = f"river flooding {river['level_label'].lower()}"
    out = {
        **river,
        "level": level,
        "level_label": LEVEL_LABELS[level],
        "headline": f"{river_words.capitalize()} ({river.get('headline') or ''}); {rain_words}. {rain['headline']}",
        "river": dict(river),
        "rain": rain,
    }
    if LEVEL_ORDER.index(rain["level"]) > LEVEL_ORDER.index(river["level"]):
        out["meaning"] = (
            "Heavy rain is the bigger danger here: on flat, paved ground streets, underpasses and low homes can "
            "flood even far from a river."
        )
    return out


# ---------------------------------------------------------------- clear pixels and merging


def reflectance(dn: np.ndarray) -> np.ndarray:
    return dn.astype("float64") * 2.75e-05 - 0.2


def clear_mask(qa: np.ndarray, blue: np.ndarray | None = None, red: np.ndarray | None = None) -> np.ndarray:
    """Cloud-free ground from Landsat QA_PIXEL, stricter than USGS's own 'clear' bit.

    Drops fill (bit 0), dilated cloud (1), cirrus (2), cloud (3), cloud shadow (4) and snow (5), plus high
    cloud or cirrus confidence. Thick monsoon cloud was sometimes flagged only as 'snow' (Dhaka, July 2025:
    the whole city read as 100 % water at -123 °C). Bright, white light (blue reflectance over 0.2 and not
    redder than blue) is cloud or haze, so it is dropped too. Desert sand is as bright but clearly redder
    (Cairo, Dubai), so it stays.
    """
    qa = qa.astype("uint16")
    bad = (qa & 0b111111) != 0
    bad |= ((qa >> 8) & 3) == 3
    bad |= ((qa >> 14) & 3) == 3
    bad |= qa == 0
    if blue is not None:
        b = reflectance(blue)
        white = b > 0.2
        if red is not None:
            white &= reflectance(red) < 1.15 * b
        bad |= (blue == 0) | white
    return ~bad


def _merge(scenes: list[dict], shape) -> dict:
    """Pixel-by-pixel middle value of the clear parts of several scenes."""
    keys = ("red", "green", "blue", "nir", "swir")
    good = np.stack([clear_mask(s["qa"], s["blue"], s["red"]) for s in scenes])
    out: dict[str, np.ndarray] = {}
    with np.errstate(all="ignore"):
        import warnings

        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)  # all-NaN pixels (never clear) stay NaN
            for key in keys:
                stack = np.stack([reflectance(s[key]).astype("float32") for s in scenes])
                stack[~good] = np.nan
                out[key] = np.nanmedian(stack, 0)
            temps = []
            for s, g in zip(scenes, good):
                t = s.get("thermal")
                if t is None:
                    temps.append(np.full(shape, np.nan, "float32"))
                    continue
                c = t.astype("float32") * 0.00341802 + 149.0 - 273.15
                temps.append(np.where(g & (t > 0) & (c > -40) & (c < 75), c, np.nan))
            out["heat"] = np.nanmedian(np.stack(temps), 0)
    out["clear"] = good.any(0)
    # Picture: a stricter merge so haze, cloud edges and cloud shadows do not show as white or black blobs
    # (Houston, Sept 2018). Per pixel, the reference is its least bright day that Landsat does not flag as
    # cloud or shadow; only clear days within 0.03 of that blue are merged. Where no day passes, the least
    # bright day that is not cloud is used (a dark shadow reads better than a white cloud), else any day.
    # The numbers above keep the plain merge.
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        qa = np.stack([s["qa"].astype("uint16") for s in scenes])
        raw_blue = np.stack([reflectance(s["blue"]).astype("float32") for s in scenes])
        filled = np.stack([s["blue"] > 0 for s in scenes]) & ((qa & 1) == 0)
        not_cloud = filled & ((qa & 0b01110) == 0)  # no dilated cloud, cirrus or cloud
        plain = not_cloud & ((qa & 0b10000) == 0)  # and no cloud shadow
        reference = np.nanmin(np.where(plain, raw_blue, np.nan), 0)
        strict = good & plain & ~(raw_blue > reference + 0.03)

        def least_bright(mask):
            return np.argmin(np.where(mask, raw_blue, np.inf), 0)

        pick = np.where(
            plain.any(0),
            least_bright(plain),
            np.where(not_cloud.any(0), least_bright(not_cloud), least_bright(filled)),
        )
        for key in ("red", "green", "blue"):
            raw = np.stack([reflectance(s[key]).astype("float32") for s in scenes])
            stack = raw.copy()
            stack[~strict] = np.nan
            nice = np.nanmedian(stack, 0)
            out[f"show_{key}"] = np.where(
                np.isfinite(nice), nice, np.take_along_axis(raw, pick[None], 0)[0]
            ).astype("float32")
    return out


def spread_over_tracks(items: list[dict], limit: int) -> list[dict]:
    """Least-cloudy pictures, taking turns between the satellite's tracks (path/row).

    A city on the edge of one track (Cairo: 30-44 % of every picture of path 177 is outside the scene)
    is only fully covered when the next track's pictures are merged in too.
    """
    groups: dict[tuple, list[dict]] = {}
    for item in items:  # already least-cloudy first
        props = item.get("properties", {})
        groups.setdefault((props.get("landsat:wrs_path"), props.get("landsat:wrs_row")), []).append(item)
    out: list[dict] = []
    queues = list(groups.values())
    while len(out) < limit and any(queues):
        for queue in queues:
            if queue and len(out) < limit:
                out.append(queue.pop(0))
    return out


def _cache_key(bbox, year: int, only_month: int | None = None) -> str:
    raw = json.dumps(
        [CACHE_VERSION, [round(v, 4) for v in bbox], year, list(grid_shape(bbox))]
        + ([only_month] if only_month else [])
    )
    return hashlib.sha256(raw.encode()).hexdigest()[:24]


def _scene_meta(item: dict) -> dict:
    props = item.get("properties", {})
    return {
        "scene": item.get("id", ""),
        "date": str(props.get("datetime", ""))[:10],
        "platform": props.get("platform", ""),
    }


MIN_USABLE_SHARE = 0.5  # at least half of the city box must be seen clear on at least one day


def fetch_year(bbox, year: int, source=None, only_month: int | None = None) -> dict:
    """One merged, cloud-free summer picture of the box for `year` (from cache when possible).

    only_month: pictures around that month and no other (used for green plants, which must be compared
    in the same weeks of both years or not at all)."""
    from .providers import AbortedRead

    key = _cache_key(bbox, year, only_month)
    npz, meta_path = CACHE / f"{key}.npz", CACHE / f"{key}.json"
    if npz.exists() and meta_path.exists():
        try:
            with np.load(npz) as data:
                return {"meta": json.loads(meta_path.read_text()), **{k: data[k] for k in data.files}}
        except (OSError, ValueError):
            log.warning("Broken city report cache %s; reading again", key)
    source = source or LandsatSource()
    shape = grid_shape(bbox)
    lat = (bbox[1] + bbox[3]) / 2
    season = summer_window(lat, year)[2]
    month = only_month or target_month(bbox)
    scenes, used, last_error, seen = [], [], None, set()

    def read_all(batch):
        nonlocal last_error
        with ThreadPoolExecutor(max_workers=SCENES_AT_ONCE) as pool:
            futures = [
                (item, pool.submit(heavy_work.carry(source.read), item, bbox, shape)) for item in batch
            ]
            for item, future in futures:
                try:
                    layers = future.result()
                except (HTTPException, AbortedRead):  # the run was stopped: this picture is not unreadable
                    raise
                except Exception as exc:  # noqa: BLE001 - skip this picture, report plainly if all fail
                    last_error = exc
                    log.warning("Landsat read failed for %s: %s", item.get("id"), type(exc).__name__)
                    continue
                if layers["qa"].shape != shape:
                    continue
                scenes.append(layers)
                used.append(item)

    def covered() -> float:
        return (
            float(np.stack([clear_mask(s["qa"], s["blue"], s["red"]) for s in scenes]).any(0).mean())
            if scenes
            else 0.0
        )

    # Around the same (driest) month every year first; the whole season, then the whole year, only when
    # that is too cloudy. At most MAX_SCENES new pictures per step.
    tiers = (("month", {"month": month}), ("season", {}), ("year", {"whole_year": True}))
    if only_month:
        tiers = tiers[:1]
    reached = "month"
    for tier, (name, kwargs) in enumerate(tiers):
        if tier and (covered() >= (0.8 if tier == 1 else 0.6) or len(scenes) >= 2 * MAX_SCENES):
            break
        try:
            fresh = [i for i in source.search(bbox, year, **kwargs) if i.get("id") not in seen]
            tracks = {
                (
                    i.get("properties", {}).get("landsat:wrs_path"),
                    i.get("properties", {}).get("landsat:wrs_row"),
                )
                for i in fresh
            }
            found = spread_over_tracks(fresh, MAX_SCENES + (1 if len(tracks) > 1 else 0))
        except httpx.HTTPError as exc:
            if tier == 0:
                raise CityReportError(
                    "The free Landsat archive (Microsoft Planetary Computer) could not be reached. Retry later."
                ) from exc
            break
        seen.update(i.get("id") for i in found)
        if found:
            reached = name
            read_all(found)
    whole_year = reached == "year"
    if not scenes:
        if last_error is not None:
            raise CityReportError(
                "The Landsat images could not be read just now. Retry in a few minutes."
            ) from last_error
        raise CityReportError(
            f"No Landsat picture of this area was found for {year}. Try a year or two earlier or later.",
            status=404,
        )
    # Least-cloudy scene first (it fills the picture where nothing was ever clear).
    order = sorted(
        range(len(scenes)),
        key=lambda i: -clear_mask(scenes[i]["qa"], scenes[i]["blue"], scenes[i]["red"]).mean(),
    )
    scenes, used = [scenes[i] for i in order], [used[i] for i in order]
    merged = _merge(scenes, shape)
    share = float(merged["clear"].mean())
    if share < MIN_USABLE_SHARE:
        raise CityReportError(
            f"Every Landsat picture of {year} over this city is too cloudy, black or missing data "
            f"(together they show real ground on only {round(share * 100)}% of the area), so it was not scored. "
            "Try a year or two earlier or later.",
            404,
        )
    dates = sorted(_scene_meta(i)["date"] for i in used)
    meta = {
        **_scene_meta(used[0]),
        "dates": dates,
        "pictures": len(used),
        "clear_share": round(share, 3),
        "season": (
            "the whole year (the summer was too cloudy)"
            if whole_year
            else f"around {MONTH_NAMES[month - 1]}"
            if reached == "month"
            else season
        ),
        "whole_year": whole_year,
    }
    CACHE.mkdir(parents=True, exist_ok=True)
    heavy_work.save_whole(npz, lambda file: np.savez_compressed(file, **merged))
    heavy_work.save_whole(meta_path, lambda file: file.write(json.dumps(meta).encode()))
    return {"meta": meta, **merged}


def fetch_landmap(bbox, year: int, shape, source=None) -> np.ndarray | None:
    key = hashlib.sha256(
        json.dumps(["landmap", [round(v, 4) for v in bbox], year, list(shape)]).encode()
    ).hexdigest()[:24]
    path = CACHE / f"{key}.npy"
    if path.exists():
        try:
            return np.load(path)
        except (OSError, ValueError):
            pass
    codes = (source or LandMapSource()).read(bbox, year, shape)
    if codes is not None:
        CACHE.mkdir(parents=True, exist_ok=True)
        heavy_work.save_whole(path, lambda file: np.save(file, codes))
    return codes


def landmap_years(year_a: int, year_b: int) -> tuple[int, int] | None:
    """The yearly land map's years closest to the asked ones (None when both fall on the same map year)."""
    a = min(max(year_a, LANDMAP_FIRST), LANDMAP_LAST)
    b = min(max(year_b, LANDMAP_FIRST), LANDMAP_LAST)
    return (a, b) if a != b else None


# ---------------------------------------------------------------- measurements


def _ratio(a, b):
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where((a + b) != 0, (a - b) / (a + b), 0.0)


def green_mask(merged: dict) -> np.ndarray:
    return _ratio(np.nan_to_num(merged["nir"]), np.nan_to_num(merged["red"])) > GREEN_NDVI


def land_shares(codes: np.ndarray, valid: np.ndarray, area_km2: float) -> dict:
    """Share (%) and area (km²) of each land type on the valid pixels."""
    n = max(int(valid.sum()), 1)
    out = {}
    for code, name in LAND_CLASSES.items():
        share = float(((codes == code) & valid).sum()) / n
        out[f"{name}_pct"] = round(share * 100, 1)
        out[f"{name}_km2"] = round(share * area_km2, 1)
    return out


def resize(arr: np.ndarray, shape: tuple[int, int]) -> np.ndarray:
    if arr.shape == shape:
        return arr
    rows = (np.arange(shape[0]) * arr.shape[0] / shape[0]).astype(int)
    cols = (np.arange(shape[1]) * arr.shape[1] / shape[1]).astype(int)
    return arr[rows][:, cols]


SHARP_FIRST_YEAR = 2017  # Sentinel-2 surface pictures cover the whole world from 2017
SHARP_METRES = 10  # Sentinel-2 red, green and blue are 10 m
SHARP_SCENES = 4
SHARP_MIN_CLEAR = 0.85  # below this the 10 m picture is too patchy; the 30 m Landsat picture is shown instead
SHARP_CLEAR_SCL = (
    4,
    5,
    6,
    7,
)  # plants, bare ground, water, unclassified (not cloud, cloud shadow, snow, dark)
SHARP_NOT_CLOUD_SCL = (2, 4, 5, 6, 7, 11)  # also dark areas and snow, but never cloud (8-10) or shadow (3)


def sharp_shape(bbox) -> tuple[int, int]:
    """Grid at Sentinel-2's own 10 m, longest side at most Full HD (a 10 km box: 1000 px, 30 km: 1920 px)."""
    return grid_shape_at(bbox, SHARP_METRES, FULL_HD)


def grid_shape_at(bbox, metres: float, longest: int) -> tuple[int, int]:
    west, south, east, north = bbox
    width_m = (east - west) * 111_320 * math.cos(math.radians((south + north) / 2))
    height_m = (north - south) * 110_570
    scale = min(longest / max(width_m / metres, height_m / metres), 1.0)
    return max(1, round(height_m / metres * scale)), max(1, round(width_m / metres * scale))


def compose_in_strips(scenes: list[dict], rows: int = 128) -> tuple[dict, float]:
    """compose_sharp a strip of rows at a time: every pixel is worked out by itself, so the answer is the same."""
    height = scenes[0]["SCL"].shape[0]
    parts, clear = [], 0.0
    for top in range(0, height, rows):
        part, share = compose_sharp([{k: v[top : top + rows] for k, v in s.items()} for s in scenes])
        parts.append(part)
        clear += share * min(rows, height - top)
    return {k: np.concatenate([part[k] for part in parts]) for k in parts[0]}, clear / height


def compose_sharp(scenes: list[dict]) -> tuple[dict, float]:
    """Middle colour of each pixel's clear days (SCL: no cloud, cloud shadow or snow). Where no day is clear,
    the least bright day that is neither cloud nor shadow, else the least bright day. Returns (picture, clear share)."""
    import warnings

    scl = np.stack([np.nan_to_num(s["SCL"], nan=0).astype("uint8") for s in scenes])
    blue = np.stack([s["B02"] for s in scenes])
    finite = np.isfinite(blue) & np.stack([np.isfinite(s["B04"]) & np.isfinite(s["B03"]) for s in scenes])
    clear = np.isin(scl, SHARP_CLEAR_SCL) & finite
    calm = np.isin(scl, SHARP_NOT_CLOUD_SCL) & finite

    def least_bright(mask):
        return np.argmin(np.where(mask, blue, np.inf), 0)

    pick = np.where(calm.any(0), least_bright(calm), least_bright(finite))
    out = {}
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        for key, band in (("red", "B04"), ("green", "B03"), ("blue", "B02")):
            raw = np.stack([s[band] for s in scenes]).astype("float32")
            stack = np.where(clear, raw, np.nan)
            nice = np.nanmedian(stack, 0)
            fallback = np.take_along_axis(np.nan_to_num(raw), pick[None], 0)[0]
            out[f"show_{key}"] = np.where(np.isfinite(nice), nice, fallback).astype("float32")
    return out, float(clear.any(0).mean())


def fetch_sharp_picture(bbox, year: int, month: int) -> dict | None:
    """A 10 m Sentinel-2 natural-colour picture around the same month as the Landsat numbers (cached).

    Only the picture: green plants and heat stay on Landsat so every year back to 1985 is measured the same
    way. None when there is no Sentinel-2 year, too little clear ground or the archives fail (the Landsat
    picture is then shown)."""
    if year < SHARP_FIRST_YEAR:
        return None
    from . import providers

    shape = sharp_shape(bbox)
    key = hashlib.sha256(
        json.dumps(["sharp-v2", [round(v, 4) for v in bbox], year, month, list(shape)]).encode()
    ).hexdigest()[:24]
    path = CACHE / f"{key}-sharp.npz"
    if path.exists():
        try:
            with np.load(path) as data:
                return {k: data[k] for k in data.files}
        except (OSError, ValueError):
            pass
    start, end = month_window(year, month)
    h, w = shape
    for provider in (providers.PLANETARY, providers.EARTH_SEARCH):
        try:
            items = providers.optical_items(
                provider,
                bbox,
                datetime.fromisoformat(start + "T00:00:00+00:00"),
                datetime.fromisoformat(end + "T23:59:59+00:00"),
                40,
                30,
            )
            middle = date.fromisoformat(start) + (date.fromisoformat(end) - date.fromisoformat(start)) / 2

            def rank(i):
                cloud = float(i["properties"].get("eo:cloud_cover", 100))
                day = date.fromisoformat(str(i["properties"].get("datetime", start))[:10])
                # Whole box and fairly clear first, then the days nearest the target month (same season both years).
                return (not providers.covers_box(i, bbox), cloud > 20, abs((day - middle).days), cloud)

            items = sorted(items, key=rank)
            items = items[:SHARP_SCENES]
            if not items:
                continue

            def read(item):
                bands = {}
                for band in ("SCL", "B04", "B03", "B02"):
                    asset = item["assets"].get(providers.S2_ASSETS[provider][band])
                    if not asset:
                        return None
                    href = providers._sign(asset["href"], provider, "sentinel-2-l2a")
                    if band == "SCL":
                        bands[band] = providers.read_window(href, bbox, w, h, "nearest")
                    else:
                        bands[band] = providers.read_window(
                            href, bbox, w, h, "bilinear", *providers._band_scaling(asset, item["properties"])
                        )
                    if bands[band] is None:
                        return None
                return bands

            with ThreadPoolExecutor(max_workers=SHARP_AT_ONCE) as pool:
                scenes = [s for s in pool.map(heavy_work.carry(read), items) if s is not None]
            if not scenes:
                continue
            picture, share = (compose_in_strips if providers.LEAN else compose_sharp)(scenes)
            if share < SHARP_MIN_CLEAR:
                log.info(
                    "10 m picture of %s only %.0f%% clear; keeping the Landsat picture", year, share * 100
                )
                return None
            picture["dates"] = np.array(sorted(str(i["properties"].get("datetime", ""))[:10] for i in items))
            CACHE.mkdir(parents=True, exist_ok=True)
            heavy_work.save_whole(path, lambda file: np.savez_compressed(file, **picture))
            return picture
        except (HTTPException, providers.AbortedRead):
            raise
        except Exception as exc:  # noqa: BLE001 - the 30 m Landsat picture is a fine fallback
            log.warning("10 m picture for %s on %s failed: %s", year, provider, type(exc).__name__)
    return None


def picture_png(merged: dict, size: int = FULL_HD) -> str:
    """Natural-colour picture, longest side Full HD (1920 px), true proportions."""
    rgb = np.dstack([np.nan_to_num(merged[f"show_{k}"]) for k in ("red", "green", "blue")])
    rgb = np.clip(rgb / 0.3, 0, 1) ** (1 / 1.4)  # fixed stretch so both years look comparable
    img = Image.fromarray((rgb * 255).astype("uint8"))
    h, w = rgb.shape[:2]
    scale = size / max(h, w)
    img = img.resize((max(1, round(w * scale)), max(1, round(h * scale))), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return base64.b64encode(buf.getvalue()).decode()


def label_regions(mask: np.ndarray) -> tuple[np.ndarray, int]:
    """4-connected regions of a boolean grid."""
    try:
        from scipy.ndimage import label

        labels, count = label(mask)
        return labels.astype(np.int32), int(count)
    except ImportError:  # pragma: no cover - SciPy is a backend dependency
        pass
    labels = np.zeros(mask.shape, dtype=np.int32)
    count = 0
    h, w = mask.shape
    for r0, c0 in zip(*np.nonzero(mask)):
        if labels[r0, c0]:
            continue
        count += 1
        labels[r0, c0] = count
        queue = deque([(r0, c0)])
        while queue:
            r, c = queue.popleft()
            for rr, cc in ((r + 1, c), (r - 1, c), (r, c + 1), (r, c - 1)):
                if 0 <= rr < h and 0 <= cc < w and mask[rr, cc] and not labels[rr, cc]:
                    labels[rr, cc] = count
                    queue.append((rr, cc))
    return labels, count


def direction_of(mask: np.ndarray) -> str | None:
    """Compass direction of a mask's centre of mass from the middle of the grid."""
    rows, cols = np.nonzero(mask)
    if rows.size == 0:
        return None
    h, w = mask.shape
    dy = (h / 2 - rows.mean()) / h  # north positive
    dx = (cols.mean() - w / 2) / w
    if math.hypot(dx, dy) < 0.06:
        return "all around"
    angle = (math.degrees(math.atan2(dx, dy)) + 360) % 360
    names = ["north", "north-east", "east", "south-east", "south", "south-west", "west", "north-west"]
    return names[int((angle + 22.5) // 45) % 8]


def water_bodies(water_a, water_b, valid, min_pixels: int = 12) -> dict:
    """Count lakes/ponds (at least min_pixels) from year A that shrank by over half, and new ones in year B."""
    labels_a, count_a = label_regions(water_a & valid)
    shrank = vanished = 0
    for i in range(1, count_a + 1):
        region = labels_a == i
        size = int(region.sum())
        if size < min_pixels:
            continue
        kept = float((water_b & region).sum()) / size
        if kept < 0.2:
            vanished += 1
        elif kept < 0.5:
            shrank += 1
    labels_b, count_b = label_regions(water_b & ~water_a & valid)
    sizes = np.bincount(labels_b.ravel())[1:] if count_b else np.array([])
    new = int((sizes >= min_pixels).sum())
    return {"shrank": shrank, "dried_up": vanished, "new": new}


def score(diff: dict) -> int:
    """Overall score out of 100 (formula in SCORE_FORMULA)."""
    lights = diff.get("night_lights_pct")
    value = (
        50
        + 1.5 * (diff.get("trees_pp") or 0)
        + 0.3 * (diff.get("greenery_pp") or 0)  # weather moves green plants and heat a lot: small weights
        + 1.0 * max(-5.0, min(5.0, diff.get("water_pp") or 0))
        - 0.5 * (diff.get("built_pp") or 0)
        - 0.5 * max(-5.0, min(5.0, diff.get("heat_c") or 0))
        + 0.05 * max(-100.0, min(100.0, lights or 0))
    )
    return int(round(max(0.0, min(100.0, value))))


def grade(points: int) -> str:
    return (
        "A"
        if points >= 70
        else "B"
        if points >= 55
        else "C"
        if points >= 45
        else "D"
        if points >= 30
        else "E"
    )


def _plural(n: int, word: str, many: str | None = None) -> str:
    return f"{n} {word if n == 1 else many or word + 's'}"


def _km2(value: float) -> str:
    return f"{value:,.0f} km²" if value >= 10 else f"{value:.1f} km²"


def growth_notes(city: str, land: dict, codes_a, codes_b, valid, area_km2: float) -> list[str]:
    """Where the city grew and what the new built-up land used to be (from the yearly land map)."""
    notes = []
    ya, yb = land["year_a"], land["year_b"]
    a, b = land["a"], land["b"]
    d_built = b["built_pct"] - a["built_pct"]
    gain = (codes_b == 7) & (codes_a != 7) & valid
    if d_built >= 0.5 and gain.sum() > 20:
        where = direction_of(gain)
        before = {
            name: int(((codes_a == code) & gain).sum()) for code, name in LAND_CLASSES.items() if code != 7
        }
        top = sorted(before.items(), key=lambda kv: -kv[1])[:2]
        total = max(int(gain.sum()), 1)
        was = " and ".join(
            f"{CLASS_WORDS[name]} ({round(n / total * 100)}%)" for name, n in top if n / total >= 0.1
        )
        notes.append(
            f"The area grew {'all around' if where == 'all around' else 'mostly towards the ' + where}: built-up land went "
            f"from {_km2(a['built_km2'])} to {_km2(b['built_km2'])} ({d_built:+.1f} points) between {ya} and {yb}"
            + (f". The new building went up mostly on former {was}." if was else ".")
        )
    elif d_built <= -0.5:
        notes.append(
            f"Built-up land fell {abs(d_built):.1f} points between {ya} and {yb}; this is usually the map relabelling "
            "parks or building sites, not real demolition."
        )
    else:
        notes.append(
            f"Built-up land hardly changed between {ya} and {yb} ({a['built_pct']}% → {b['built_pct']}%)."
        )
    d_trees = b["trees_pct"] - a["trees_pct"]
    if abs(d_trees) >= 0.5:
        loss = (codes_a == 2) & (codes_b != 2) & valid
        where = direction_of(loss) if d_trees < 0 else None
        spot = (
            ""
            if not where
            else (", spread all around" if where == "all around" else f", mostly in the {where}")
        )
        notes.append(f"Tree cover {'fell' if d_trees < 0 else 'rose'} {abs(d_trees):.1f} points{spot}.")
    # Only lakes of at least 0.2 km² count: the map's edges flicker by a pixel or two from year to year.
    lakes = water_bodies(codes_a == 1, codes_b == 1, valid, max(12, round(0.2 / (area_km2 / codes_a.size))))
    if lakes["shrank"] or lakes["dried_up"]:
        bits = []
        if lakes["shrank"]:
            bits.append(f"{_plural(lakes['shrank'], 'lake or pond', 'lakes or ponds')} shrank")
        if lakes["dried_up"]:
            bits.append(f"{_plural(lakes['dried_up'], 'lake or pond', 'lakes or ponds')} almost disappeared")
        notes.append(" and ".join(bits) + f" between {ya} and {yb}.")
    if lakes["new"]:
        notes.append(
            f"{_plural(lakes['new'], 'new water body', 'new water bodies')} appeared (new lakes, reservoirs or reclaimed land works)."
        )
    return notes


WEATHER_GREEN_PP = 10.0  # green plants moving this many points between two summers is mostly weather
WEATHER_HEAT_C = (
    4.0  # and so is summer ground heat moving this many °C (Houston 2018 → 2023 drought: -24 points, +6 °C)
)


def weather_swing(change: dict) -> bool:
    """True when green plants or summer ground heat moved so much that one summer's weather is the likely cause."""
    green, heat = change.get("greenery_pp"), change.get("heat_c")
    return (green is not None and abs(green) >= WEATHER_GREEN_PP) or (
        heat is not None and abs(heat) >= WEATHER_HEAT_C
    )


def season_gap_days(dates_a: list[str], dates_b: list[str]) -> int | None:
    """Days between the middle picture dates of two years, ignoring the year (May 9 vs Apr 21 -> 18)."""

    def middle(dates):
        days = sorted(date.fromisoformat(d).timetuple().tm_yday for d in dates if d)
        return days[len(days) // 2] if days else None

    a, b = middle(dates_a or []), middle(dates_b or [])
    if a is None or b is None:
        return None
    gap = abs(a - b)
    return min(gap, 365 - gap)


SEASON_GAP_DAYS = (
    14  # pictures this far apart in the season are not like-for-like (Hamburg: May 2018 vs April 2023)
)


def compare_greenery(green_a: dict | None, green_b: dict | None) -> dict | None:
    """Share of green plants in both years, only when both pictures are from the same weeks of the year
    and show enough of the same ground."""
    if not green_a or not green_b:
        return None
    dates_a, dates_b = green_a["meta"].get("dates", []), green_b["meta"].get("dates", [])
    gap = season_gap_days(dates_a, dates_b)
    common = green_a["clear"] & green_b["clear"]
    if gap is None or gap >= SEASON_GAP_DAYS or common.mean() < 0.3:
        return None
    return {
        "a": round(float(green_mask(green_a)[common].mean() * 100), 1),
        "b": round(float(green_mask(green_b)[common].mean() * 100), 1),
        "dates_a": dates_a,
        "dates_b": dates_b,
    }


def meaning(report: dict) -> str:
    """'What this means' in two or three plain sentences."""
    land, change = report["land"], report["metrics"]["change"]
    parts = []
    built = change.get("built_pp")
    if land and built is not None:
        per_year = built / max(1, land["year_b"] - land["year_a"])
        if built >= 3 or per_year >= 0.8:
            parts.append(
                f"This area is growing fast: about {per_year:.1f} points of it turned into buildings and roads each year."
            )
        elif built >= 0.5:
            parts.append(f"This area is growing slowly ({built:+.1f} points of built-up land).")
        else:
            built_now = (report["metrics"].get("b") or {}).get("built_pct")
            if built_now is not None and built_now < 5:
                parts.append(
                    f"This area has almost no buildings or roads ({built_now:.0f}% built-up), and that did not change."
                )
            else:
                parts.append("This area is already built up, and its built-up land barely changed.")
    trees, heat = change.get("trees_pp"), change.get("heat_c")
    if trees is not None and trees <= -1:
        parts.append(
            "It lost tree cover, which usually means hotter streets and more runoff after heavy rain."
        )
    elif trees is not None and trees >= 1:
        parts.append("Tree cover went up, which helps keep streets cooler.")
    if weather_swing(change):
        parts.append(
            "Green plants and summer ground heat changed a lot, which is mostly the weather of those two summers "
            "(a drought, a heat wave or a very wet summer), not a lasting change in the city; they count only a little in the score."
        )
    elif heat is not None and abs(heat) >= 2:
        parts.append(
            f"Summer ground heat was {abs(heat):.1f} °C {'higher' if heat > 0 else 'lower'}; part of this can be the weather in those summers."
        )
    flood = report.get("flood") or {}
    if flood.get("high_share") is not None and flood["high_share"] >= 0.2:
        parts.append(
            f"About {round(flood['high_share'] * 100)}% of the land is at high or very high river-flood risk."
        )
    rain = flood.get("rain") or {}
    if rain.get("level") in ("high", "very_high"):
        parts.append(
            f"Heavy rain is a real flood danger: the wettest day of a usual year brings about {rain['usual_wettest_day_mm']:.0f} mm."
        )
    return " ".join(parts) or "Little changed between the two years."


def build_notes(city, year_a, year_b, land, codes, merged_a, merged_b, greenery, lights, heat) -> list[str]:
    notes = []
    if land:
        notes += growth_notes(city, land, codes[0], codes[1], codes[2], codes[3])
    d_green = None
    if greenery["like_for_like"]:
        ga, gb = greenery["a"], greenery["b"]
        d_green = gb - ga
        if abs(d_green) >= 2:
            notes.append(
                f"Green plants (trees, gardens, fields and grass) covered {ga:.0f}% of the area in {year_a} and {gb:.0f}% in {year_b}, "
                f"both around {greenery['month']}; "
                "a wet or dry year moves this a lot."
            )
    d_heat = heat[1] - heat[0] if heat[0] is not None and heat[1] is not None else None
    gap = season_gap_days(merged_a["meta"].get("dates", []), merged_b["meta"].get("dates", []))
    if gap is not None and gap >= SEASON_GAP_DAYS:
        month = lambda m: MONTH_NAMES[int(sorted(m["meta"]["dates"])[len(m["meta"]["dates"]) // 2][5:7]) - 1]  # noqa: E731
        notes.append(
            f"Season warning: the clear {year_a} pictures are mostly from {month(merged_a)} and the {year_b} ones from "
            f"{month(merged_b)} (about {gap} days apart in the year), so ground heat is not like-for-like and is left out of the score."
        )
    if not greenery["like_for_like"]:
        notes.append(greenery["note"])
    if weather_swing({"greenery_pp": d_green, "heat_c": d_heat}):
        notes.append(
            f"Weather warning: green plants or ground heat moved a lot between {year_a} and {year_b}. One summer can be much "
            "drier, hotter or wetter than usual, so treat these two numbers with care and try a year either side to check."
        )
    few = [str(y) for y, m in ((year_a, merged_a), (year_b, merged_b)) if m["meta"].get("pictures", 1) < 2]
    if few:
        notes.append(
            f"Only one clear picture was found for {' and '.join(few)}, so green plants and heat for that year rest on a single day."
        )
    if heat[0] is not None and heat[1] is not None:
        notes.append(
            f"Summer ground temperature (the middle value of the clear summer days) went from {heat[0]} °C to {heat[1]} °C "
            f"({heat[1] - heat[0]:+.1f} °C). This is the ground and roofs, not the air, and it depends on the weather in those summers."
        )
    if lights.get("change_pct") is not None:
        sample = " (sample data, not real)" if lights.get("source") == "sample" else ""
        verb = "stayed about the same" if abs(lights["change_pct"]) < 1 else "changed"
        notes.append(
            f"Night lights {verb} ({lights['change_pct']:+.1f}%) between {lights.get('year_a', year_a)} and {lights.get('year_b', year_b)}{sample}."
        )
    elif lights.get("note"):
        notes.append(lights["note"])
    if not notes:
        notes.append("Little changed between the two years at this level of detail.")
    return notes


def _night_lights(bbox, year_a, year_b, lights_source) -> dict:
    """The Night lights page's own measurement; years before 2012 or after the newest NASA year are moved in."""
    first, last = nightlights.FIRST_YEAR, nightlights.latest_year()
    a, b = min(max(year_a, first), last), min(max(year_b, first), last)
    if a == b:
        return {
            "change_pct": None,
            "note": f"Night-light records (NASA VIIRS) cover {first}–{last}, so they cannot compare {year_a} with {year_b}.",
        }
    try:
        out = nightlights.change_between(bbox, a, b, lights_source)
    except nightlights.NightLightsError:
        return {"change_pct": None, "note": "Night lights could not be read for this city right now."}
    except Exception:  # noqa: BLE001 - a missing part must not sink the whole report
        log.exception("night lights failed in the city report")
        return {"change_pct": None, "note": "Night lights could not be read for this city right now."}
    if (a, b) != (year_a, year_b) and out.get("change_pct") is not None:
        out["note"] = f"Night lights compare {a} with {b} (NASA's records cover {first}–{last})."
    return out


def _flood(bbox, flood_fn) -> dict:
    """The Floods page's own worldwide flood-risk numbers for the same box."""
    try:
        result = flood_fn(list(bbox))
    except HTTPException as exc:
        return {"note": f"Flood risk could not be worked out: {exc.detail}"}
    except Exception:  # noqa: BLE001
        log.exception("flood risk failed in the city report")
        return {"note": "Flood risk could not be worked out right now."}
    shares = {lv["id"]: lv["share"] for lv in result.get("levels", [])}
    return {
        "level": result.get("level"),
        "level_label": result.get("level_label"),
        "high_share": round(shares.get("high", 0) + shares.get("very_high", 0), 4),
        "headline": result.get("headline"),
        "meaning": result.get("meaning"),
    }


def _default_flood(bbox):
    from .flood_risk import analyze_area

    return analyze_area(bbox)


Progress = Optional[Callable[[str], None]]


def build_report(
    bbox,
    city: str,
    year_a: int,
    year_b: int,
    source=None,
    lights_source=None,
    landmap_source=None,
    flood_fn=None,
    progress: Progress = None,
    reference_source=None,
    rain_fn=None,
    sharp_fn=None,
    green_source=None,
) -> dict:
    """The whole report. The parts run at the same time; `progress(step)` is called as each one finishes.

    The WorldCover built-up check and the heavy-rain flood measure use the real free sources only when the
    land map / flood risk are the real ones too (tests that inject recorded fakes stay offline)."""
    tick = progress or (lambda step: None)
    city = city or "This city"
    bbox = tuple(bbox)
    shape = grid_shape(bbox)
    area = box_area_km2(bbox)
    map_years = landmap_years(year_a, year_b)
    if reference_source is None and (landmap_source is None or isinstance(landmap_source, LandMapSource)):
        reference_source = BuiltReferenceSource()
    if rain_fn is None and flood_fn is None:
        rain_fn = _default_rain
    flood_fn = flood_fn or _default_flood
    if sharp_fn is None and (source is None or isinstance(source, LandsatSource)):
        sharp_fn = fetch_sharp_picture  # real archives only; tests with recorded Landsat stay offline

    if green_source is None and (source is None or isinstance(source, LandsatSource)):
        green_source = source or LandsatSource()

    def green_year(y):
        try:
            return fetch_year(bbox, y, green_source, only_month=plants_month)
        except CityReportError as exc:  # too cloudy in that month: said plainly in the report
            log.info("no green-month picture of %s: %s", y, exc)
            return None

    def year(y, step):
        out = fetch_year(bbox, y, source)
        tick(step)
        return out

    def landmap():
        if not map_years:
            tick("landmap")
            return None
        maps = [fetch_landmap(bbox, y, shape, landmap_source) for y in map_years]
        reference = None
        if reference_source is not None:
            try:
                reference = fetch_reference(bbox, shape, reference_source)
            except Exception:  # noqa: BLE001 - the check is a bonus; the Esri map alone still works
                log.exception("WorldCover built-up check failed in the city report")
        tick("landmap")
        return maps + [reference]

    def lights():
        out = _night_lights(bbox, year_a, year_b, lights_source)
        tick("lights")
        return out

    def flood():
        rain_future = pool.submit(timed(rain_fn), bbox) if rain_fn else None
        out = _flood(bbox, flood_fn)
        rain = None
        if rain_future is not None:
            try:
                rain = rain_flood(rain_future.result(timeout=PART_WAIT))
            except Exception:  # noqa: BLE001 - river flood risk alone still answers
                log.exception("heavy-rain record failed in the city report")
        out = combine_flood(out, rain)
        tick("flood")
        return out

    started = time.time()
    pool = ThreadPoolExecutor(max_workers=PARTS_AT_ONCE)
    timed = heavy_work.carry
    try:
        fa, fb = pool.submit(timed(year), year_a, "year_a"), pool.submit(timed(year), year_b, "year_b")
        fm, fl, ff = pool.submit(timed(landmap)), pool.submit(timed(lights)), pool.submit(timed(flood))
        month = target_month(bbox)
        plants_month = green_month(bbox) if green_source else month
        plants = [
            pool.submit(timed(green_year), y) if plants_month != month else None for y in (year_a, year_b)
        ]
        sharp = [pool.submit(timed(sharp_fn), bbox, y, month) if sharp_fn else None for y in (year_a, year_b)]
        try:
            data_a, data_b = fa.result(), fb.result()
        except Exception:
            for f in (fm, fl, ff):
                f.cancel()
            raise
        # The extra parts may take at most PART_WAIT seconds beyond the pictures; a slow one is left out with a
        # plain note and finishes in the background (it is cached, so the next run of this city has it).
        deadline = max(time.time(), started + PART_WAIT)

        def part(future, fallback, until=None):
            try:
                return future.result(timeout=max(1.0, (until or deadline) - time.time()))
            except FutureTimeout:
                return fallback
            except Exception:  # noqa: BLE001 - one part must not sink the report
                log.exception("a city report part failed")
                return fallback

        slow = object()
        score_deadline = max(time.time(), started + SCORE_WAIT)
        maps = part(fm, slow, score_deadline)
        sharp_out = [part(f, None) if f else None for f in sharp]
        plants_out = [part(f, slow, score_deadline) if f else None for f in plants]
        plants_slow = any(p is slow for p in plants_out)
        plants_out = [None if p is slow else p for p in plants_out]
        lights_out = part(
            fl,
            {
                "change_pct": None,
                "note": "Night lights took too long this time; run the report again in a minute.",
            },
        )
        flood_out = part(
            ff,
            {
                "note": "Flood risk took too long this time (the free elevation maps were slow); run the report again in a minute or open the Floods page."
            },
        )
        if maps is slow:
            maps = None
            for step in ("landmap",):
                tick(step)
    finally:
        pool.shutdown(wait=False, cancel_futures=True)

    # Both years 10 m Sentinel-2 when both exist, else both 30 m Landsat (a fair side-by-side).
    if all(p is not None for p in sharp_out):
        pictures = sharp_out
        for data, pic in zip((data_a, data_b), sharp_out):
            data["meta"] = {
                **data["meta"],
                "picture": f"Sentinel-2, 10 m ({', '.join(str(d) for d in pic['dates'])})",
            }
    else:
        pictures = [data_a, data_b]
    common = data_a["clear"] & data_b["clear"]
    if common.mean() < 0.3:
        raise CityReportError(
            f"The {year_a} and {year_b} pictures share too little cloud-free ground ({round(common.mean() * 100)}% of the city) "
            "to compare. Try a year or two earlier or later.",
            status=422,
        )

    def median(arr):
        vals = arr[common & np.isfinite(arr)]
        return round(float(np.median(vals)), 1) if vals.size > 50 else None

    heat = (median(data_a["heat"]), median(data_b["heat"]))
    # Green plants: in the green month when both years have it, else in the summer pictures when those are from
    # the same weeks, else not compared at all.
    heat_gap = season_gap_days(data_a["meta"].get("dates", []), data_b["meta"].get("dates", []))
    heat_like_for_like = heat_gap is not None and heat_gap < SEASON_GAP_DAYS
    greenery = {"month": MONTH_NAMES[plants_month - 1], "like_for_like": True, "note": ""}
    if (found := compare_greenery(*plants_out)) is not None:
        greenery.update(found)
    elif (found := compare_greenery(data_a, data_b)) is not None:
        greenery.update(found, month=MONTH_NAMES[month - 1])
        if plants_month != month:
            greenery["note"] = (
                f"Plants here are usually greenest around {MONTH_NAMES[plants_month - 1]}, but clear pictures of those "
                f"weeks {'could not be read in time' if plants_slow else 'were not available for both years'}, so green plants are compared around {MONTH_NAMES[month - 1]}."
            )
    else:
        greenery.update(
            a=None,
            b=None,
            like_for_like=False,
            note=(
                "Green plants are not compared: the pictures could not be read in time. Run the report again in a minute."
                if plants_slow
                else f"Green plants are not compared: no clear pictures from the same weeks of {year_a} and {year_b} were "
                "found, and different seasons would look like a change that never happened."
            ),
        )
    green = (greenery["a"], greenery["b"])
    land = None
    codes = None
    if maps and maps[0] is not None and maps[1] is not None:
        ca, cb, reference = maps
        ca, cb, _moved = check_built(ca, cb, reference)
        valid = ~np.isin(ca, NO_DATA_CODES) & ~np.isin(cb, NO_DATA_CODES)
        if valid.mean() > 0.3:
            land = {
                "year_a": map_years[0],
                "year_b": map_years[1],
                "a": land_shares(ca, valid, area),
                "b": land_shares(cb, valid, area),
                "source": "Esri / Impact Observatory 10 m land map"
                + (", built-up checked against ESA WorldCover 2021" if reference is not None else ""),
                "built_checked": reference is not None,
            }
            codes = (ca, cb, valid, area)
    a = {
        "greenery_pct": green[0],
        "summer_heat_c": heat[0],
        "clear_pct": round(float(data_a["clear"].mean() * 100), 1),
    }
    b = {
        "greenery_pct": green[1],
        "summer_heat_c": heat[1],
        "clear_pct": round(float(data_b["clear"].mean() * 100), 1),
    }
    for side, out in (("a", a), ("b", b)):
        for key in ("built", "trees", "water", "farmland"):
            out[f"{key}_pct"] = land[side][f"{key}_pct"] if land else None
            out[f"{key}_km2"] = land[side][f"{key}_km2"] if land else None

    def delta(key):
        return None if a.get(key) is None or b.get(key) is None else round(b[key] - a[key], 1)

    diff = {
        "built_pp": delta("built_pct"),
        "trees_pp": delta("trees_pct"),
        "water_pp": delta("water_pct"),
        "farmland_pp": delta("farmland_pct"),
        "greenery_pp": delta("greenery_pct"),
        "heat_c": delta("summer_heat_c"),
        "night_lights_pct": lights_out.get("change_pct"),
    }
    # Made-up sample night lights (no NASA token) must never move the score: count them as "no change".
    counted = dict(diff)
    if lights_out.get("source") == "sample":
        counted["night_lights_pct"] = None
    if not heat_like_for_like:
        counted["heat_c"] = None
    # Trees, water and built-up land are most of the score. Without the land map a number would look exact
    # and mean almost nothing, so there is none.
    points = score(counted) if land else None
    map_note = None
    if not map_years:
        map_note = (
            f"The yearly 10 m land map covers {LANDMAP_FIRST}–{LANDMAP_LAST}, so built-up land, trees, water and farmland "
            f"cannot be compared for {year_a} and {year_b}. Pick at least one year from {LANDMAP_FIRST} to {LANDMAP_LAST}."
        )
    elif map_years != (year_a, year_b):
        map_note = (
            f"Built-up land, trees, water and farmland compare {map_years[0]} with {map_years[1]}: the yearly 10 m land map "
            f"covers {LANDMAP_FIRST}–{LANDMAP_LAST}. The pictures, green plants and heat use {year_a} and {year_b}."
        )
    elif maps is None or land is None:
        map_note = "The yearly land map could not be read for this city right now, so built-up land and trees are missing."
    score_note = (
        None
        if land
        else "No overall score: the yearly land map (built-up land, trees and water) is missing for these years, and it "
        "makes up most of the score. The other measurements below are still right."
    )
    report = {
        "city": city,
        "bbox": list(bbox),
        "area_km2": round(area, 1),
        "year_a": year_a,
        "year_b": year_b,
        "metrics": {"a": a, "b": b, "change": diff},
        "land": land,
        "land_note": map_note,
        "night_lights": lights_out,
        "flood": flood_out,
        "score": points,
        "grade": None if points is None else grade(points),
        "score_note": score_note,
        "greenery": greenery,
        "score_formula": SCORE_FORMULA,
        "score_explained": SCORE_EXPLAINED,
        "notes": build_notes(city, year_a, year_b, land, codes, data_a, data_b, greenery, lights_out, heat),
        "scenes": {"a": data_a["meta"], "b": data_b["meta"]},
        "images": {"a": picture_png(pictures[0], FULL_HD), "b": picture_png(pictures[1], FULL_HD)},
        "method": (
            "Built-up land, trees, water and farmland come from a yearly 10 m land map made from Sentinel-2 by Esri and "
            "Impact Observatory (2017–2023). Pictures, green plants and summer ground heat come from Landsat: up to "
            "six clear pictures per year are merged, keeping only cloud-free ground seen in both years. Green plants are "
            "counted in the month plants are usually greenest here, in the same weeks of both years. "
            "Built-up land seen in both years is checked against ESA WorldCover 2021. Night lights and river-flood risk "
            "are the same measurements as the Night lights and Floods pages; heavy-rain flooding uses 30 years of daily rain."
        ),
        "caveats": [
            "The Esri land map counts gardens, lawns and tree-lined streets between houses as built-up, so land it calls "
            "built-up in both years is kept as built-up only where ESA WorldCover 2021 also sees roofs or paving "
            "(otherwise it takes WorldCover's class, e.g. trees or grass). Built-up here means roofs and paved ground, "
            "not just buildings. Changes between years still come from the yearly Esri map.",
            "Green plants and heat change with the weather: a wet or hot summer moves them even if the city did not change.",
            "Ground temperature is how hot the ground and roofs are on clear summer mornings (about 10–11 am), not the air.",
            "Flood risk is the higher of two measures: river flooding (the Floods page model) and heavy-rain street "
            "flooding (how much rain the wettest day of a usual year brings, 1995–2024). Storm surge on the coast is not included.",
            "Night lights are not income (see the Night lights page).",
        ],
        "credits": [
            "Land map: Esri / Impact Observatory 10 m Annual Land Use Land Cover (CC BY 4.0), via Microsoft Planetary Computer.",
            "Landsat Collection 2 Level-2: courtesy of the U.S. Geological Survey (public domain), via Microsoft Planetary Computer.",
            "Night lights: NASA Black Marble (free and open NASA data).",
            "Flood risk: SatQuery's worldwide flood-risk model (Copernicus DEM, ASF HAND, ESA WorldCover, WorldClim).",
            "Built-up check: ESA WorldCover 2021 v200 (© ESA WorldCover project, CC BY 4.0), via Microsoft Planetary Computer.",
            "Heavy rain: ERA5 reanalysis (Copernicus Climate Change Service) via the free Open-Meteo historical weather API (CC BY 4.0).",
        ],
        "generated": date.today().isoformat(),
    }
    report["weather_swing"] = weather_swing(report["metrics"]["change"]) or (
        heat_gap is not None and not heat_like_for_like
    )
    report["meaning"] = meaning(report)
    tick("done")
    return report


# ---------------------------------------------------------------- PDF

METRIC_ROWS = (
    ("Built-up land", "built_pct", "built_pp", "%"),
    ("Trees", "trees_pct", "trees_pp", "%"),
    ("Water", "water_pct", "water_pp", "%"),
    ("Farmland", "farmland_pct", "farmland_pp", "%"),
    ("Green plants", "greenery_pct", "greenery_pp", "%"),
    ("Summer ground heat", "summer_heat_c", "heat_c", " °C"),
)


def render_pdf(report: dict) -> bytes:
    from .report_pdf import BLUE, FONT, INK, MUTED, _heading, _Report, _setup_fonts, _text

    pdf = _Report()
    _setup_fonts(pdf)
    pdf.set_auto_page_break(True, margin=16)
    pdf.add_page()
    pdf.set_font(FONT, "B", 18)
    pdf.set_text_color(*INK)
    pdf.multi_cell(0, 9, _text(f"City report card: {report['city']}"), new_x="LMARGIN", new_y="NEXT")
    pdf.set_font(FONT, size=10)
    pdf.set_text_color(*MUTED)
    pdf.multi_cell(
        0,
        6,
        _text(
            f"{report['year_a']} compared with {report['year_b']} · area {report.get('area_km2', '')} km² · "
            f"generated {report['generated']}"
        ),
        new_x="LMARGIN",
        new_y="NEXT",
    )
    pdf.ln(2)
    pdf.set_font(FONT, "B", 28)
    pdf.set_text_color(*BLUE)
    if report.get("score") is None:
        pdf.cell(0, 14, _text("No overall score"), new_x="LMARGIN", new_y="NEXT")
        pdf.set_text_color(*INK)
        pdf.set_font(FONT, size=10)
        pdf.multi_cell(0, 6, _text(report.get("score_note") or ""), new_x="LMARGIN", new_y="NEXT")
    else:
        pdf.cell(
            0, 14, _text(f"{report['score']}/100  (grade {report['grade']})"), new_x="LMARGIN", new_y="NEXT"
        )
    pdf.set_text_color(*INK)
    if report.get("meaning"):
        _heading(pdf, "What this means")
        pdf.set_font(FONT, size=10)
        pdf.multi_cell(0, 6, _text(report["meaning"]), new_x="LMARGIN", new_y="NEXT")
    _heading(pdf, "Measurements")
    m = report["metrics"]
    land = report.get("land") or {}
    pdf.set_font(FONT, "B", 10)
    widths = (60, 38, 38, 44)
    for text, w in zip(("Measurement", str(report["year_a"]), str(report["year_b"]), "Change"), widths):
        pdf.cell(w, 7, _text(text), border="B")
    pdf.ln()
    pdf.set_font(FONT, size=10)

    def fmt(v, unit):
        return "n/a" if v is None else f"{v}{unit}"

    for label, key, dkey, unit in METRIC_ROWS:
        change = m["change"].get(dkey)
        if key in ("built_pct", "trees_pct", "water_pct", "farmland_pct") and land:
            label = f"{label} ({land['year_a']}→{land['year_b']})"
        cells = (
            label,
            fmt(m["a"].get(key), unit),
            fmt(m["b"].get(key), unit),
            "n/a" if change is None else f"{change:+}{unit.replace('%', ' pts')}",
        )
        for text, w in zip(cells, widths):
            pdf.cell(w, 7, _text(text))
        pdf.ln()
    lights = report["night_lights"]
    lights_text = "n/a" if lights.get("change_pct") is None else f"{lights['change_pct']:+}%"
    if lights.get("source") == "sample":
        lights_text += " (sample data)"
    for text, w in zip(("Night lights", "", "", lights_text), widths):
        pdf.cell(w, 7, _text(text))
    pdf.ln()
    flood = report.get("flood") or {}
    if flood.get("level_label"):
        label = "Flood risk (rivers + heavy rain)" if flood.get("rain") else "River-flood risk"
        for text, w in zip((label, "", "", flood["level_label"]), widths):
            pdf.cell(w, 7, _text(text))
        pdf.ln()
    if report.get("land_note"):
        pdf.set_font(FONT, size=9)
        pdf.set_text_color(*MUTED)
        pdf.multi_cell(0, 5, _text(report["land_note"]), new_x="LMARGIN", new_y="NEXT")
        pdf.set_text_color(*INK)
    _heading(pdf, "What changed")
    pdf.set_font(FONT, size=10)
    for note in report["notes"]:
        pdf.multi_cell(0, 6, _text(f"• {note}"), new_x="LMARGIN", new_y="NEXT")
    if flood.get("headline"):
        pdf.multi_cell(
            0,
            6,
            _text(f"• Flood risk: {flood['headline']} {flood.get('meaning') or ''}"),
            new_x="LMARGIN",
            new_y="NEXT",
        )
    _heading(pdf, "Before and after", keep=100)
    y = pdf.get_y()
    for i, side in enumerate(("a", "b")):
        raw = base64.b64decode(report["images"][side])
        with Image.open(io.BytesIO(raw)) as im:
            ratio = im.height / im.width
        w = 88
        h = min(88 * ratio, 120)
        w = h / ratio
        x = pdf.l_margin + i * 92
        pdf.image(io.BytesIO(raw), x=x, y=y, w=w)
        scene = report["scenes"][side]
        pdf.set_xy(x, y + h + 1)
        pdf.set_font(FONT, size=8)
        pictures = scene.get("pictures", 1)
        pdf.multi_cell(
            88,
            4,
            _text(
                f"{report['year_' + side]}: {satellite_label(scene.get('platform', ''))}, "
                f"{pictures} clear picture{'s' if pictures != 1 else ''} merged ({scene.get('season', '')})"
            ),
        )
    pdf.set_xy(pdf.l_margin, y + min(88 * ratio, 120) + 12)
    _heading(pdf, "How the score works")
    pdf.set_font(FONT, size=9)
    pdf.multi_cell(
        0, 5, _text(report.get("score_explained") or SCORE_EXPLAINED), new_x="LMARGIN", new_y="NEXT"
    )
    _heading(pdf, "How reliable is it?")
    pdf.multi_cell(0, 5, _text(report["method"]), new_x="LMARGIN", new_y="NEXT")
    for caveat in report["caveats"]:
        pdf.multi_cell(0, 5, _text(f"• {caveat}"), new_x="LMARGIN", new_y="NEXT")
    _heading(pdf, "Credits")
    for credit in report["credits"]:
        pdf.multi_cell(0, 5, _text(credit), new_x="LMARGIN", new_y="NEXT")
    return bytes(pdf.output())


# ---------------------------------------------------------------- API


def default_years() -> tuple[int, int]:
    return LANDMAP_LAST - 5, date.today().year - 1


class CityReportRequest(CountryChecked):
    land_only: ClassVar[bool] = True
    bbox: list[float] = Field(min_length=4, max_length=4)
    city: str = Field(default="", max_length=200)
    year_a: int = Field(default_factory=lambda: default_years()[0], ge=FIRST_YEAR)
    year_b: int = Field(default_factory=lambda: default_years()[1], ge=FIRST_YEAR)

    @field_validator("bbox")
    @classmethod
    def valid_box(cls, value: list[float]) -> list[float]:
        west, south, east, north = value
        if not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
            raise ValueError("The area must be west, south, east, north in degrees.")
        if too_big(west, south, east, north, MAX_SPAN_DEGREES):
            raise ValueError(
                f"A city report needs an area under {MAX_SPAN_DEGREES:g}° (about 65 km) on each side. Pick a city."
            )
        return value


router = APIRouter()
_source: Optional[LandsatSource] = None
_landmap: Optional[LandMapSource] = None

# Finished reports, so "Download PDF" right after a report is instant (no second build).
_REPORTS = heavy_work.KeptAnswers(60)


def _checked(request: CityReportRequest) -> tuple[int, int]:
    a, b = sorted((request.year_a, request.year_b))
    if a == b:
        raise HTTPException(422, "Pick two different years.")
    if b > date.today().year:
        raise HTTPException(422, "The later year cannot be in the future.")
    return a, b


def _key(request: CityReportRequest, a: int, b: int) -> str:
    return json.dumps([[round(v, 4) for v in request.bbox], request.city.strip(), a, b])


# A background run may wait longer than a page request (the page asks for its state every second).
JOB_WAIT_SECONDS = 600


def _run(
    request: CityReportRequest,
    a: int,
    b: int,
    progress: Progress = None,
    wait: float = heavy_work.WAIT_SECONDS,
    on_wait: Optional[Callable] = None,
    owner: Optional[str] = None,
) -> dict:
    key = _key(request, a, b)
    kept = _kept_report(key, progress)
    if kept is not None:
        return kept
    with heavy_work.slot_in_thread(wait, on_wait, owner):
        # The run we waited for may have made this very report.
        return _kept_report(key, progress) or _build(request, a, b, key, progress)


def _kept_report(key: str, progress: Progress) -> Optional[dict]:
    report = _REPORTS.get(key)
    if report is not None and progress:
        for step in STEPS:
            progress(step)
    return report


def _build(request: CityReportRequest, a: int, b: int, key: str, progress: Progress) -> dict:
    global _source, _landmap
    _source = _source or LandsatSource()
    _landmap = _landmap or LandMapSource()
    report = build_report(
        tuple(request.bbox), request.city.strip(), a, b, _source, None, _landmap, None, progress
    )
    heavy_work.check_whole()
    _REPORTS.put(key, report)
    return report


@router.post("/api/cityreport/build")
async def city_report_build(request: CityReportRequest):
    a, b = _checked(request)
    try:
        return await run_in_threadpool(_run, request, a, b)
    except CityReportError as exc:
        raise HTTPException(exc.status, str(exc)) from exc


# Background runs with real progress: start returns a job id, the page asks for its state every second.
STEPS = ("year_a", "year_b", "landmap", "lights", "flood", "done")
_JOBS: dict[str, dict] = {}
# Unfinished reports at once: fewer than the places in the server's line, so reports never take them all.
MAX_JOBS = heavy_work.MAX_WAITING // 2
LEFT_PAGE_SECONDS = 180  # a waiting report nobody asks about any more gives its place back
_JOBS_LOCK = threading.Lock()
_POOL = ThreadPoolExecutor(max_workers=MAX_JOBS, thread_name_prefix="cityreport")


def _job_worker(job_id: str, request: CityReportRequest, a: int, b: int, owner: str) -> None:
    def progress(step: str) -> None:
        with _JOBS_LOCK:
            job = _JOBS.get(job_id)
            if job and step not in job["done"]:
                job["done"].append(step)
                job["timings"][step] = round(time.time() - job["started"], 1)

    def on_wait(ahead: Optional[int]) -> None:
        with _JOBS_LOCK:
            job = _JOBS.get(job_id)
            if job is None:
                return
            job["ahead"] = ahead
            if ahead is not None and time.time() - job["asked"] > LEFT_PAGE_SECONDS:
                raise heavy_work.Busy()
            if ahead is None:
                job["started"] = time.time()  # the time shown is the run's own, without the wait

    try:
        _run(request, a, b, progress, JOB_WAIT_SECONDS, on_wait, owner)
        state = {"status": "done", "key": _key(request, a, b)}
    except HTTPException as exc:  # the line was full, or this person already has their runs
        state = {"status": "error", "error": exc.detail, "code": exc.status_code}
    except CityReportError as exc:
        state = {"status": "error", "error": str(exc), "code": exc.status}
    except Exception:  # noqa: BLE001 - never leave the page waiting forever
        log.exception("city report job failed")
        state = {
            "status": "error",
            "error": "The city report could not be made. Please try again.",
            "code": 500,
        }
    with _JOBS_LOCK:
        if job_id in _JOBS:
            _JOBS[job_id].update(state, finished=time.time())
            log.info(
                "city report %s: %s in %.0f s, steps %s",
                request.city,
                state["status"],
                time.time() - _JOBS[job_id]["started"],
                _JOBS[job_id]["timings"],
            )


def _job_owner(http: Request) -> str:
    """Who started a job: only that person may read it back."""
    return heavy_work.owner_of(http)


@router.post("/api/cityreport/start")
async def city_report_start(request: CityReportRequest, http: Request):
    a, b = _checked(request)
    job_id = uuid.uuid4().hex
    owner = _job_owner(http)
    now = time.time()
    with _JOBS_LOCK:
        for old in [
            k for k, j in _JOBS.items() if now - j.get("finished", now) > 900 or now - j["started"] > 3600
        ]:
            _JOBS.pop(old, None)
        unfinished = [j for j in _JOBS.values() if j["status"] == "running"]
        if sum(j["owner"] == owner for j in unfinished) >= heavy_work.PER_OWNER:
            raise heavy_work.TooManyOfYours()
        if len(unfinished) >= MAX_JOBS:
            raise heavy_work.Busy()
        _JOBS[job_id] = {
            "status": "running",
            "done": [],
            "timings": {},
            "started": now,
            "asked": now,
            "owner": owner,
        }
    _POOL.submit(_job_worker, job_id, request, a, b, owner)
    return {"job": job_id, "steps": list(STEPS)}


@router.get("/api/cityreport/job/{job_id}")
async def city_report_job(job_id: str, http: Request):
    with _JOBS_LOCK:
        job = _JOBS.get(job_id)
        if job is None or job.get("owner") != _job_owner(http):
            raise HTTPException(
                404,
                "This city report run was not found (the server may have restarted). Press the button again.",
            )
        job["asked"] = time.time()
        ahead = job.get("ahead")
        out = {
            "status": job["status"],
            # True while other people's checks run first ("ahead" of them); the page can say so.
            "waiting": job["status"] == "running" and ahead is not None,
            "ahead": ahead or 0,
            "done": list(job["done"]),
            "timings": dict(job["timings"]),
            "seconds": round(time.time() - job["started"], 1),
        }
        if job["status"] == "done":
            out["report"] = _REPORTS.get(job["key"])
            if out["report"] is None:  # made some minutes ago and since replaced by newer reports
                raise HTTPException(404, "This city report is no longer kept here. Press the button again.")
        elif job["status"] == "error":
            out["error"], out["code"] = job["error"], job["code"]
    return out


@router.post("/api/cityreport/pdf", responses={200: {"content": {"application/pdf": {}}}})
async def city_report_pdf(request: CityReportRequest):
    a, b = _checked(request)
    if light_server.on():  # there a PDF is only drawn from a finished report, never the start of a new one
        report = _kept_report(_key(request, a, b), None)
        if report is None:
            heavy_work.mark_refused()
            raise HTTPException(409, "This report is no longer kept here. Make the report card again, then download it.")
    else:
        try:
            report = await run_in_threadpool(_run, request, a, b)
        except CityReportError as exc:
            raise HTTPException(exc.status, str(exc)) from exc
    pdf = await run_in_threadpool(render_pdf, report)
    # Header values must be plain ASCII: "Surat (સુરત)" used to crash the download (500).
    name = (
        "".join(ch if ch.isascii() and ch.isalnum() else "-" for ch in report["city"]).strip("-")[:60]
        or "city"
    )
    while "--" in name:
        name = name.replace("--", "-")
    return Response(
        pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="city-report-{name}-{a}-{b}.pdf"'},
    )
