"""Night-lights economy view from NASA Black Marble (VIIRS day/night band).

Data: NASA Black Marble Collection 2 from the LAADS DAAC archive
  * VNP46A4 - yearly composite, 15 arc-second (~460 m) grid
  * VNP46A3 - monthly composite, same grid
Both are moonlight- and atmosphere-corrected, cloud-masked and snow-free radiance
("AllAngle_Composite_Snow_Free", nW/cm^2/sr). NASA data are free and open; downloads
need a free NASA Earthdata token (NASA_EARTHDATA_TOKEN). Without one, a clearly
labelled offline sample is shown. This module never calls Copernicus.

Files are 10 x 10 degree tiles (h00-h35 from 180 W, v00-v17 from 90 N), 2400 x 2400 pixels.
Downloaded tiles are cached on disk and the small cut-out for each area is cached too.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import logging
import math
import os
import threading
from datetime import date
from pathlib import Path
from typing import Callable, Optional

import httpx
import numpy as np
from fastapi import APIRouter, HTTPException
from fastapi.concurrency import run_in_threadpool
from PIL import Image
from pydantic import BaseModel, Field, field_validator

from .config import get_settings

log = logging.getLogger(__name__)

LAADS = "https://ladsweb.modaps.eosdis.nasa.gov/archive/allData/5200"
ANNUAL, MONTHLY = "VNP46A4", "VNP46A3"
FIRST_YEAR = 2012
PIXELS_PER_DEGREE = 240  # 15 arc-seconds
TILE_DEGREES = 10
TILE_PIXELS = TILE_DEGREES * PIXELS_PER_DEGREE
RADIANCE = "AllAngle_Composite_Snow_Free"
QUALITY = "AllAngle_Composite_Snow_Free_Quality"
UNIT = "nW/cm²/sr"
MAX_SPAN_DEGREES = 2.0
MAX_YEARS = 14
# A month/year counts as a possible blackout when the area's average brightness falls
# this far below the median of the periods just before it.
BLACKOUT_DROP = 0.30
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
CAVEATS = [
    "Brightness is light seen from space at about 1:30 am, not money: it tracks electrification, "
    "population and activity, but it is not GDP and should not be read as income.",
    "NASA's Black Marble product already removes moonlight, clouds, stray light and the atmosphere, "
    "and these values use the snow-free composite. Some cloudy months still have gaps (shown as fewer valid pixels).",
    "Each pixel is about 460 m wide, so single streets or small villages blur together.",
    "Bright sources that are not economic (gas flares, fires, fishing boats, festivals) can raise the numbers.",
    "LED street lights look dimmer to this sensor than old orange lamps, so a switch to LEDs can look like a small drop.",
]


class NightLightsError(RuntimeError):
    """A plain-English problem that can be shown to the user."""

    def __init__(self, message: str, status: int = 502):
        super().__init__(message)
        self.status = status


# ---------------------------------------------------------------- tiles and periods


def tiles_for(bbox: tuple[float, float, float, float]) -> list[tuple[int, int]]:
    """Black Marble tile numbers (h, v) that cover a west/south/east/north box."""
    west, south, east, north = bbox
    eps = 1e-9
    h0, h1 = int((west + 180) // TILE_DEGREES), int((east - eps + 180) // TILE_DEGREES)
    v0, v1 = int((90 - north) // TILE_DEGREES), int((90 - south - eps) // TILE_DEGREES)
    return [(h, v) for v in range(max(v0, 0), min(v1, 17) + 1) for h in range(max(h0, 0), min(h1, 35) + 1)]


def grid_window(bbox) -> tuple[int, int, int, int]:
    """Global pixel rows/cols (row0, row1, col0, col1) of the box on the 15" grid."""
    west, south, east, north = bbox
    col0 = int(math.floor((west + 180) * PIXELS_PER_DEGREE))
    col1 = int(math.ceil((east + 180) * PIXELS_PER_DEGREE))
    row0 = int(math.floor((90 - north) * PIXELS_PER_DEGREE))
    row1 = int(math.ceil((90 - south) * PIXELS_PER_DEGREE))
    return row0, max(row1, row0 + 1), col0, max(col1, col0 + 1)


def period_label(period: tuple[int, int | None]) -> str:
    year, month = period
    return str(year) if month is None else f"{MONTHS[month - 1]} {year}"


def _directory(product: str, period: tuple[int, int | None]) -> str:
    year, month = period
    if month is None:
        return f"{LAADS}/{product}/{year}/001"
    doy = (date(year, month, 1) - date(year, 1, 1)).days + 1
    return f"{LAADS}/{product}/{year}/{doy:03d}"


# ---------------------------------------------------------------- reading HDF5


def _find(h5, name: str):
    found = []

    def visit(path, obj):
        if path.split("/")[-1] == name and hasattr(obj, "shape"):
            found.append(obj)

    h5.visititems(visit)
    if not found:
        raise NightLightsError(f"The NASA file has no {name} layer.")
    return found[0]


def _attr(dataset, key, default):
    value = dataset.attrs.get(key, default)
    if isinstance(value, np.ndarray):
        value = value.ravel()[0] if value.size else default
    if isinstance(value, bytes):
        value = float(value.decode())
    return value


def read_tile_window(path: Path, rows: slice, cols: slice) -> np.ndarray:
    """Radiance (nW/cm^2/sr) for part of one tile; NaN where there is no valid value."""
    import h5py

    with h5py.File(path, "r") as h5:
        data = _find(h5, RADIANCE)
        raw = data[rows, cols].astype("float64")
        fill = float(_attr(data, "_FillValue", 65535))
        scale = float(_attr(data, "scale_factor", 0.1))
        offset = float(_attr(data, "add_offset", 0.0))
        bad = raw == fill
        try:
            quality = _find(h5, QUALITY)[rows, cols]
            bad |= quality == 255  # 255 = no retrieval
        except NightLightsError:
            pass
    values = raw * scale + offset
    values[bad] = np.nan
    return values


# ---------------------------------------------------------------- NASA download + cache


class BlackMarbleSource:
    """Downloads and caches Black Marble tiles from LAADS DAAC (needs a free Earthdata token)."""

    kind = "nasa"

    def __init__(
        self, token: str, cache_dir: Path, cache_gb: float = 4.0, client: httpx.Client | None = None
    ):
        self.token = token
        self.cache_dir = cache_dir
        self.cache_gb = cache_gb
        self.client = client or httpx.Client(timeout=httpx.Timeout(60, read=300), follow_redirects=True)
        self._lock = threading.Lock()

    def _listing(self, product: str, period) -> list[str]:
        cache = self.cache_dir / "listings" / f"{product}-{period[0]}-{period[1] or 0}.json"
        if cache.exists():
            return json.loads(cache.read_text())
        try:
            response = self.client.get(_directory(product, period) + ".json")
        except httpx.HTTPError as exc:
            raise NightLightsError(
                "NASA's LAADS archive could not be reached. Check the internet and retry."
            ) from exc
        if response.status_code == 404:
            return []
        if response.status_code >= 400:
            raise NightLightsError(
                f"NASA's LAADS archive answered with error {response.status_code}. Try again later."
            )
        names = [
            item.get("name", "")
            for item in response.json().get("content", [])
            if item.get("name", "").endswith(".h5")
        ]
        cache.parent.mkdir(parents=True, exist_ok=True)
        # Past periods do not change; keep the file list forever.
        cache.write_text(json.dumps(names))
        return names

    def _download(self, product: str, period, name: str) -> Path:
        target = self.cache_dir / "tiles" / name
        if target.exists():
            os.utime(target)
            return target
        target.parent.mkdir(parents=True, exist_ok=True)
        partial = target.with_suffix(".part")
        url = f"{_directory(product, period)}/{name}"
        try:
            with self.client.stream(
                "GET", url, headers={"Authorization": f"Bearer {self.token}"}
            ) as response:
                if response.status_code in (401, 403):
                    raise NightLightsError(
                        "NASA refused the Earthdata token (it may be wrong or expired). "
                        "Make a new one at urs.earthdata.nasa.gov and update NASA_EARTHDATA_TOKEN.",
                        status=401,
                    )
                if response.status_code >= 400:
                    raise NightLightsError(
                        f"NASA download failed with error {response.status_code}. Try again later."
                    )
                if "text/html" in response.headers.get("content-type", ""):
                    raise NightLightsError(
                        "NASA sent a sign-in page instead of data: the Earthdata token is missing or expired.",
                        status=401,
                    )
                with partial.open("wb") as out:
                    for chunk in response.iter_bytes(1 << 20):
                        out.write(chunk)
        except httpx.HTTPError as exc:
            partial.unlink(missing_ok=True)
            raise NightLightsError(
                "The NASA download was interrupted. Check the internet and retry."
            ) from exc
        partial.replace(target)
        self._trim()
        return target

    def _trim(self) -> None:
        tiles = sorted((self.cache_dir / "tiles").glob("*.h5"), key=lambda p: p.stat().st_atime)
        limit = self.cache_gb * 1024**3
        total = sum(p.stat().st_size for p in tiles)
        while tiles and total > limit and len(tiles) > 4:
            oldest = tiles.pop(0)
            total -= oldest.stat().st_size
            oldest.unlink(missing_ok=True)

    def grid(self, product: str, period, bbox) -> Optional[np.ndarray]:
        """Radiance cut-out for the box, or None when NASA has no file for this period yet."""
        key = hashlib.sha256(json.dumps([product, period, [round(v, 4) for v in bbox]]).encode()).hexdigest()[
            :24
        ]
        cached = self.cache_dir / "areas" / f"{key}.npy"
        if cached.exists():
            return np.load(cached)
        with self._lock:
            names = self._listing(product, period)
            if not names:
                return None
            row0, row1, col0, col1 = grid_window(bbox)
            out = np.full((row1 - row0, col1 - col0), np.nan)
            for h, v in tiles_for(bbox):
                match = [n for n in names if f".h{h:02d}v{v:02d}." in n]
                if not match:
                    continue  # ocean-only tiles are not produced
                tile_row0, tile_col0 = v * TILE_PIXELS, h * TILE_PIXELS
                r0, r1 = max(row0, tile_row0), min(row1, tile_row0 + TILE_PIXELS)
                c0, c1 = max(col0, tile_col0), min(col1, tile_col0 + TILE_PIXELS)
                if r0 >= r1 or c0 >= c1:
                    continue
                path = self._download(product, period, match[0])
                out[r0 - row0 : r1 - row0, c0 - col0 : c1 - col0] = read_tile_window(
                    path, slice(r0 - tile_row0, r1 - tile_row0), slice(c0 - tile_col0, c1 - tile_col0)
                )
            cached.parent.mkdir(parents=True, exist_ok=True)
            np.save(cached, out)
            return out


class SampleSource:
    """Offline sample: made-up but realistic-looking lights, clearly labelled as not real."""

    kind = "sample"

    def grid(self, product: str, period, bbox) -> Optional[np.ndarray]:
        row0, row1, col0, col1 = grid_window(bbox)
        h, w = min(row1 - row0, 480), min(col1 - col0, 480)
        seed = int(hashlib.sha256(json.dumps([round(v, 3) for v in bbox]).encode()).hexdigest()[:8], 16)
        rng = np.random.default_rng(seed)
        yy, xx = np.mgrid[0:h, 0:w] / max(h, w, 1)
        year, month = period
        growth = 1.04 ** (year - FIRST_YEAR)
        img = np.zeros((h, w))
        for i in range(5):
            cy, cx, size, peak = (
                rng.uniform(0.2, 0.8),
                rng.uniform(0.2, 0.8),
                rng.uniform(0.05, 0.18),
                rng.uniform(20, 80),
            )
            spread = 1 + (0.03 * (year - FIRST_YEAR) if i == 0 else 0)  # the main town spreads
            img += peak * np.exp(-((yy - cy) ** 2 + (xx - cx) ** 2) / (2 * (size * spread) ** 2))
        img = img * growth + 0.3
        if month is not None:
            img *= 1 + 0.05 * math.cos((month - 12) / 12 * 2 * math.pi)
            if (year, month) == (2023, 6):
                img *= 0.45  # a sample blackout so the detector has something to show
        noise = np.random.default_rng(seed + year * 13 + (month or 0)).normal(1, 0.03, img.shape)
        return np.clip(img * noise, 0, None)


def get_source(settings=None):
    settings = settings or get_settings()
    token = settings.nasa_earthdata_token.get_secret_value() if settings.nasa_earthdata_token else ""
    if settings.nightlights_sample or not token.strip():
        return SampleSource()
    cache = Path(__file__).resolve().parents[1] / "data" / "cache" / "nightlights"
    return BlackMarbleSource(token.strip(), cache, settings.nightlights_cache_gb)


# ---------------------------------------------------------------- analysis


def stats(grid: np.ndarray) -> dict:
    valid = np.isfinite(grid)
    if not valid.any():
        return {"mean": None, "sum": None, "valid_fraction": 0.0}
    return {
        "mean": round(float(np.nanmean(grid)), 3),
        "sum": round(float(np.nansum(grid)), 1),
        "valid_fraction": round(float(valid.mean()), 3),
    }


def pct_change(first: float | None, last: float | None) -> float | None:
    if first is None or last is None or first <= 0:
        return None
    return round((last - first) / first * 100, 1)


def _direction(row: int, col: int, n: int) -> str:
    vertical = ["north", "", "south"][0 if row < n / 3 else 2 if row >= 2 * n / 3 else 1]
    horizontal = ["west", "", "east"][0 if col < n / 3 else 2 if col >= 2 * n / 3 else 1]
    if not vertical and not horizontal:
        return "centre"
    return f"{vertical}-{horizontal}".strip("-")


def sub_areas(grid: np.ndarray, bbox, n: int = 4) -> list[dict]:
    """Split the box into n x n parts with their mean brightness and position."""
    west, south, east, north = bbox
    h, w = grid.shape
    out = []
    for r in range(n):
        for c in range(n):
            part = grid[r * h // n : (r + 1) * h // n, c * w // n : (c + 1) * w // n]
            if not part.size or not np.isfinite(part).any():
                continue
            lon = west + (c + 0.5) * (east - west) / n
            lat = north - (r + 0.5) * (north - south) / n
            out.append(
                {
                    "name": f"{_direction(r, c, n)} part",
                    "row": r,
                    "col": c,
                    "centre": [round(lat, 4), round(lon, 4)],
                    "mean": round(float(np.nanmean(part)), 3),
                }
            )
    return out


def find_blackouts(series: list[dict], window: int = 3, drop: float = BLACKOUT_DROP) -> list[dict]:
    """Periods whose brightness fell at least `drop` below the median of the previous `window` periods."""
    found = []
    for i, item in enumerate(series):
        before = [s["mean"] for s in series[max(0, i - window) : i] if s.get("mean")]
        if len(before) < 2 or not item.get("mean"):
            continue
        baseline = float(np.median(before))
        if baseline > 0 and item["mean"] <= baseline * (1 - drop):
            recovered = next(
                (s["period"] for s in series[i + 1 :] if s.get("mean") and s["mean"] >= baseline * 0.9), None
            )
            found.append(
                {
                    "period": item["period"],
                    "drop_pct": round((item["mean"] - baseline) / baseline * 100, 1),
                    "baseline": round(baseline, 3),
                    "value": item["mean"],
                    "recovered_by": recovered,
                }
            )
    return found


def radiance_png(grid: np.ndarray, vmax: float | None = None, size: int = 480) -> str:
    """Night-lights map as a base64 PNG: black (dark) to yellow-white (bright), log scale."""
    values = np.nan_to_num(grid, nan=0.0)
    vmax = vmax or max(float(np.nanpercentile(values, 99.5)), 1.0)
    t = np.clip(np.log1p(values) / math.log1p(vmax), 0, 1)
    stops = np.array([[5, 8, 25], [40, 30, 110], [200, 70, 60], [250, 180, 40], [255, 250, 220]], float)
    pos = t * (len(stops) - 1)
    lo = np.floor(pos).astype(int).clip(0, len(stops) - 2)
    frac = (pos - lo)[..., None]
    rgb = stops[lo] * (1 - frac) + stops[lo + 1] * frac
    rgb[~np.isfinite(grid)] = [70, 70, 70]
    img = Image.fromarray(rgb.astype("uint8"))
    scale = size / max(img.size)
    if scale > 1:
        img = img.resize((round(img.width * scale), round(img.height * scale)), Image.NEAREST)
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return base64.b64encode(buf.getvalue()).decode()


def summary_text(
    place: str, series: list[dict], change: float | None, brightest, darkest, blackouts, sample: bool
) -> str:
    valid = [s for s in series if s.get("mean") is not None]
    if not valid:
        return "No usable night-light values were found for this area and period."
    first, last = valid[0], valid[-1]
    who = place or "This area"
    parts = []
    if sample:
        parts.append(
            "SAMPLE DATA (not real measurements): add a free NASA Earthdata token to see real lights."
        )
    if change is None:
        parts.append(f"{who} averaged {last['mean']} {UNIT} in {last['period']}.")
    else:
        trend = "brighter" if change > 5 else "dimmer" if change < -5 else "about as bright"
        parts.append(
            f"{who} was {trend} at night in {last['period']} than in {first['period']} "
            f"({change:+.1f}%, from {first['mean']} to {last['mean']} {UNIT})."
        )
    if brightest:
        parts.append(
            f"The brightest part is the {brightest[0]['name']}; the darkest is the {darkest[0]['name']}."
        )
    if blackouts:
        b = blackouts[0]
        tail = (
            f" and recovered by {b['recovered_by']}"
            if b["recovered_by"]
            else " and had not recovered in this data"
        )
        parts.append(
            f"A sudden drop of {abs(b['drop_pct']):.0f}% appears in {b['period']}{tail} - a possible blackout."
        )
    else:
        parts.append("No sudden drop (possible blackout) was found.")
    parts.append("Night lights show activity and electricity use, not GDP.")
    return " ".join(parts)


def analyse(
    bbox,
    start_year: int,
    end_year: int,
    monthly_year: int | None = None,
    place: str = "",
    source=None,
    progress: Callable[[str], None] | None = None,
) -> dict:
    """Full night-lights report for one box."""
    source = source or get_source()
    series, grids, missing = [], {}, []
    for year in range(start_year, end_year + 1):
        grid = source.grid(ANNUAL, (year, None), bbox)
        if grid is None:
            missing.append(str(year))
            continue
        grids[year] = grid
        series.append({"period": str(year), **stats(grid)})
    if not grids:
        raise NightLightsError(
            "NASA has no yearly night-light file for these years yet. Pick earlier years (the newest year "
            "usually appears a few months after it ends).",
            status=404,
        )
    monthly = []
    if monthly_year:
        for month in range(1, 13):
            grid = source.grid(MONTHLY, (monthly_year, month), bbox)
            if grid is not None:
                monthly.append({"period": period_label((monthly_year, month)), **stats(grid)})
    years = sorted(grids)
    first_grid, last_grid = grids[years[0]], grids[years[-1]]
    first_mean = series[0]["mean"]
    last_mean = series[-1]["mean"]
    change = pct_change(first_mean, last_mean)
    parts = sub_areas(last_grid, bbox)
    first_parts = {(p["row"], p["col"]): p["mean"] for p in sub_areas(first_grid, bbox)}
    for p in parts:
        p["change_pct"] = pct_change(first_parts.get((p["row"], p["col"])), p["mean"])
    ranked = sorted(parts, key=lambda p: p["mean"], reverse=True)
    brightest, darkest = ranked[:3], ranked[::-1][:3]
    blackouts = find_blackouts(monthly) + find_blackouts(series, window=2)
    vmax = max(float(np.nanpercentile(np.nan_to_num(g), 99.5)) for g in (first_grid, last_grid))
    sample = getattr(source, "kind", "") == "sample"
    return {
        "source": source.kind,
        "sample": sample,
        "product": "NASA Black Marble VNP46A4 (yearly) / VNP46A3 (monthly), Collection 2",
        "layer": RADIANCE,
        "unit": UNIT,
        "bbox": list(bbox),
        "series": series,
        "monthly": monthly,
        "missing_periods": missing,
        "change_pct": change,
        "sub_areas": parts,
        "brightest": brightest,
        "darkest": darkest,
        "blackouts": blackouts,
        "maps": {
            "first": {"period": str(years[0]), "png": radiance_png(first_grid, vmax)},
            "last": {"period": str(years[-1]), "png": radiance_png(last_grid, vmax)},
        },
        "summary": summary_text(place, series, change, brightest, darkest, blackouts, sample),
        "caveats": CAVEATS,
        "free_map": FREE_MAP,
        "credit": "Night lights: NASA Black Marble (VNP46), LAADS DAAC, NASA Earth Science Data (free and open).",
    }


def change_between(bbox, year_a: int, year_b: int, source=None) -> dict:
    """Night-light change between two years (used by the city report card)."""
    source = source or get_source()
    out = {"source": getattr(source, "kind", ""), "year_a": year_a, "year_b": year_b, "change_pct": None}
    if min(year_a, year_b) < FIRST_YEAR:
        out["note"] = f"Night-light records (VIIRS) start in {FIRST_YEAR}."
        return out
    a, b = source.grid(ANNUAL, (year_a, None), bbox), source.grid(ANNUAL, (year_b, None), bbox)
    if a is None or b is None:
        out["note"] = "NASA has no yearly night-light file for one of these years yet."
        return out
    out.update(mean_a=stats(a)["mean"], mean_b=stats(b)["mean"])
    out["change_pct"] = pct_change(out["mean_a"], out["mean_b"])
    return out


# ---------------------------------------------------------------- API


def latest_year() -> int:
    return date.today().year - 1


class NightLightsRequest(BaseModel):
    bbox: list[float] = Field(min_length=4, max_length=4)
    place: str = Field(default="", max_length=200)
    start_year: int = Field(default=FIRST_YEAR, ge=FIRST_YEAR)
    end_year: int = Field(default_factory=latest_year)
    monthly_year: Optional[int] = Field(default=None, ge=FIRST_YEAR)

    @field_validator("bbox")
    @classmethod
    def valid_box(cls, value: list[float]) -> list[float]:
        west, south, east, north = value
        if not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
            raise ValueError("The area must be west, south, east, north in degrees.")
        if east - west > MAX_SPAN_DEGREES or north - south > MAX_SPAN_DEGREES:
            raise ValueError(
                f"Pick an area smaller than {MAX_SPAN_DEGREES:g}° on each side for night lights."
            )
        return value


# Free real night-lights picture with no key: NASA GIBS map tiles of the Black Marble composite.
# It is a picture (colours), not measured radiance, so the numbers still need the Earthdata token.
GIBS_BLACK_MARBLE = (
    "https://gibs.earthdata.nasa.gov/wmts/epsg3857/best/VIIRS_Black_Marble/default/"
    "{year}-01-01/GoogleMapsCompatible_Level8/{z}/{y}/{x}.png"
)
FREE_MAP = {
    "template": GIBS_BLACK_MARBLE,
    "years": [2012, 2016],
    "max_native_zoom": 8,
    "credit": "Night-lights picture: NASA Black Marble via NASA GIBS (free, no key)",
}

router = APIRouter()


@router.get("/api/nightlights/status")
async def nightlights_status():
    settings = get_settings()
    has_token = bool(
        settings.nasa_earthdata_token and settings.nasa_earthdata_token.get_secret_value().strip()
    )
    return {
        "token_configured": has_token,
        "sample": settings.nightlights_sample or not has_token,
        "first_year": FIRST_YEAR,
        "latest_year": latest_year(),
        "free_map": FREE_MAP,
    }


@router.post("/api/nightlights/analyze")
async def nightlights_analyze(request: NightLightsRequest):
    start, end = request.start_year, min(request.end_year, latest_year())
    if start > end:
        raise HTTPException(422, "The start year must be before the end year.")
    if end - start + 1 > MAX_YEARS:
        raise HTTPException(422, f"Pick at most {MAX_YEARS} years.")
    if request.monthly_year and request.monthly_year > latest_year() + 1:
        raise HTTPException(422, "Monthly data is only available for past months.")
    try:
        return await run_in_threadpool(
            analyse, tuple(request.bbox), start, end, request.monthly_year, request.place.strip()
        )
    except NightLightsError as exc:
        raise HTTPException(exc.status, str(exc)) from exc
