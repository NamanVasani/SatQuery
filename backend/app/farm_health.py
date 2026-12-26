"""Farm health: crop greenness (NDVI) and leaf moisture (NDMI) of one field over a season.

How it works (kept cheap because every picture spends Copernicus processing quota):

* The season (default the last 6 months) is split into calendar months. For each month one
  free catalogue search picks the least-cloudy Sentinel-2 L2A scene over the field.
* For each picked scene one small processing call returns per-pixel NDVI and NDMI at the
  native 10 m grid, with cloud, shadow and snow pixels removed by the scene classification
  (SCL classes 4-7 are kept: vegetation, bare soil, water, unclassified).
* A month whose field is mostly hidden (under 40% clear pixels) is shown as "too cloudy"
  instead of a misleading point.

Science and thresholds:

* NDVI = (B08 - B04) / (B08 + B04): greenness / leaf amount. NDMI = (B08 - B11) / (B08 + B11):
  water in leaves. Typical growing crops: NDVI 0.5-0.85, NDMI 0.1-0.4. Bare or fallow soil:
  NDVI 0.1-0.2, NDMI below 0.
* Health score (0-100) = 70% greenness + 30% moisture, each mapped linearly:
  NDVI 0.15 -> 0, 0.75 -> 100 and NDMI -0.10 -> 0, 0.40 -> 100.
* Weak patch: pixel NDVI at least 20% below the field median of the same picture.
  Dry patch: pixel NDMI at least 0.10 below the field median. Patches are only judged when the
  field median NDVI is above 0.30 (a crop is actually standing).
* Zone notes: the field is split into a 3 x 3 grid (north-west ... south-east). A zone is
  flagged when its mean NDVI is 15% or more below the field mean in the latest picture; the
  note says since which picture it has stayed that low.
"""

from __future__ import annotations

from typing import ClassVar

import asyncio
import base64
import calendar
import io
import math
from datetime import date

import numpy as np
from fastapi import HTTPException
from PIL import Image
from pydantic import Field, model_validator
from rasterio.io import MemoryFile

from . import heavy_work
from .box_limits import too_big, too_small
from .models import ImageRequest, SearchParams
from .country_check import CountryChecked
from . import farm_series, providers

FARM_EVALSCRIPT = """//VERSION=3
function setup(){return {input:["B04","B08","B11","SCL","dataMask"],output:{bands:3,sampleType:"FLOAT32"}}}
function evaluatePixel(s){let a=s.B08+s.B04,b=s.B08+s.B11;if(a===0||b===0)return [0,0,0];return [(s.B08-s.B04)/a,(s.B08-s.B11)/b,s.dataMask]}
"""

MIN_CLEAR_SHARE = 0.40
CROP_PRESENT_NDVI = 0.30
NEVER_CROP_NDVI = 0.40  # a real crop field gets greener than this at least once in a season
WEAK_RELATIVE = 0.20
DRY_NDMI_GAP = 0.10
ZONE_WEAK_RELATIVE = 0.15
ZONE_DRY_GAP = 0.08
MAX_FIELD_DEGREES = 0.30  # about 33 km: a field up to a whole farming district's worth of fields
# Above this side length the box holds more than farmland (towns, forest, water), so only the pixels the
# ESA WorldCover 2021 map calls cropland are measured. One field is measured as drawn.
CROPLAND_ONLY_ABOVE_M = 2500
MIN_CROPLAND_SHARE = 0.03
MIN_FIELD_DEGREES = 0.0009  # about 100 m
PIXEL_M = 10.0

QUOTA_MESSAGE = (
    "The free Copernicus satellite allowance for this month is used up (or the key was refused), so new "
    "pictures cannot be processed right now. Saved reports still work. Please try again after the allowance "
    "resets at the start of next month."
)

ZONE_NAMES = [
    ["north-west", "north", "north-east"],
    ["west", "centre", "east"],
    ["south-west", "south", "south-east"],
]


class FarmHealthRequest(CountryChecked):
    """A field box and how many months back to look."""

    land_only: ClassVar[bool] = True
    west: float = Field(ge=-180, le=180)
    south: float = Field(ge=-90, le=90)
    east: float = Field(ge=-180, le=180)
    north: float = Field(ge=-90, le=90)
    months: int = Field(default=6, ge=2, le=12)
    max_cloud_cover: float = Field(default=40, ge=0, le=100)
    end_date: date | None = None

    @model_validator(mode="after")
    def validate_field(self):
        """Check the box is a field-sized area."""
        if self.west >= self.east or self.south >= self.north:
            raise ValueError("Field box must satisfy west < east and south < north")
        if too_big(self.west, self.south, self.east, self.north, MAX_FIELD_DEGREES):
            raise ValueError("Area is too large: draw a box under about 30 km per side.")
        if too_small(self.west, self.south, self.east, self.north, MIN_FIELD_DEGREES):
            raise ValueError(
                "Field is too small: draw a box at least about 100 m per side (a 10 m pixel grid)."
            )
        return self

    @property
    def bbox(self) -> list[float]:
        return [self.west, self.south, self.east, self.north]


def field_grid(bbox: list[float]) -> tuple[int, int]:
    """Pixel grid (width, height): Sentinel-2's native 10 m for a field, coarser for a large area."""
    width, height, _ = farm_series.grid_for(bbox)
    return width, height


def box_side_m(bbox: list[float]) -> float:
    west, south, east, north = bbox
    lat = math.radians((south + north) / 2)
    return max((east - west) * 111_320 * math.cos(lat), (north - south) * 110_574)


month_windows = farm_series.month_windows


def is_quota_error(exc: HTTPException) -> bool:
    """True for Copernicus 401/402/403 processing refusals (quota used up or key refused)."""
    detail = str(exc.detail)
    return any(f"({code})" in detail for code in (401, 402, 403)) or "rejected SatQuery's key" in detail


def health_score(ndvi: float, ndmi: float) -> int:
    """0-100 crop health from mean NDVI and NDMI (see module docstring)."""
    green = min(1.0, max(0.0, (ndvi - 0.15) / 0.60))
    wet = min(1.0, max(0.0, (ndmi + 0.10) / 0.50))
    return int(round(100 * (0.7 * green + 0.3 * wet)))


OFF_SEASON = "Outside the growing season"


def season_state(points: list[dict]) -> str:
    """What the latest picture shows: "growing", "off_season", "bare" (no crop) or "never_green".

    off_season: this field was crop-green earlier in these months and is now far below that peak with little
    left standing (after harvest, just sown, winter or dry season). A health score would call that "Low",
    which reads as a sick crop when there is simply no season on."""
    latest, peak = points[-1]["ndvi_mean"], max(p["ndvi_mean"] for p in points)
    if len(points) >= 3 and peak < NEVER_CROP_NDVI:
        return "never_green"
    if latest <= CROP_PRESENT_NDVI:
        return "bare"
    if latest < 0.6 * peak and points[-1]["score"] < 45:
        return "off_season"
    return "growing"


def score_label(score: int, bare: bool = False, off_season: bool = False) -> str:
    if bare:
        return "Bare"
    if off_season:
        return OFF_SEASON
    if score >= 70:
        return "Good"
    if score >= 45:
        return "Fair"
    return "Low"


def scene_stats(ndvi: np.ndarray, ndmi: np.ndarray, mask: np.ndarray) -> dict | None:
    """Field summary for one picture, or None when too little of the field is clear."""
    clear = float(mask.mean()) if mask.size else 0.0
    if clear < MIN_CLEAR_SHARE or mask.sum() < 4:
        return None
    v, m = ndvi[mask], ndmi[mask]
    return {
        "clear_share": round(clear, 3),
        "ndvi_mean": round(float(v.mean()), 3),
        "ndvi_p10": round(float(np.percentile(v, 10)), 3),
        "ndvi_p90": round(float(np.percentile(v, 90)), 3),
        "ndmi_mean": round(float(m.mean()), 3),
        "score": health_score(float(v.mean()), float(m.mean())),
    }


SCATTERED_WEAK_SHARE = 0.10  # below this, weak pixels are noise and growth counts as even


def evenness_note(weak_share: float) -> str:
    """Never "growth looks even" next to a big weak-patch figure (bug: 26% weak patches + "even")."""
    if weak_share < SCATTERED_WEAK_SHARE:
        return "No part of the field lags the rest by 15% or more in the latest picture: growth looks even."
    return (
        f"About {weak_share * 100:.0f}% of the field is in small scattered weak patches (red on the map), "
        "but no large part of the field lags the rest as a whole."
    )


def patch_classes(ndvi: np.ndarray, ndmi: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """Per-pixel class for the latest picture: 0 no data, 1 healthy, 2 weak, 3 dry, 4 weak and dry,
    5 bare / no crop (the whole field has no crop, so no part of it can be called healthy)."""
    classes = np.zeros(ndvi.shape, dtype=np.uint8)
    if mask.sum() == 0:
        return classes
    median_v = float(np.median(ndvi[mask]))
    median_m = float(np.median(ndmi[mask]))
    if median_v <= CROP_PRESENT_NDVI:
        classes[mask] = 5
        return classes
    classes[mask] = 1
    weak = mask & (ndvi < median_v * (1 - WEAK_RELATIVE))
    dry = mask & (ndmi < median_m - DRY_NDMI_GAP)
    classes[weak] = 2
    classes[dry] = 3
    classes[weak & dry] = 4
    return classes


PATCH_GROUPS = (
    (1, "healthy", "Healthy"),
    (2, "weak", "Less green than the rest"),
    (3, "dry", "Drier than the rest"),
    (4, "weak_and_dry", "Less green and drier"),
    (5, "bare", "Bare, no crop"),
)


def patch_groups(classes: np.ndarray) -> list[dict]:
    """The map's colours as groups that never overlap: every measured pixel is in exactly one, and the whole
    percentages add up to 100 (they used to reach 115: a weak and dry patch was counted twice)."""
    counts = [int((classes == code).sum()) for code, *_ in PATCH_GROUPS]
    total = sum(counts)
    if not total:
        return []
    exact = [100 * n / total for n in counts]
    percent = [int(v) for v in exact]
    # Largest remainders get the points that rounding down left over.
    for i in sorted(range(len(exact)), key=lambda i: percent[i] - exact[i])[: 100 - sum(percent)]:
        percent[i] += 1
    return [
        {"id": name, "label": label, "share": round(n / total, 4), "percent": p}
        for (_, name, label), n, p in zip(PATCH_GROUPS, counts, percent)
    ]


FULL_HD = 1920


def classes_png(classes: np.ndarray, full_hd: bool = False) -> str:
    """Colour the patch classes as a transparent PNG (base64); Full HD (1920 px wide, sharp squares) on request."""
    palette = np.array(
        [
            [0, 0, 0, 0],
            [34, 160, 80, 90],  # healthy: light green tint
            [220, 38, 38, 210],  # weak greenness: red
            [245, 158, 11, 210],  # dry: amber
            [127, 29, 29, 230],  # weak and dry: dark red
            [120, 113, 108, 150],  # bare / no crop: grey-brown
        ],
        dtype=np.uint8,
    )
    image = Image.fromarray(palette[classes], "RGBA")
    if full_hd:
        rows, cols = classes.shape
        image = image.resize((FULL_HD, max(1, round(FULL_HD * rows / cols))), Image.NEAREST)
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    return base64.b64encode(buffer.getvalue()).decode("ascii")


def zone_means(values: np.ndarray, mask: np.ndarray) -> list[list[float | None]]:
    """Mean value in each cell of a 3 x 3 grid (row 0 = north); None when a cell has few clear pixels."""
    rows, cols = values.shape
    out: list[list[float | None]] = []
    for r in range(3):
        row = []
        for c in range(3):
            sl = (slice(r * rows // 3, (r + 1) * rows // 3), slice(c * cols // 3, (c + 1) * cols // 3))
            cell_mask = mask[sl]
            row.append(
                float(values[sl][cell_mask].mean())
                if cell_mask.sum() >= max(3, cell_mask.size * 0.3)
                else None
            )
        out.append(row)
    return out


def _month_label(day: str) -> str:
    d = date.fromisoformat(day[:10])
    return f"{calendar.month_name[d.month]} {d.year}"


def zone_notes(points: list[dict]) -> list[str]:
    """Plain-English notes about parts of the field that lag the rest.

    `points` are valid pictures oldest first, each with "date", "ndvi_mean", "ndmi_mean",
    "ndvi_zones" and "ndmi_zones".
    """
    if not points:
        return []
    latest = points[-1]
    if latest["ndvi_mean"] <= CROP_PRESENT_NDVI:
        return []
    notes = []
    for r in range(3):
        for c in range(3):
            name = ZONE_NAMES[r][c]

            def gap(point, r=r, c=c):
                zone = point["ndvi_zones"][r][c]
                if zone is None or point["ndvi_mean"] <= 0:
                    return None
                return (zone - point["ndvi_mean"]) / point["ndvi_mean"]

            now = gap(latest)
            if now is not None and now <= -ZONE_WEAK_RELATIVE:
                since = latest["date"]
                for point in reversed(points[:-1]):
                    g = gap(point)
                    if g is None or g > -ZONE_WEAK_RELATIVE:
                        break
                    since = point["date"]
                when = (
                    f"since {_month_label(since)}"
                    if since != latest["date"]
                    else f"in the latest picture ({latest['date'][:10]})"
                )
                notes.append(
                    f"The {name} part of the field is {abs(now) * 100:.0f}% less green than the field average {when}. "
                    "Worth walking there to check irrigation reach, pests, disease, weeds or poor soil."
                )
            zone_m = latest["ndmi_zones"][r][c]
            if zone_m is not None and zone_m - latest["ndmi_mean"] <= -ZONE_DRY_GAP:
                notes.append(
                    f"The {name} part shows drier leaves than the rest (leaf moisture index "
                    f"{zone_m:.2f} vs {latest['ndmi_mean']:.2f} field average). Check whether water reaches it evenly."
                )
    return notes


def trend_notes(points: list[dict]) -> list[str]:
    """Field-level notes from the season curve."""
    if not points:
        return ["No clear picture of this field was found in the season, so no health curve could be drawn."]
    notes = []
    latest = points[-1]
    if len(points) >= 2:
        before = points[-2]
        change = latest["ndvi_mean"] - before["ndvi_mean"]
        if change <= -0.10:
            notes.append(
                f"Field greenness dropped from {before['ndvi_mean']:.2f} to {latest['ndvi_mean']:.2f} between "
                f"{before['date'][:10]} and {latest['date'][:10]}. This is normal right after harvest; if the crop is "
                "still standing it can mean water stress, pests or disease."
            )
        elif change >= 0.10:
            notes.append(
                f"Field greenness rose from {before['ndvi_mean']:.2f} to {latest['ndvi_mean']:.2f} between "
                f"{before['date'][:10]} and {latest['date'][:10]}: the crop is growing."
            )
        peak = max(points, key=lambda p: p["ndvi_mean"])
        if peak is not latest and peak["ndvi_mean"] > CROP_PRESENT_NDVI:
            notes.append(
                f"The greenest picture this season was {peak['date'][:10]} (greenness {peak['ndvi_mean']:.2f})."
            )
            if CROP_PRESENT_NDVI < latest["ndvi_mean"] < 0.6 * peak["ndvi_mean"]:
                # Bug (France, November): a winter-wheat field just after sowing scored "Low" with no context.
                notes.append(
                    "The latest picture is much less green than that peak. Outside the growing season (after harvest, "
                    "a young crop, winter or a dry season) this is normal, so judge the crop by the curve, not only "
                    "by today's score."
                )
    season_peak = max(p["ndvi_mean"] for p in points)
    if len(points) >= 3 and season_peak < NEVER_CROP_NDVI:
        # A city block or a road is "bare" every month: never call it fallow between crops (bug: Ludhiana city).
        # A city block is "bare" every month, but so is a farm between harvests, in a dry season or in
        # winter (bug: a French wheat field checked Jul-Dec was called "buildings or roads").
        notes.append(
            f"This box was never crop-green in these months (greenest value {season_peak:.2f}). Either no crop was "
            "growing in this period (after harvest, in a dry season or in winter) or it is not farmland (buildings, "
            "roads, water or bare land). Choose 12 months to include the main growing season."
        )
    elif latest["ndvi_mean"] <= CROP_PRESENT_NDVI:
        notes.append(
            f"In the latest picture ({latest['date'][:10]}) the field looks mostly bare or fallow (greenness "
            f"{latest['ndvi_mean']:.2f}), so weak-patch checks were skipped. A low score is expected between crops."
        )
    return notes


LIMITATIONS = [
    "Not agronomic advice: the satellite shows where to look, not why. Confirm on the ground before spending on "
    "water, fertiliser or pesticide.",
    "Satellite pixels are 10 m x 10 m, so field edges, bunds, trees and paths mix into border pixels; very small "
    "fields (under about 1 acre) give rough results.",
    "Clouds hide the ground in the rainy season (and in winter in cloudy climates). Cloudy months are shown as "
    "gaps; one picture per month is used.",
    "The health score is a rule of thumb from greenness and leaf moisture. It is not trained on harvests, so "
    "it says how green and wet the crop looks, not how much it will yield.",
    "Different crops and growth stages have different normal greenness: compare a field with itself over time, "
    "not with a neighbour's crop.",
    "The box is a rectangle: if it includes a road, pond or a neighbour's field, those pixels are counted too.",
]


async def fetch_field(client, request: FarmHealthRequest, scene) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """One processing call: NDVI, NDMI and clear-pixel mask for the scene's own day."""
    day = scene.datetime.date()
    width, height = field_grid(request.bbox)
    image_request = ImageRequest.model_construct(
        west=request.west,
        south=request.south,
        east=request.east,
        north=request.north,
        date_from=day,
        date_to=day,
        max_cloud_cover=100,
        width=width,
        height=height,
        scene_id=scene.id,
        render="ndvi",
    )
    if hasattr(client, "farm_indices"):  # Copernicus with automatic backup providers
        data = await client.farm_indices(image_request, scene, FARM_EVALSCRIPT)
    else:
        data, _ = await client._process(image_request, scene, FARM_EVALSCRIPT, "image/tiff")
    try:
        with MemoryFile(data) as memory, memory.open() as dataset:
            if dataset.shape != (height, width) or dataset.count != 3:
                raise ValueError("Unexpected farm grid or bands")
            ndvi = dataset.read(1).astype("float32", copy=False)
            ndmi = dataset.read(2).astype("float32", copy=False)
            mask = dataset.read(3) == 1
    except Exception as exc:
        raise HTTPException(
            502, "The satellite service returned an unreadable field picture. Please try again."
        ) from exc
    mask &= np.isfinite(ndvi) & np.isfinite(ndmi)
    return ndvi, ndmi, mask


async def pick_monthly_scenes(
    client, request: FarmHealthRequest, end: date
) -> list[tuple[str, object | None]]:
    """For each month, the least-cloudy scene (None when the month has none under the cloud limit)."""
    windows = month_windows(end, request.months)

    async def one(first: date, last: date):
        params = SearchParams(
            west=request.west,
            south=request.south,
            east=request.east,
            north=request.north,
            date_from=first,
            date_to=last,
            max_cloud_cover=request.max_cloud_cover,
        )
        scenes = await client.search(params)
        return min(scenes, key=lambda s: (s.cloud_cover, -s.datetime.timestamp())) if scenes else None

    picked = await asyncio.gather(*(one(first, last) for first, last in windows))
    return [(first.strftime("%Y-%m"), scene) for (first, _), scene in zip(windows, picked)]


def use_direct_reads(client) -> bool:
    """Read free COGs directly (fast, no quota) when the live client cannot use Copernicus processing."""
    return isinstance(client, providers.ProviderClient) and not providers.copernicus_usable()


async def _months_via_processing(client, request: FarmHealthRequest, end: date) -> tuple[list[tuple], bool]:
    """(month, scene, arrays | exception | None) per month through the processing client (Copernicus)."""
    months = await pick_monthly_scenes(client, request, end)
    # All months are downloaded at the same time (one after another took 6x as long).
    fetched = await asyncio.gather(
        *(fetch_field(client, request, scene) for _, scene in months if scene is not None),
        return_exceptions=True,
    )
    results = iter(fetched)
    rows = []
    for month, scene in months:
        if scene is None:
            rows.append((month, None, None, None))
            continue
        rows.append((month, scene.id, scene.datetime.date(), round(scene.cloud_cover, 1), next(results)))
    return rows, False


async def _months_direct(request: FarmHealthRequest, end: date) -> list[tuple]:
    pictures, *_ = await heavy_work.in_thread(
        farm_series.monthly_pictures,
        request.bbox,
        end,
        request.months,
        request.max_cloud_cover,
        MIN_CLEAR_SHARE,
    )
    rows = []
    for pic in pictures:
        if pic.scene_id is None:
            rows.append((pic.month, None, None, None))
        else:
            rows.append((pic.month, pic.scene_id, pic.day, pic.cloud, (pic.ndvi, pic.ndmi, pic.mask)))
    return rows


def cropland_mask(bbox: list[float], width: int, height: int) -> np.ndarray | None:
    """True where ESA WorldCover 2021 maps cropland, on the analysis grid (None when it cannot be read)."""
    from . import worldcover

    try:
        size = max(width, height)
        codes = worldcover.read_codes(bbox, size)
    except Exception:  # the land map is a refinement; without it the whole box is measured
        return None
    if codes is None:
        return None
    image = Image.fromarray(codes).resize((width, height), Image.NEAREST)
    return np.asarray(image) == 40


async def run_farm_health(client, request: FarmHealthRequest, today: date | None = None) -> dict:
    """Build the season curve, patch map and notes for one field or a farming area."""
    end = request.end_date or today or date.today()
    end = min(end, today or date.today())
    side_m = box_side_m(request.bbox)
    area_mode = side_m > CROPLAND_ONLY_ABOVE_M
    width, height = field_grid(request.bbox)

    async def no_mask():
        return None

    # The farmland map is read at the same time as the months (one after the other added ~8 s).
    # Decide once: Copernicus can become unusable mid-run (quota spent -> backup source), and
    # asking twice then mixed the two result shapes (a 500 "too many values to unpack").
    direct = use_direct_reads(client)
    months_job = _months_direct(request, end) if direct else _months_via_processing(client, request, end)
    mask_job = heavy_work.in_thread(cropland_mask, request.bbox, width, height) if area_mode else no_mask()
    months, farmland = await asyncio.gather(months_job, mask_job)
    if not direct:
        months = months[0]
    if area_mode:
        if farmland is not None and farmland.mean() < MIN_CROPLAND_SHARE:
            raise HTTPException(
                422,
                f"Only {farmland.mean() * 100:.0f}% of this area is farmland on the ESA WorldCover 2021 map, "
                "too little to judge crops. Move the box onto farmland.",
            )
    timeline: list[dict] = []
    valid: list[dict] = []
    latest_arrays = None
    quota_hit = False
    for row in months:
        month, scene_id, day = row[0], row[1], row[2]
        if scene_id is None:
            timeline.append({"month": month, "status": "no_scene", "date": None})
            continue
        cloud, result = row[3], row[4]
        if quota_hit:
            timeline.append({"month": month, "status": "not_processed", "date": day.isoformat()})
            continue
        if isinstance(result, BaseException):
            if isinstance(result, HTTPException) and is_quota_error(result):
                quota_hit = True
                timeline.append({"month": month, "status": "not_processed", "date": day.isoformat()})
                continue
            raise result
        ndvi, ndmi, mask = result
        if farmland is not None and farmland.shape == mask.shape:
            mask = mask & farmland
            # Clear share is judged on the farmland only (scene_stats would compare with the whole box).
            clear_farm = float(mask.sum() / farmland.sum()) if farmland.sum() else 0.0
            stats = None
            if clear_farm >= MIN_CLEAR_SHARE and mask.sum() >= 4:
                stats = scene_stats(ndvi, ndmi, mask | ~farmland)  # clear share of the box passes the gate
                if stats is not None:
                    v, m = ndvi[mask], ndmi[mask]
                    stats.update(
                        clear_share=round(clear_farm, 3),
                        ndvi_mean=round(float(v.mean()), 3),
                        ndvi_p10=round(float(np.percentile(v, 10)), 3),
                        ndvi_p90=round(float(np.percentile(v, 90)), 3),
                        ndmi_mean=round(float(m.mean()), 3),
                        score=health_score(float(v.mean()), float(m.mean())),
                    )
        else:
            stats = scene_stats(ndvi, ndmi, mask)
        entry = {"month": month, "date": day.isoformat(), "scene_id": scene_id, "scene_cloud_cover": cloud}
        if stats is None:
            entry.update(status="too_cloudy", clear_share=round(float(mask.mean()), 3))
            timeline.append(entry)
            continue
        entry.update(status="ok", **stats)
        timeline.append(entry)
        valid.append({**entry, "ndvi_zones": zone_means(ndvi, mask), "ndmi_zones": zone_means(ndmi, mask)})
        latest_arrays = (ndvi, ndmi, mask)
    if quota_hit and not valid:
        raise HTTPException(503, QUOTA_MESSAGE)
    if not valid:
        raise HTTPException(
            404,
            "No clear picture of this field was found in the last "
            f"{request.months} months under the {request.max_cloud_cover:g}% cloud limit. In a rainy or cloudy season, "
            "look back more months.",
        )
    classes = patch_classes(*latest_arrays)
    analysed = int((classes > 0).sum())
    share = lambda *codes: round(float(np.isin(classes, codes).sum()) / analysed, 4) if analysed else 0.0  # noqa: E731
    latest = valid[-1]
    bare = latest["ndvi_mean"] <= CROP_PRESENT_NDVI
    state = season_state(valid)
    zones = zone_notes(valid)
    notes = trend_notes(valid) + zones
    if not bare and not zones:
        notes.append(evenness_note(share(2, 4)))
    if quota_hit:
        notes.append(
            "Some months could not be processed because the free satellite allowance ran out; they are shown as gaps."
        )
    noun = "area" if area_mode else "field"
    if area_mode:
        notes = [
            n.replace("Field greenness", "Farmland greenness")
            .replace("of the field", "of the farmland")
            .replace("the field", "the farmland")
            for n in notes
        ]
    pixel_m = farm_series.grid_for(request.bbox)[2]
    return {
        "bbox": request.bbox,
        "score": latest["score"],
        "score_label": score_label(latest["score"], bare, state == "off_season"),
        "season_state": state,
        "latest_date": latest["date"],
        "latest_ndvi": latest["ndvi_mean"],
        "latest_ndmi": latest["ndmi_mean"],
        "timeline": timeline,
        "patch_map_png": classes_png(classes, full_hd=True),
        "patch_map_size": [FULL_HD, max(1, round(FULL_HD * height / width))],
        # These four add up to 1: a patch that is both weak and dry counts as weak only.
        "patch_shares": {"healthy": share(1), "weak": share(2, 4), "dry": share(3), "bare": share(5)},
        "patch_groups": patch_groups(classes),
        "pixel_size_m": round(pixel_m, 1),
        "area_mode": area_mode,
        "noun": noun,
        "farmland_share": None if farmland is None else round(float(farmland.mean()), 3),
        "farmland_note": (
            f"Only farmland is measured: {farmland.mean() * 100:.0f}% of this box is cropland on the ESA WorldCover "
            "2021 map; towns, trees, water and grassland are left out (shown clear on the map)."
            if farmland is not None
            else None
        ),
        "notes": notes,
        "limitations": LIMITATIONS,
        "quota_limited": quota_hit,
    }
