"""Flood check: "Is my area flooded?" from Sentinel-1 radar change detection.

Radar sees through monsoon clouds. Calm water reflects the radar pulse away from the satellite, so
flooded land turns dark. One dark picture alone is ambiguous (dry sand, tarmac and radar shadow are
dark too), so the latest picture is compared with a dry-season reference of the same place.

Steps and thresholds (VV polarisation, terrain-flattened gamma0 in dB, 3 x 3 speckle smoothing):

* new water (flooded): latest VV below -17 dB (the same dark-water cut as the radar questions),
  AND at least 3 dB darker than the reference, AND the reference was not dark (VV at or above
  -15 dB: it was land then). The 3 dB drop is the common change-detection cut (UN-SPIDER
  recommended practice uses a similar after/before ratio).
* permanent water: dark in both pictures (rivers, lakes, ponds - or dry sand, which radar cannot tell
  apart) - shown but not counted as flood.
* always-dark ground (dark in the dry season too: dry sand, desert, tarmac) can never count as
  flood, which removes most desert false alarms.
* terrain mask: slopes steeper than 5 degrees (Copernicus 30 m DEM, through the same Sentinel Hub
  service) are excluded - radar shadow on hills looks like water and floods sit on flat ground.
* dry-ground check: when a cloud-free optical picture exists in the latest window, newly dark
  pixels that look like dry bare soil there (MNDWI <= 0 and BSI > 0.1, the radar page's check)
  are removed.
"""

from __future__ import annotations

from typing import ClassVar

import asyncio

import base64
import io
import logging
import math
from datetime import date, timedelta

import httpx
import numpy as np
from fastapi import HTTPException
from PIL import Image
from pydantic import Field, model_validator
from rasterio.io import MemoryFile

from .box_limits import too_big
from .farm_health import QUOTA_MESSAGE, is_quota_error
from .models import ImageRequest, SearchParams
from .performance import count_processing_call
from .sar_questions import LOW_VV_DB

log = logging.getLogger(__name__)
from .country_check import CountryChecked

FLOOD_DROP_DB = 3.0
REFERENCE_LAND_VV_DB = -15.0
MAX_SLOPE_DEG = 5.0
RECENT_DAYS = 24
GRID = 1920
DEM_SMOOTH_METRES = 90.0
MAX_AREA_DEGREES = 0.5
SIGNIFICANT_SHARE = 0.01

DEM_EVALSCRIPT = """//VERSION=3
function setup(){return {input:["DEM","dataMask"],output:{bands:2,sampleType:"FLOAT32"}}}
function evaluatePixel(s){return [s.DEM,s.dataMask]}
"""


class FloodCheckRequest(CountryChecked):
    """An area, and optionally the dates to use."""

    land_only: ClassVar[bool] = True
    west: float = Field(ge=-180, le=180)
    south: float = Field(ge=-90, le=90)
    east: float = Field(ge=-180, le=180)
    north: float = Field(ge=-90, le=90)
    date_to: date | None = None
    reference_from: date | None = None
    reference_to: date | None = None

    @model_validator(mode="after")
    def validate_area(self):
        """Check the box and the optional reference dates."""
        if self.west >= self.east or self.south >= self.north:
            raise ValueError("Area box must satisfy west < east and south < north")
        if too_big(self.west, self.south, self.east, self.north, MAX_AREA_DEGREES):
            raise ValueError("Area is too large for a flood check: draw a box under about 50 km per side.")
        if (self.reference_from is None) != (self.reference_to is None):
            raise ValueError("Give both reference dates or neither")
        if self.reference_from and self.reference_from > self.reference_to:
            raise ValueError("reference_from must be on or before reference_to")
        return self

    @property
    def bbox(self) -> list[float]:
        return [self.west, self.south, self.east, self.north]


def dry_season_window(latest: date, latitude: float) -> tuple[date, date]:
    """Default dry-season reference before `latest`.

    North of the equator (India and the South Asian monsoon) the driest months are February-April;
    south of it August-October. The most recent such window that ends before `latest` is used.
    """
    start_month, end_month, end_day = (2, 4, 30) if latitude >= 0 else (8, 10, 31)
    year = latest.year
    while date(year, end_month, end_day) >= latest - timedelta(days=30):
        year -= 1
    return date(year, start_month, 1), date(year, end_month, end_day)


def box_smooth(values: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """3 x 3 mean of valid pixels in linear power (speckle reduction), returned in dB."""
    linear = np.where(mask, np.power(10.0, values / 10.0), 0.0)
    weight = mask.astype("float64")
    pad_l = np.pad(linear, 1, mode="edge")
    pad_w = np.pad(weight, 1, mode="edge")
    total = np.zeros_like(linear)
    count = np.zeros_like(weight)
    rows, cols = values.shape
    for dr in range(3):
        for dc in range(3):
            total += pad_l[dr : dr + rows, dc : dc + cols]
            count += pad_w[dr : dr + rows, dc : dc + cols]
    mean = np.where(count > 0, total / np.maximum(count, 1), np.nan)
    with np.errstate(divide="ignore", invalid="ignore"):
        return 10 * np.log10(mean)


def slope_degrees(dem: np.ndarray, bbox: list[float]) -> np.ndarray:
    """Slope in degrees from a DEM on a WGS84 grid."""
    west, south, east, north = bbox
    rows, cols = dem.shape
    lat = math.radians((south + north) / 2)
    dx = (east - west) * 111_320 * math.cos(lat) / cols
    dy = (north - south) * 110_574 / rows
    # The DEM is 30 m data (heights rounded, noisy by a metre or so) stretched onto a fine grid: a 1 m step
    # between two 6 m pixels reads as a 9 degree "slope" on a flat delta. Average heights over about
    # three DEM cells (90 m) first so slope is measured at the scale the DEM really has.
    size = max(3, int(round(DEM_SMOOTH_METRES / max(min(dx, dy), 1e-6))) | 1)
    if size > 3:
        from .sar_change import box_mean

        size = min(size, max(3, (min(rows, cols) // 2) | 1))
        dem = box_mean(dem.astype("float64"), np.ones(dem.shape, dtype=bool), size)
    gy, gx = np.gradient(dem.astype("float64"), dy, dx)
    return np.degrees(np.arctan(np.hypot(gx, gy)))


def classify_flood(
    vv_now: np.ndarray,
    vv_ref: np.ndarray,
    valid: np.ndarray,
    steep: np.ndarray | None = None,
    dry_ground: np.ndarray | None = None,
) -> dict[str, np.ndarray]:
    """Boolean maps: analysed, new_water, permanent_water, always_dark, steep, dry_ground."""
    steep = np.zeros_like(valid) if steep is None else (steep & valid)
    analysed = valid & ~steep
    dark_now = vv_now < LOW_VV_DB
    land_before = vv_ref >= REFERENCE_LAND_VV_DB
    new_water = analysed & dark_now & land_before & (vv_now - vv_ref <= -FLOOD_DROP_DB)
    removed = np.zeros_like(valid)
    if dry_ground is not None:
        removed = new_water & dry_ground
        new_water &= ~dry_ground
    permanent = analysed & dark_now & (vv_ref < LOW_VV_DB)
    always_dark = analysed & ~land_before & ~permanent
    return {
        "analysed": analysed,
        "new_water": new_water,
        "permanent_water": permanent,
        "always_dark": always_dark,
        "steep": steep,
        "dry_ground": removed,
    }


def area_km2(bbox: list[float]) -> float:
    west, south, east, north = bbox
    lat = math.radians((south + north) / 2)
    return (east - west) * 111.32 * math.cos(lat) * (north - south) * 110.574


def flood_png(maps: dict[str, np.ndarray]) -> str:
    """Transparent overlay: new water bright cyan-blue, permanent water navy, excluded terrain grey."""
    shape = maps["analysed"].shape
    rgba = np.zeros((*shape, 4), dtype=np.uint8)
    rgba[maps["steep"]] = [120, 120, 120, 120]
    rgba[maps["permanent_water"]] = [30, 58, 138, 170]
    rgba[maps["new_water"]] = [6, 182, 212, 235]
    buffer = io.BytesIO()
    Image.fromarray(rgba, "RGBA").save(buffer, "PNG")
    return base64.b64encode(buffer.getvalue()).decode("ascii")


def percent_text(share: float) -> str:
    """One decimal, rounded half up from the 4-decimal share the page also shows (0.0015 -> "0.2")."""
    return f"{math.floor(round(share, 4) * 1000 + 0.5 + 1e-9) / 10:.1f}"


def verdict(share: float, km2: float, latest: str, reference: str) -> str:
    if share >= 0.10:
        lead = "Yes - large new water is visible."
    elif share >= SIGNIFICANT_SHARE:
        lead = "Some new water is visible."
    else:
        lead = "No clear flooding is visible."
    return (
        f"{lead} About {percent_text(share)}% of the checked land ({km2:.2f} km²) turned to water-like radar "
        f"signal on {latest} compared with the dry-season picture of {reference}."
    )


LIMITATIONS = [
    "Flooded towns and flooded forests can stay bright (radar bounces off walls and trunks), so floods inside "
    "built-up areas or under trees are often missed.",
    "Wind or heavy rain can roughen water and hide it; freshly ploughed wet fields and new rice paddies can look "
    "like new water.",
    "Each radar pixel here is about 20-100 m depending on the box size; small flooded lanes or plots are lost.",
    "The latest radar pass may be up to 12 days old (Sentinel-1 revisit). The scene dates are shown above.",
    "Steep slopes (over 5°) are left out because radar shadow looks like water; deserts and dry sand are left "
    "out when they were already dark in the dry season.",
    "This is an estimate for awareness, not an official flood warning. Follow local authority alerts.",
]


def image_request(bbox: list[float], first: date, last: date) -> ImageRequest:
    west, south, east, north = bbox
    return ImageRequest.model_construct(
        west=west,
        south=south,
        east=east,
        north=north,
        date_from=first,
        date_to=last,
        max_cloud_cover=100,
        width=GRID,
        height=GRID,
        scene_id=None,
        render="true_color",
    )


async def fetch_dem(client, bbox: list[float]) -> np.ndarray | None:
    """Copernicus 30 m DEM heights on the analysis grid; None on any problem.

    When Copernicus processing is refused (quota) or a backup provider is forced, the same GLO-30
    heights are read from Microsoft Planetary Computer instead of spending a refused call."""
    from . import providers

    if hasattr(client, "farm_indices"):  # ProviderClient: backups are configured
        if not providers.copernicus_usable():
            return await asyncio.to_thread(providers.dem_heights, bbox, GRID, GRID)
        heights = await _copernicus_dem(client, bbox)
        if heights is None and providers.backup_available():
            heights = await asyncio.to_thread(providers.dem_heights, bbox, GRID, GRID)
        return heights
    return await _copernicus_dem(client, bbox)


async def _copernicus_dem(client, bbox: list[float]) -> np.ndarray | None:
    """One small Copernicus processing call for DEM heights; None on any problem."""
    body = {
        "input": {
            "bounds": {"bbox": bbox, "properties": {"crs": "http://www.opengis.net/def/crs/OGC/1.3/CRS84"}},
            "data": [{"type": "dem", "dataFilter": {"demInstance": "COPERNICUS_30"}}],
        },
        "output": {
            "width": GRID,
            "height": GRID,
            "responses": [{"identifier": "default", "format": {"type": "image/tiff"}}],
        },
        "evalscript": DEM_EVALSCRIPT,
    }
    try:
        async with httpx.AsyncClient(timeout=60) as http:
            token = await client.token(http)
            count_processing_call()
            response = await http.post(
                client.settings.process_url,
                json=body,
                headers={"Authorization": f"Bearer {token}", "Accept": "image/tiff"},
            )
        if response.is_error:
            return None
        with MemoryFile(response.content) as memory, memory.open() as dataset:
            if dataset.shape != (GRID, GRID):
                return None
            heights = dataset.read(1).astype("float32")
            valid = dataset.read(2) == 1
        return np.where(valid, heights, np.nan) if valid.any() else None
    except (httpx.HTTPError, HTTPException, ValueError, Exception):  # DEM is optional
        return None


async def optical_dry_ground(client, bbox: list[float], first: date, last: date) -> np.ndarray | None:
    """Dry bare-soil pixels from a cloud-free optical picture in the latest window (None when there is none)."""
    try:
        params = SearchParams(
            west=bbox[0],
            south=bbox[1],
            east=bbox[2],
            north=bbox[3],
            date_from=first,
            date_to=last,
            max_cloud_cover=20,
        )
        scenes = await client.search(params)
        if not scenes:
            return None
        request = image_request(bbox, first, last).model_copy(update={"max_cloud_cover": 20})
        bands, clear, _ = await client.band_data(request, scenes[0])
    except (HTTPException, AttributeError, TypeError, ValueError):
        return None
    if getattr(clear, "shape", None) != (GRID, GRID) or clear.mean() < 0.5:
        return None

    def nd(a, b):
        total = a + b
        return np.where(total != 0, (a - b) / np.where(total != 0, total, 1), 0.0)

    mndwi = nd(bands["B03"], bands["B11"])
    bsi = nd(bands["B11"] + bands["B04"], bands["B08"] + bands["B02"])
    return clear & (mndwi <= 0) & (bsi > 0.10)


# The terrain and dry-ground layers only refine the answer: a slow backup provider must never hold the
# whole flood check hostage, so each gets a time limit and is skipped (with a note) when it runs out.
OPTIONAL_STEP_SECONDS = 150


async def _optional(step, name: str):
    try:
        return await asyncio.wait_for(step, OPTIONAL_STEP_SECONDS)
    except TimeoutError:
        log.warning("Flood check: %s skipped after %ss", name, OPTIONAL_STEP_SECONDS)
        return None


async def run_flood_check(client, request: FloodCheckRequest, today: date | None = None) -> dict:
    """Compare the latest radar picture with a dry-season one and measure new water."""
    today = today or date.today()
    latest_day = min(request.date_to or today, today)
    recent_first = latest_day - timedelta(days=RECENT_DAYS)
    recent_params = SearchParams(
        west=request.west, south=request.south, east=request.east, north=request.north,
        date_from=recent_first, date_to=latest_day, max_cloud_cover=100,
    )  # fmt: skip
    recent = await client.search_sar(recent_params)
    if not recent:
        raise HTTPException(
            404,
            f"No Sentinel-1 radar pass covered this area between {recent_first} and {latest_day}. Radar passes "
            "every 6-12 days over most of India, so try again in a few days, or pick an earlier end date.",
        )
    now_scene = recent[0]
    if request.reference_from:
        ref_first, ref_last = request.reference_from, request.reference_to
    else:
        ref_first, ref_last = dry_season_window(
            now_scene.datetime.date(), (request.south + request.north) / 2
        )
    reference = await client.search_sar(
        recent_params.model_copy(update={"date_from": ref_first, "date_to": ref_last})
    )
    if not reference:
        raise HTTPException(
            404,
            f"No dry-season radar picture of this area was found between {ref_first} and {ref_last} to compare with. "
            "Pick other reference dates.",
        )
    ref_scene = reference[0]
    try:
        now_request = image_request(request.bbox, recent_first, latest_day)
        ref_request = image_request(request.bbox, ref_first, ref_last)
        # Both radar pictures are read at the same time (each mostly waits on the satellite server).
        (vv_now, _, mask_now, _), (vv_ref, _, mask_ref, _) = await asyncio.gather(
            client.sar_data(now_request, now_scene), client.sar_data(ref_request, ref_scene)
        )
    except HTTPException as exc:
        if is_quota_error(exc):
            raise HTTPException(503, QUOTA_MESSAGE) from exc
        raise
    valid = mask_now & mask_ref
    if valid.mean() < 0.2:
        raise HTTPException(
            422,
            "The two radar pictures overlap over too little of this area (swath edge). Move or shrink the box.",
        )
    smooth_now = box_smooth(vv_now, mask_now)
    smooth_ref = box_smooth(vv_ref, mask_ref)
    valid &= np.isfinite(smooth_now) & np.isfinite(smooth_ref)
    dem = await _optional(fetch_dem(client, request.bbox), "terrain (DEM)")
    steep = None
    if dem is not None:
        slope = slope_degrees(np.nan_to_num(dem, nan=float(np.nanmean(dem))), request.bbox)
        steep = slope > MAX_SLOPE_DEG
    dry = await _optional(
        optical_dry_ground(client, request.bbox, recent_first, latest_day), "dry-ground check"
    )
    maps = classify_flood(smooth_now, smooth_ref, valid, steep, dry)
    analysed = int(maps["analysed"].sum())
    if analysed == 0:
        raise HTTPException(
            422, "Every pixel in this box is steep terrain or missing radar data, so no check was possible."
        )
    pixel_km2 = area_km2(request.bbox) / (GRID * GRID)
    share = float(maps["new_water"].sum()) / analysed
    flooded_km2 = float(maps["new_water"].sum()) * pixel_km2
    latest_label = now_scene.datetime.date().isoformat()
    ref_label = ref_scene.datetime.date().isoformat()
    notes = []
    if dem is None:
        notes.append(
            "The terrain (DEM) layer was not available, so hills were not masked: treat dark hill slopes with care."
        )
    else:
        notes.append(
            f"{float(maps['steep'].sum()) / max(1, int(valid.sum())) * 100:.1f}% of the box is steep terrain and was left out."
        )
    if dry is None:
        notes.append(
            "No cloud-free optical picture was available in the latest window for the dry-ground check."
        )
    elif maps["dry_ground"].any():
        notes.append(
            f"{float(maps['dry_ground'].sum()) * pixel_km2:.2f} km² of newly dark ground looked like dry bare soil "
            "in a cloud-free optical picture and was not counted as flood."
        )
    always_dark = float((maps["always_dark"] | maps["permanent_water"]).sum()) / analysed
    if always_dark >= 0.2:
        notes.append(
            f"{always_dark * 100:.0f}% of the area was already dark in the dry season (rivers and lakes, but also sand, "
            "desert, smooth bare ground or tarmac); it is not counted as flood."
        )
    days_old = (today - now_scene.datetime.date()).days
    if days_old > 7:
        notes.append(f"The latest radar pass is {days_old} days old; conditions may have changed since.")
    return {
        "bbox": request.bbox,
        "latest_scene": {"id": now_scene.id, "date": latest_label},
        "reference_scene": {"id": ref_scene.id, "date": ref_label},
        "reference_window": [ref_first.isoformat(), ref_last.isoformat()],
        "flooded_share": round(share, 4),
        "flooded_km2": round(flooded_km2, 3),
        "permanent_water_km2": round(float(maps["permanent_water"].sum()) * pixel_km2, 3),
        "analysed_km2": round(analysed * pixel_km2, 3),
        "terrain_masked": dem is not None,
        "dry_ground_checked": dry is not None,
        "flooded": share >= SIGNIFICANT_SHARE,
        "answer": verdict(share, flooded_km2, latest_label, ref_label),
        "flood_map_png": flood_png(maps),
        "notes": notes,
        "limitations": LIMITATIONS,
    }
