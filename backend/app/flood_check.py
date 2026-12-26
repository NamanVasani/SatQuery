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

from . import heavy_work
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


def dry_season_window(latest: date, latitude: float, longitude: float | None = None) -> tuple[date, date]:
    """Default dry-season reference before `latest`: the place's own three driest months.

    The driest months come from WorldClim monthly rain (1970-2000) at the box centre, so this works the
    same in India, Nigeria, Brazil or Germany. Without a longitude (or over open sea) it falls back to
    February-April north of the equator and August-October south of it. The most recent such window
    that ends at least 30 days before `latest` is used.
    """
    months = None
    if longitude is not None:
        from .flood_features import driest_months, monthly_rain

        rain = monthly_rain(longitude, latitude)
        if rain is not None:
            months = driest_months(rain)
    if months is None:
        months = [2, 3, 4] if latitude >= 0 else [8, 9, 10]
    first_month, last_month = months[0], months[-1]
    year = latest.year
    while True:
        start_year = year - 1 if last_month < first_month else year
        end = date(year + (1 if last_month == 12 else 0), last_month % 12 + 1, 1) - timedelta(days=1)
        if end < latest - timedelta(days=30):
            return date(start_year, first_month, 1), end
        year -= 1


def _years_back(day: date, years: int) -> date:
    try:
        return day.replace(year=day.year - years)
    except ValueError:  # 29 February
        return day.replace(year=day.year - years, day=28)


SMOOTH_ROWS = 256  # rows smoothed at a time: the same numbers with a fraction of the memory


def box_smooth(values: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """3 x 3 mean of valid pixels in linear power (speckle reduction), returned in dB."""
    rows, cols = values.shape
    out = np.empty((rows, cols))
    for top in range(0, rows, SMOOTH_ROWS):
        bottom = min(rows, top + SMOOTH_ROWS)
        # One extra row above and below (the picture's own edge row is repeated at the border).
        near = np.clip(np.arange(top - 1, bottom + 1), 0, rows - 1)
        valid = mask[near]
        linear = np.pad(np.where(valid, np.power(10.0, values[near] / 10.0), 0.0), ((0, 0), (1, 1)), "edge")
        weight = np.pad(valid.astype("float64"), ((0, 0), (1, 1)), "edge")
        height = bottom - top
        total, count = np.zeros((height, cols)), np.zeros((height, cols))
        for dr in range(3):
            for dc in range(3):
                total += linear[dr : dr + height, dc : dc + cols]
                count += weight[dr : dr + height, dc : dc + cols]
        mean = np.where(count > 0, total / np.maximum(count, 1), np.nan)
        with np.errstate(divide="ignore", invalid="ignore"):
            out[top:bottom] = 10 * np.log10(mean)
    return out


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
    gy, gx = np.gradient(dem.astype("float64", copy=False), dy, dx)
    np.hypot(gx, gy, out=gx)
    return np.degrees(np.arctan(gx, out=gx), out=gx)


def steep_ground(dem: np.ndarray, bbox: list[float]) -> np.ndarray:
    return slope_degrees(np.nan_to_num(dem, nan=float(np.nanmean(dem))), bbox) > MAX_SLOPE_DEG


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


def town_and_forest(bbox: list[float]) -> dict | None:
    """Built-up and tree-cover shares of the box (ESA WorldCover 2021) - where radar misses floods.

    None when the free map cannot be read (the check still runs without this note)."""
    from .flood_features import grid, worldcover

    try:
        transform, shape = grid(bbox, 0.005)
        cover = worldcover(bbox, transform, shape)
    except Exception:  # noqa: BLE001 - optional extra; never break the flood check
        log.warning("Flood check: land cover for the town/forest note could not be read")
        return None
    built, trees = cover["built_share"], cover["tree_share"]
    if not np.isfinite(built).any():
        return None
    return {"built": float(np.nanmean(built)), "trees": float(np.nanmean(trees))}


def hidden_flood_note(cover: dict | None) -> str:
    """Plain warning when much of the box is town or forest (radar usually cannot see floods there)."""
    if not cover:
        return ""
    built, trees = cover["built"], cover["trees"]
    if built + trees < 0.25:
        return ""
    parts = []
    if built >= 0.1:
        parts.append(f"{built * 100:.0f}% is built-up")
    if trees >= 0.1:
        parts.append(f"{trees * 100:.0f}% is under trees")
    what = " and ".join(parts) or f"{(built + trees) * 100:.0f}% is town or forest"
    return (
        f"Of this box, {what}. Radar usually cannot see flood water between buildings or under trees, so real "
        "flooding there may be missed: check local news or the 'Radar measurements' tab."
    )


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
            return await heavy_work.in_thread(providers.dem_heights, bbox, GRID, GRID)
        heights = await _copernicus_dem(client, bbox)
        if heights is None and providers.backup_available():
            heights = await heavy_work.in_thread(providers.dem_heights, bbox, GRID, GRID)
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


OPTICAL_MAX_DAYS_APART = 3


async def optical_dry_ground(
    client, bbox: list[float], first: date, last: date, radar_day: date | None = None
) -> np.ndarray | None:
    """Dry bare-soil pixels from a cloud-free optical picture taken close to the radar pass (None when there is none).

    Only a picture within 3 days of the radar pass may veto radar water: floods recede within days, so an
    optical picture taken up to 24 days away (the old rule) can show drying mud where the radar really saw
    water on its own date."""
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
        if radar_day is not None:
            scenes = sorted(
                (sc for sc in scenes if abs((sc.datetime.date() - radar_day).days) <= OPTICAL_MAX_DAYS_APART),
                key=lambda sc: abs((sc.datetime.date() - radar_day).days),
            )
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
            "every 6-12 days over most land, so please try again in a few days.",
        )
    now_scene = recent[0]
    if request.reference_from:
        ref_first, ref_last = request.reference_from, request.reference_to
    else:
        ref_first, ref_last = dry_season_window(
            now_scene.datetime.date(), (request.south + request.north) / 2, (request.west + request.east) / 2
        )
    reference = await client.search_sar(
        recent_params.model_copy(update={"date_from": ref_first, "date_to": ref_last})
    )
    if not reference and not request.reference_from:
        # Sentinel-1 does not image every place every season (one satellite since 2022): try the same dry
        # months one and two years earlier before giving up.
        for years in (1, 2):
            first, last = _years_back(ref_first, years), _years_back(ref_last, years)
            reference = await client.search_sar(
                recent_params.model_copy(update={"date_from": first, "date_to": last})
            )
            if reference:
                ref_first, ref_last = first, last
                break
    if not reference:
        raise HTTPException(
            404,
            f"No dry-season radar picture of this area was found between {ref_first} and {ref_last} to compare with. "
            "Without a dry picture new water cannot be told from normal water. Try a nearby place, or try again later.",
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
    # Number work runs in a thread: other visitors' pages keep answering meanwhile.
    smooth_now = await heavy_work.in_thread(box_smooth, vv_now, mask_now)
    smooth_ref = await heavy_work.in_thread(box_smooth, vv_ref, mask_ref)
    del vv_now, vv_ref, mask_now, mask_ref
    valid &= np.isfinite(smooth_now) & np.isfinite(smooth_ref)
    dem = await _optional(fetch_dem(client, request.bbox), "terrain (DEM)")
    steep = None
    if dem is not None:
        steep = await heavy_work.in_thread(steep_ground, dem, request.bbox)
    dry, cover = await asyncio.gather(
        _optional(
            optical_dry_ground(client, request.bbox, recent_first, latest_day, now_scene.datetime.date()),
            "dry-ground check",
        ),
        _optional(heavy_work.in_thread(town_and_forest, request.bbox), "land cover (towns and forests)"),
    )
    maps = await heavy_work.in_thread(classify_flood, smooth_now, smooth_ref, valid, steep, dry)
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
            "No cloud-free optical picture within 3 days of the radar pass, so the dry-ground check was skipped."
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
    steep_share = float(maps["steep"].sum()) / max(1, int(valid.sum()))
    if steep_share >= 0.2:
        notes.append(
            f"{steep_share * 100:.0f}% of this box is steep ground. Flash floods in steep valleys and narrow wadis "
            "(like Derna, Libya, 2023) are fast and narrow, so radar usually misses them."
        )
    blind = hidden_flood_note(cover)
    if blind:
        notes.append(blind)
    days_old = (latest_day - now_scene.datetime.date()).days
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
        "flood_map_png": await heavy_work.in_thread(flood_png, maps),
        "notes": notes,
        "radar_blind_share": None if cover is None else round(cover["built"] + cover["trees"], 3),
        "limitations": LIMITATIONS,
    }
