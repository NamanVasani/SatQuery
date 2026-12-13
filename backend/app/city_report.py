"""City growth report card: greenery, built-up, water, summer heat and night lights for two years.

Data (none of it uses the Copernicus quota):
  * Landsat Collection 2 Level-2 (USGS, public domain) read from Microsoft Planetary
    Computer's free public archive (no account; an anonymous read token is fetched
    automatically). Surface reflectance gives greenery / built-up / water, and the
    Level-2 surface-temperature band gives summer land-surface heat.
  * Night lights from NASA Black Marble (see nightlights.py).

Only a small, downsampled window of each scene is read (cloud-optimised GeoTIFFs), and
each (area, year) result is cached on disk, so repeat reports make no network calls.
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
from concurrent.futures import ThreadPoolExecutor
from collections import deque
from datetime import date, timedelta
from pathlib import Path
from typing import ClassVar, Optional

import httpx
import numpy as np
from fastapi import APIRouter, HTTPException, Response
from fastapi.concurrency import run_in_threadpool
from PIL import Image
from pydantic import Field, field_validator

from .box_limits import too_big
from . import nightlights
from .country_check import CountryChecked

log = logging.getLogger(__name__)

STAC = "https://planetarycomputer.microsoft.com/api/stac/v1/search"
SAS = "https://planetarycomputer.microsoft.com/api/sas/v1/token/landsat-c2-l2"
CACHE = Path(__file__).resolve().parents[1] / "data" / "cache" / "city_report"
MAX_PIXELS = 400  # longest side of the analysed grid (30 m pixels are averaged to fit)
MAX_SPAN_DEGREES = 0.6  # a city, not a region (about 65 km)
FIRST_YEAR = 1985
# Spectral thresholds (documented in docs/CITY_REPORT.md).
GREEN_NDVI = 0.4  # Landsat surface-reflectance NDVI of dry scrub is often 0.3
WATER_MNDWI = 0.0
BUILT_NDBI = 0.0
BUILT_MAX_NDVI = 0.2

SCORE_FORMULA = (
    "score = 50 + 2 x (greenery change, % points) + 1.5 x (water change, % points) "
    "- 0.5 x (built-up change, % points) - 4 x (summer heat change, °C, limited to ±5) "
    "+ 0.1 x (night-light change, %, limited to ±100), then kept between 0 and 100. "
    "50 means 'about the same'; above 50 the city got greener, cooler or wetter; below 50 it lost "
    "greenery or water, or got hotter. A missing metric counts as no change."
)


class CityReportError(RuntimeError):
    def __init__(self, message: str, status: int = 502):
        super().__init__(message)
        self.status = status


# ---------------------------------------------------------------- Landsat access


def summer_window(lat: float, year: int) -> tuple[str, str, str]:
    """Hottest, mostly dry months for land-surface heat, by hemisphere and latitude."""
    if 0 <= lat < 23.5:
        return f"{year}-03-01", f"{year}-05-31", "March-May (pre-monsoon heat)"
    if lat >= 23.5:
        return f"{year}-05-01", f"{year}-08-31", "May-August"
    if lat > -23.5:
        return f"{year}-09-01", f"{year}-11-30", "September-November"
    return f"{year - 1}-12-01", f"{year}-02-28", "December-February"

# The short, plain version shown on the page and in the PDF (the exact formula stays in score_formula).
SCORE_EXPLAINED = (
    "How the score works: 50 means the city stayed about the same. More greenery, more water or a cooler "
    "summer push the score up; losing greenery or water, a hotter summer or a lot of new building push it "
    "down. Night lights count a little. The score always stays between 0 and 100."
)


def satellite_label(platform: str) -> str:
    """'landsat-8' -> 'satellite picture (Landsat 8)'; plain words for the page and the PDF."""
    name = (platform or "").replace("-", " ").replace("_", " ").strip()
    return f"satellite picture ({name.title()})" if name else "satellite picture"


def platforms(year: int) -> list[str]:
    if year >= 2013:
        return ["landsat-8", "landsat-9"]
    if year >= 2003:
        return ["landsat-5", "landsat-7"]  # Landsat 7 has striping gaps after 2003; masked as no-data
    return ["landsat-5"]


class LandsatSource:
    """Reads Landsat Collection 2 Level-2 windows from Microsoft Planetary Computer."""

    kind = "landsat"

    def __init__(self, client: httpx.Client | None = None):
        self.client = client or httpx.Client(timeout=60, follow_redirects=True)
        self._token: tuple[str, float] | None = None
        self._lock = threading.Lock()

    def _sas(self) -> str:
        if self._token and self._token[1] > time.time() + 300:
            return self._token[0]
        response = self.client.get(SAS)
        response.raise_for_status()
        token = response.json()["token"]
        self._token = (token, time.time() + 45 * 60)
        return token

    def search(self, bbox, year: int, around: int | None = None) -> list[dict]:
        """Least-cloudy scenes in that year's summer, or within about a month of `around` (a month number)."""
        lat = (bbox[1] + bbox[3]) / 2
        start, end, _ = summer_window(lat, year)
        if around:
            start = (date(year, around, 15) - timedelta(days=40)).isoformat()
            end = (date(year, around, 15) + timedelta(days=40)).isoformat()
        body = {
            "collections": ["landsat-c2-l2"],
            "intersects": {
                "type": "Polygon",
                "coordinates": [
                    [
                        [bbox[0], bbox[1]],
                        [bbox[2], bbox[1]],
                        [bbox[2], bbox[3]],
                        [bbox[0], bbox[3]],
                        [bbox[0], bbox[1]],
                    ]
                ],
            },
            "datetime": f"{start}T00:00:00Z/{end}T23:59:59Z",
            "query": {"eo:cloud_cover": {"lt": 30}, "platform": {"in": platforms(year)}},
            "sortby": [{"field": "eo:cloud_cover", "direction": "asc"}],
            "limit": 10,
        }
        response = self.client.post(STAC, json=body)
        response.raise_for_status()
        return response.json().get("features", [])

    def read(self, item: dict, bbox) -> dict[str, np.ndarray]:
        import rasterio
        from rasterio.enums import Resampling
        from rasterio.warp import transform_bounds
        from rasterio.windows import Window, from_bounds

        token = self._sas()
        assets = item["assets"]
        thermal = "lwir11" if "lwir11" in assets else "lwir"
        bands = {
            "red": "red",
            "green": "green",
            "blue": "blue",
            "nir": "nir08",
            "swir": "swir16",
            "qa": "qa_pixel",
        }
        if thermal in assets:
            bands["thermal"] = thermal
        env = {
            "GDAL_DISABLE_READDIR_ON_OPEN": "EMPTY_DIR",
            "GDAL_HTTP_MAX_RETRY": "3",
            "GDAL_HTTP_RETRY_DELAY": "2",
            "GDAL_HTTP_TIMEOUT": "60",
        }

        def one(key: str, shape=None):
            href = assets[bands[key]]["href"]
            href = f"{href}{'&' if '?' in href else '?'}{token}"
            with rasterio.Env(**env), rasterio.open(href) as src:
                bounds = transform_bounds("EPSG:4326", src.crs, *bbox, densify_pts=21)
                full = Window(0, 0, src.width, src.height)
                window = from_bounds(*bounds, transform=src.transform).round_offsets().round_lengths()
                window = window.intersection(full)
                if shape is None:
                    scale = max(max(window.width, window.height) / MAX_PIXELS, 1)
                    shape = (max(1, round(window.height / scale)), max(1, round(window.width / scale)))
                resampling = Resampling.nearest if key == "qa" else Resampling.average
                return src.read(1, window=window, out_shape=shape, resampling=resampling)

        # All Landsat bands share one 30 m grid: read QA first for the shape, then the rest in parallel.
        out: dict[str, np.ndarray] = {"qa": one("qa")}
        with ThreadPoolExecutor(max_workers=6) as pool:
            futures = {key: pool.submit(one, key, out["qa"].shape) for key in bands if key != "qa"}
            out.update({key: future.result() for key, future in futures.items()})
        return out


def _cache_key(bbox, year: int, prefer_month: int | None = None) -> str:
    return hashlib.sha256(json.dumps([[round(v, 4) for v in bbox], year, prefer_month]).encode()).hexdigest()[
        :24
    ]


def season_gap(date_a: str, date_b: str) -> int | None:
    """Days between two dates' positions in the year (ignoring the year)."""
    try:
        a, b = date.fromisoformat(date_a).timetuple().tm_yday, date.fromisoformat(date_b).timetuple().tm_yday
    except (TypeError, ValueError):
        return None
    return min(abs(a - b), 365 - abs(a - b))


def _month(item: dict) -> int:
    try:
        return int(str(item.get("properties", {}).get("datetime", ""))[5:7])
    except ValueError:
        return 0


def fetch_year(bbox, year: int, source=None, prefer_month: int | None = None) -> dict:
    """Clear-sky Landsat layers for one summer, from cache when possible.

    prefer_month: pick the scene closest to this month (so both years compare the same season).
    """
    key = _cache_key(bbox, year, prefer_month)
    npz, meta_path = CACHE / f"{key}.npz", CACHE / f"{key}.json"
    if npz.exists() and meta_path.exists():
        with np.load(npz) as data:
            cached = {"meta": json.loads(meta_path.read_text()), **{k: data[k] for k in data.files}}
        if usable_share(cached) >= MIN_USABLE_SHARE:
            return cached
        log.warning("Ignoring cached Landsat scene %s: mostly black or no-data", cached["meta"].get("scene"))
    source = source or LandsatSource()
    try:
        items = source.search(bbox, year, around=prefer_month) if prefer_month else []
        if prefer_month:
            items = sorted(items, key=lambda item: abs(_month(item) - prefer_month))
        # The whole summer is the fallback when the same-month scenes are cloudy, black or missing.
        seen = {item.get("id") for item in items}
        items += [item for item in source.search(bbox, year) if item.get("id") not in seen or item.get("id") is None]
    except httpx.HTTPError as exc:
        raise CityReportError(
            "The free Landsat archive (Microsoft Planetary Computer) could not be reached. Retry later."
        ) from exc
    if not items:
        raise CityReportError(
            f"No clear Landsat picture of this area was found for summer {year}. Try a year or two earlier or later.",
            status=404,
        )
    last_error = None
    best = None  # (clear share, item, layers)
    for item in items[:5]:
        try:
            layers = source.read(item, bbox)
        except Exception as exc:  # noqa: BLE001 - try the next scene, then report plainly
            last_error = exc
            log.warning("Landsat read failed for %s: %s", item.get("id"), type(exc).__name__)
            continue
        share = usable_share(layers)  # black/no-data pixels count as unusable, not as "clear"
        if best is None or share > best[0]:
            best = (share, item, layers)
        if share >= 0.9:
            break  # clear enough; no need to read more scenes
    if best is not None and best[0] >= MIN_USABLE_SHARE:
        share, item, layers = best
        props = item.get("properties", {})
        meta = {
            "scene": item.get("id", ""),
            "date": str(props.get("datetime", ""))[:10],
            "platform": props.get("platform", ""),
            "cloud_cover": props.get("eo:cloud_cover"),
            "clear_share": round(share, 3),
            "season": summer_window((bbox[1] + bbox[3]) / 2, year)[2],
        }
        CACHE.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(npz, **layers)
        meta_path.write_text(json.dumps(meta))
        return {"meta": meta, **layers}
    if best is not None:
        last_error = None  # scenes were read but all were too cloudy
    if last_error is not None:
        raise CityReportError(
            "The Landsat images could not be read just now. Retry in a few minutes."
        ) from last_error
    raise CityReportError(
        f"Every Landsat picture of summer {year} over this city is too cloudy, black or missing data "
        f"(the best one shows real ground on only {round(best[0] * 100) if best else 0}% of the area), "
        "so it was not scored. Try a year or two earlier or later.",
        404,
    )


# ---------------------------------------------------------------- measurements


def clear_mask(qa: np.ndarray) -> np.ndarray:
    """Landsat QA_PIXEL: drop fill (bit 0), dilated cloud (1), cloud (3) and cloud shadow (4)."""
    qa = qa.astype("uint16")
    bad = (qa & (1 << 0)) | (qa & (1 << 1)) | (qa & (1 << 3)) | (qa & (1 << 4))
    return (bad == 0) & (qa != 0)


def clear_share(qa: np.ndarray) -> float:
    """Share of the city's pixels (inside the scene) that are cloud-free."""
    inside = (qa != 0) & ((qa.astype("uint16") & 1) == 0)
    return float(clear_mask(qa)[inside].mean()) if inside.any() else 0.0


MIN_USABLE_SHARE = 0.5  # at least half of the city box must be real, cloud-free ground


def usable_share(layers: dict) -> float:
    """Share of the WHOLE city box that is real, cloud-free ground.

    Unlike clear_share, fill/no-data pixels (outside the scene edge, missing stripes) and
    near-black pixels (zero or broken red/green/blue values) count against the picture, so a
    scene that is 99% black can never pass as "clear".
    """
    qa = layers["qa"]
    if not qa.size:
        return 0.0
    good = clear_mask(qa)
    for key in ("red", "green", "blue"):
        band = layers.get(key)
        if band is None:
            return 0.0
        band = resize(band, qa.shape)
        good &= band > 0
    brightest = np.maximum.reduce([reflectance(resize(layers[k], qa.shape)) for k in ("red", "green", "blue")])
    good &= brightest > 0.01  # pure black: no light at all in any visible band
    return float(good.mean())


def reflectance(dn: np.ndarray) -> np.ndarray:
    return dn.astype("float64") * 2.75e-05 - 0.2


def _ratio(a, b):
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where((a + b) != 0, (a - b) / (a + b), 0.0)


def classify(layers: dict) -> dict[str, np.ndarray]:
    """Boolean masks (green, built, water, clear) and surface temperature (°C)."""
    red, green, nir, swir = (reflectance(layers[k]) for k in ("red", "green", "nir", "swir"))
    clear = clear_mask(layers["qa"])
    ndvi, mndwi, ndbi = _ratio(nir, red), _ratio(green, swir), _ratio(swir, nir)
    water = clear & (mndwi > WATER_MNDWI) & (ndvi < GREEN_NDVI)
    green_mask = clear & (ndvi > GREEN_NDVI) & ~water
    built = clear & (ndbi > BUILT_NDBI) & (ndvi < BUILT_MAX_NDVI) & ~water
    if "thermal" in layers:
        lst = layers["thermal"].astype("float64") * 0.00341802 + 149.0 - 273.15
        lst = np.where(clear & (layers["thermal"] > 0), lst, np.nan)
    else:
        lst = np.full(red.shape, np.nan)
    return {"green": green_mask, "built": built, "water": water, "clear": clear, "lst": lst}


def resize(arr: np.ndarray, shape: tuple[int, int]) -> np.ndarray:
    if arr.shape == shape:
        return arr
    rows = (np.arange(shape[0]) * arr.shape[0] / shape[0]).astype(int)
    cols = (np.arange(shape[1]) * arr.shape[1] / shape[1]).astype(int)
    return arr[rows][:, cols]


def percentages(masks: dict) -> dict:
    clear = masks["clear"]
    n = max(int(clear.sum()), 1)
    lst = masks["lst"]
    return {
        "greenery_pct": round(float(masks["green"].sum() / n * 100), 1),
        "built_pct": round(float(masks["built"].sum() / n * 100), 1),
        "water_pct": round(float(masks["water"].sum() / n * 100), 1),
        "summer_heat_c": round(float(np.nanmean(lst)), 1) if np.isfinite(lst).any() else None,
        "clear_pct": round(float(clear.mean() * 100), 1),
    }


FULL_HD = 1920


def true_colour_png(layers: dict, size: int = FULL_HD) -> str:
    rgb = np.dstack([reflectance(layers[k]) for k in ("red", "green", "blue")])
    rgb = np.clip(rgb / 0.3, 0, 1) ** (1 / 1.4)  # fixed stretch so both years look comparable
    img = Image.fromarray((rgb * 255).astype("uint8"))
    img = img.resize((size, size), Image.BILINEAR)  # every output picture is a Full HD square
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return base64.b64encode(buf.getvalue()).decode()


def label_regions(mask: np.ndarray) -> tuple[np.ndarray, int]:
    """4-connected regions of a boolean grid (small grids; no SciPy needed)."""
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


def water_bodies(water_a, water_b, clear_both, min_pixels: int = 12) -> dict:
    """Count lakes/ponds from year A that shrank by over 30%, and new ones in year B."""
    labels_a, count_a = label_regions(water_a)
    shrank = vanished = 0
    for i in range(1, count_a + 1):
        region = (labels_a == i) & clear_both
        size = int(region.sum())
        if size < min_pixels:
            continue
        kept = float((water_b & region).sum()) / size
        if kept < 0.2:
            vanished += 1
        elif kept < 0.7:
            shrank += 1
    labels_b, count_b = label_regions(water_b & ~water_a & clear_both)
    new = sum(1 for i in range(1, count_b + 1) if int((labels_b == i).sum()) >= min_pixels)
    return {"shrank": shrank, "dried_up": vanished, "new": new}


def score(diff: dict) -> int:
    """Overall score out of 100 (formula in SCORE_FORMULA)."""
    lights = diff.get("night_lights_pct")
    value = (
        50
        + 2 * (diff.get("greenery_pp") or 0)
        + 1.5 * (diff.get("water_pp") or 0)
        - 0.5 * (diff.get("built_pp") or 0)
        - 4 * max(-5.0, min(5.0, diff.get("heat_c") or 0))
        + 0.1 * max(-100.0, min(100.0, lights or 0))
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


def build_notes(
    city: str, year_a: int, year_b: int, a: dict, b: dict, masks_a, masks_b, lights: dict, dates=("", "")
) -> list[str]:
    notes = []
    clear_both = masks_a["clear"] & masks_b["clear"]
    built_gain = masks_b["built"] & ~masks_a["built"] & clear_both
    green_loss = masks_a["green"] & ~masks_b["green"] & clear_both
    d_built = b["built_pct"] - a["built_pct"]
    if d_built >= 1 and built_gain.sum() > 20:
        where = direction_of(built_gain)
        notes.append(
            f"{city} grew {'' if where == 'all around' else 'towards the '}{where}: built-up land rose {d_built:.1f} points."
        )
    elif d_built <= -1:
        notes.append(
            f"Built-up land fell {abs(d_built):.1f} points (often construction sites turning green, or a different season)."
        )
    d_green = b["greenery_pct"] - a["greenery_pct"]
    if d_green <= -1 and green_loss.sum() > 20:
        where_lost = direction_of(green_loss)
        # Bug: "mostly in the all around" when the loss is spread evenly.
        spread = "spread all around the area" if where_lost == "all around" else f"mostly in the {where_lost}"
        notes.append(f"Greenery fell {abs(d_green):.1f} points, {spread}.")
    elif d_green >= 1:
        notes.append(f"Greenery rose {d_green:.1f} points.")
    lakes = water_bodies(masks_a["water"], masks_b["water"], clear_both)
    if lakes["shrank"] or lakes["dried_up"]:
        bits = []
        if lakes["shrank"]:
            bits.append(f"{_plural(lakes['shrank'], 'lake or pond', 'lakes or ponds')} shrank")
        if lakes["dried_up"]:
            bits.append(f"{_plural(lakes['dried_up'], 'lake or pond', 'lakes or ponds')} almost disappeared")
        notes.append(" and ".join(bits) + f" between {year_a} and {year_b}.")
    if lakes["new"]:
        notes.append(
            f"{_plural(lakes['new'], 'new water body', 'new water bodies')} appeared (new lakes, reservoirs or flooded land)."
        )
    if a["summer_heat_c"] is not None and b["summer_heat_c"] is not None:
        d_heat = b["summer_heat_c"] - a["summer_heat_c"]
        notes.append(
            f"Summer ground temperature went from {a['summer_heat_c']} °C to {b['summer_heat_c']} °C ({d_heat:+.1f} °C); "
            "one clear day per year, so weather on that day matters."
        )
    gap = season_gap(*dates)
    if gap is not None and gap > 21:
        names = [date.fromisoformat(d).strftime("%d %b") for d in dates]
        notes.append(
            f"Careful: the pictures are {gap} days apart in the season ({names[0]} and {names[1]}), "
            "so heat and greenery changes are partly seasonal."
        )
    if lights.get("change_pct") is not None:
        sample = " (sample data, not real)" if lights.get("source") == "sample" else ""
        notes.append(f"Night lights changed {lights['change_pct']:+.1f}%{sample}.")
    elif lights.get("note"):
        notes.append(lights["note"])
    if not notes:
        notes.append("Little changed between the two years at this resolution.")
    return notes


def build_report(bbox, city: str, year_a: int, year_b: int, source=None, lights_source=None) -> dict:
    data_a = fetch_year(bbox, year_a, source)
    month_a = int(data_a["meta"].get("date", "0000-00")[5:7] or 0) or None
    data_b = fetch_year(bbox, year_b, source, prefer_month=month_a)
    layers = ("red", "green", "blue", "nir", "swir", "qa", "thermal")
    shape = data_b["qa"].shape
    la = {k: resize(data_a[k], shape) for k in layers if k in data_a}
    lb = {k: data_b[k] for k in layers if k in data_b}
    for year, layers_y, data_y in ((year_a, la, data_a), (year_b, lb, data_b)):
        usable = usable_share(layers_y)
        if usable < MIN_USABLE_SHARE:  # last guard: a black or empty picture is never scored
            raise CityReportError(
                f"The {year} satellite picture ({data_y['meta'].get('date', 'unknown date')}) shows real ground on "
                f"only {round(usable * 100)}% of this city (the rest is black, cloud or missing data), so no "
                "score was given. Try a year or two earlier or later.",
                status=422,
            )
    masks_a, masks_b = classify(la), classify(lb)
    a, b = percentages(masks_a), percentages(masks_b)
    try:
        lights = nightlights.change_between(bbox, year_a, year_b, lights_source)
    except nightlights.NightLightsError as exc:
        lights = {"change_pct": None, "note": "Night lights could not be read for this city right now."}

    def delta(key):
        return None if a[key] is None or b[key] is None else round(b[key] - a[key], 1)

    diff = {
        "greenery_pp": delta("greenery_pct"),
        "built_pp": delta("built_pct"),
        "water_pp": delta("water_pct"),
        "heat_c": delta("summer_heat_c"),
        "night_lights_pct": lights.get("change_pct"),
    }
    # Made-up sample night lights (no NASA token) must never move the score: count them as "no change".
    points = score({**diff, "night_lights_pct": None} if lights.get("source") == "sample" else diff)
    city = city or "This city"
    return {
        "city": city,
        "bbox": list(bbox),
        "year_a": year_a,
        "year_b": year_b,
        "metrics": {"a": a, "b": b, "change": diff},
        "night_lights": lights,
        "score": points,
        "grade": grade(points),
        "score_formula": SCORE_FORMULA,
        "score_explained": SCORE_EXPLAINED,
        "notes": build_notes(
            city,
            year_a,
            year_b,
            a,
            b,
            masks_a,
            masks_b,
            lights,
            (data_a["meta"].get("date", ""), data_b["meta"].get("date", "")),
        ),
        "scenes": {"a": data_a["meta"], "b": data_b["meta"]},
        "images": {"a": true_colour_png(la), "b": true_colour_png(lb)},
        "method": (
            "One clear summer Landsat picture per year (30 m detail). Greenery, water and built-up land are "
            "measured from the picture's colours on its cloud-free part. Summer heat is the ground temperature, not the air."
        ),
        "caveats": [
            "One satellite picture per year: a wet or dry year, or a different month, changes greenery and water.",
            "Bare soil and dry fields can look like built-up land from space; treat built-up as an estimate.",
            "Land-surface temperature is how hot the ground and roofs are, not the air temperature.",
            "Night lights are not GDP (see the Night lights page for details).",
        ],
        "credits": [
            "Landsat Collection 2 Level-2: courtesy of the U.S. Geological Survey (public domain), "
            "via Microsoft Planetary Computer.",
            "Night lights: NASA Black Marble (free and open NASA data).",
        ],
        "generated": date.today().isoformat(),
    }


# ---------------------------------------------------------------- PDF


def render_pdf(report: dict) -> bytes:
    from .report_pdf import BLUE, FONT, INK, MUTED, _heading, _Report, _setup_fonts, _text

    pdf = _Report()
    _setup_fonts(pdf)
    pdf.set_auto_page_break(True, margin=16)
    pdf.add_page()
    pdf.set_font(FONT, "B", 18)
    pdf.set_text_color(*INK)
    pdf.multi_cell(0, 9, _text(f"City growth report card: {report['city']}"), new_x="LMARGIN", new_y="NEXT")
    pdf.set_font(FONT, size=10)
    pdf.set_text_color(*MUTED)
    pdf.multi_cell(
        0,
        6,
        _text(f"{report['year_a']} compared with {report['year_b']} · generated {report['generated']}"),
        new_x="LMARGIN",
        new_y="NEXT",
    )
    pdf.ln(2)
    pdf.set_font(FONT, "B", 28)
    pdf.set_text_color(*BLUE)
    pdf.cell(0, 14, _text(f"{report['score']}/100  (grade {report['grade']})"), new_x="LMARGIN", new_y="NEXT")
    _heading(pdf, "Measurements")
    m = report["metrics"]
    rows = [
        ("Greenery", "greenery_pct", "greenery_pp", "%"),
        ("Built-up", "built_pct", "built_pp", "%"),
        ("Water", "water_pct", "water_pp", "%"),
        ("Summer ground heat", "summer_heat_c", "heat_c", " °C"),
    ]
    pdf.set_font(FONT, "B", 10)
    pdf.set_text_color(*INK)
    widths = (60, 38, 38, 44)
    for text, w in zip(("Metric", str(report["year_a"]), str(report["year_b"]), "Change"), widths):
        pdf.cell(w, 7, _text(text), border="B")
    pdf.ln()
    pdf.set_font(FONT, size=10)

    def fmt(v, unit):
        return "n/a" if v is None else f"{v}{unit}"

    for label, key, dkey, unit in rows:
        change = m["change"][dkey]
        cells = (
            label,
            fmt(m["a"][key], unit),
            fmt(m["b"][key], unit),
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
    _heading(pdf, "What changed")
    pdf.set_font(FONT, size=10)
    for note in report["notes"]:
        pdf.multi_cell(0, 6, _text(f"• {note}"), new_x="LMARGIN", new_y="NEXT")
    _heading(pdf, "Before and after", keep=100)
    y = pdf.get_y()
    for i, side in enumerate(("a", "b")):
        image = io.BytesIO(base64.b64decode(report["images"][side]))
        x = pdf.l_margin + i * 92
        pdf.image(image, x=x, y=y, w=88)
        scene = report["scenes"][side]
        pdf.set_xy(x, y + 90)
        pdf.set_font(FONT, size=8)
        pdf.cell(
            88, 5, _text(f"{report['year_' + side]}: {satellite_label(scene.get('platform', ''))} {scene.get('date', '')}")
        )
    pdf.set_xy(pdf.l_margin, y + 98)
    _heading(pdf, "How the score works")
    pdf.set_font(FONT, size=9)
    pdf.multi_cell(0, 5, _text(report.get("score_explained") or SCORE_EXPLAINED), new_x="LMARGIN", new_y="NEXT")
    _heading(pdf, "Method and caveats")
    pdf.multi_cell(0, 5, _text(report["method"]), new_x="LMARGIN", new_y="NEXT")
    for caveat in report["caveats"]:
        pdf.multi_cell(0, 5, _text(f"• {caveat}"), new_x="LMARGIN", new_y="NEXT")
    _heading(pdf, "Credits")
    for credit in report["credits"]:
        pdf.multi_cell(0, 5, _text(credit), new_x="LMARGIN", new_y="NEXT")
    return bytes(pdf.output())


# ---------------------------------------------------------------- API


def default_years() -> tuple[int, int]:
    end = date.today().year - 1
    return end - 5, end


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


def _checked(request: CityReportRequest) -> tuple[int, int]:
    a, b = sorted((request.year_a, request.year_b))
    if a == b:
        raise HTTPException(422, "Pick two different years.")
    if b > date.today().year:
        raise HTTPException(422, "The later year cannot be in the future.")
    return a, b


def _run(request: CityReportRequest, a: int, b: int) -> dict:
    global _source
    _source = _source or LandsatSource()
    return build_report(tuple(request.bbox), request.city.strip(), a, b, _source)


@router.post("/api/cityreport/build")
async def city_report_build(request: CityReportRequest):
    a, b = _checked(request)
    try:
        return await run_in_threadpool(_run, request, a, b)
    except CityReportError as exc:
        raise HTTPException(exc.status, str(exc)) from exc


@router.post("/api/cityreport/pdf", responses={200: {"content": {"application/pdf": {}}}})
async def city_report_pdf(request: CityReportRequest):
    a, b = _checked(request)
    try:
        report = await run_in_threadpool(_run, request, a, b)
    except CityReportError as exc:
        raise HTTPException(exc.status, str(exc)) from exc
    pdf = await run_in_threadpool(render_pdf, report)
    # Header values must be plain ASCII: "Surat (સુરત)" used to crash the download (500).
    name = "".join(ch if ch.isascii() and ch.isalnum() else "-" for ch in report["city"]).strip("-")[:60] or "city"
    while "--" in name:
        name = name.replace("--", "-")
    return Response(
        pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="city-report-{name}-{a}-{b}.pdf"'},
    )
