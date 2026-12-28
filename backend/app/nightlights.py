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
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path
from typing import ClassVar, Callable, Optional

import httpx
import numpy as np
from fastapi import APIRouter, HTTPException
from PIL import Image
from pydantic import BaseModel, Field, field_validator

from . import heavy_work
from .config import get_settings
from .country_check import CountryChecked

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
    "and these values use the snow-free composite. Some cloudy months still have gaps.",
    "Brightness counts only real lights: faint glow below 3 (sensor noise, airglow, leftover moonlight) is "
    "treated as dark, so empty desert, forest and farmland count as 0 and the trend follows towns and cities.",
    "Detail is about 460 m, so single streets or small villages blur together.",
    "Bright sources that are not economic (gas flares, fires, fishing boats, festivals) can raise the numbers.",
    "LED street lights look dimmer to this sensor than old orange lamps, so a switch to LEDs can look like a small drop.",
]


FREE_CAVEATS = [
    "Each year is built from a few days of NASA's daily night-light pictures. Values are rounded, and the very "
    "brightest city centres are capped, so they can look flatter than they are.",
    "Use these numbers for trends and comparisons, not exact values.",
]
SOURCE_LABELS = {
    "nasa": "Real NASA measurements (yearly)",
    "nasa_free": "Real NASA measurements (daily pictures)",
    "sample": "Sample data (not real)",
}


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
        self.client = client or httpx.Client(timeout=httpx.Timeout(60, read=120), follow_redirects=True)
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
        heavy_work.save_whole(cache, lambda file: file.write(json.dumps(names).encode()))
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
            heavy_work.save_whole(cached, lambda file: np.save(file, out))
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


# ---------------------------------------------------------------- free, no-token source

# Turning pictures into numbers takes moments but the most memory, so one year is worked on at a time
# (the slow part, the downloads, still runs side by side).
_MEASURE = threading.Lock()

GIBS_WMS = "https://gibs.earthdata.nasa.gov/wms/epsg4326/best/wms.cgi"
GIBS_LAYER = "VIIRS_SNPP_GapFilled_BRDF_Corrected_DayNightBand_Radiance"
# Days sampled per period. The layer is NASA Black Marble's daily gap-filled, moonlight- and
# BRDF-corrected radiance (VNP46A2 family). The yearly value is the per-pixel median of these days.
YEAR_SAMPLE_DAYS = [(m, 15) for m in (1, 3, 5, 7, 9, 11)]
MONTH_SAMPLE_DAYS = (5, 15, 25)
GIBS_TOP_VALUE = 38.2  # brightest colour bin of NASA's picture: anything brighter shows as 38.2
GIBS_FIRST_DAY = date(2012, 1, 19)


@lru_cache(maxsize=1)
def _grey_lookup() -> np.ndarray:
    """256-entry table: grey level of NASA's DNB picture -> radiance (middle of its colour bin)."""
    table = json.loads((Path(__file__).resolve().parent / "gibs_dnb_colormap.json").read_text())[
        "grey_to_range"
    ]
    greys = np.array([g for g, _, _ in table])
    mids = np.array([(lo + hi) / 2 for _, lo, hi in table])
    return np.interp(np.arange(256), greys, mids, left=0.0)


def decode_dnb_codes(data: bytes) -> np.ndarray:
    """One NASA GIBS DNB picture as rows x cols x (grey level, alpha) bytes: 2 bytes a square, not 8."""
    return np.asarray(Image.open(io.BytesIO(data)).convert("RGBA"))[..., [0, 3]]


def codes_to_radiance(codes: np.ndarray) -> np.ndarray:
    """Radiance (nW/cm²/sr) of decoded grey levels; NaN where NASA has no value."""
    values = _grey_lookup()[codes[..., 0]]
    values[codes[..., 1] == 0] = np.nan
    return values


def decode_dnb_png(data: bytes) -> np.ndarray:
    """Radiance (nW/cm²/sr) from one NASA GIBS DNB picture; NaN where NASA has no value."""
    return codes_to_radiance(decode_dnb_codes(data))


BLOCK_ROWS = 128  # rows worked on at a time, so a Full HD country never needs all its copies at once


def median_radiance(days: list[np.ndarray]) -> np.ndarray:
    """Per-square median of several decoded days (exactly np.nanmedian of them), a strip of rows at a time."""
    height, width = days[0].shape[:2]
    out = np.full((height, width), np.nan)
    for top in range(0, height, BLOCK_ROWS):
        strip = np.stack([codes_to_radiance(day[top : top + BLOCK_ROWS]) for day in days])
        known = np.isfinite(strip).any(axis=0)
        if known.any():
            out[top : top + BLOCK_ROWS][known] = np.nanmedian(strip[:, known], axis=0)
    return out


class GibsSource:
    """Real NASA measurements without a token: NASA Black Marble daily pictures from NASA GIBS.

    Each picture's grey level is turned back into radiance with NASA's own colour table
    (bins of 0.1 to 0.6 nW/cm²/sr; values above 38.2 are capped). A year is the per-pixel
    median of 6 days (15 Jan, Mar, May, Jul, Sep, Nov); a month uses 3 days.
    """

    kind = "nasa_free"

    def __init__(self, cache_dir: Path, client: httpx.Client | None = None, workers: int = 3):
        self.cache_dir = cache_dir
        self.client = client or httpx.Client(
            timeout=httpx.Timeout(30), headers={"User-Agent": "SatQuery-AI/0.1"}
        )
        self.workers = workers

    def _day(self, day: date, bbox, width: int, height: int) -> Optional[np.ndarray]:
        codes = self._day_codes(day, bbox, width, height)
        return None if codes is None else codes_to_radiance(codes)

    def _day_codes(self, day: date, bbox, width: int, height: int) -> Optional[np.ndarray]:
        west, south, east, north = bbox
        params = {
            "SERVICE": "WMS",
            "REQUEST": "GetMap",
            "VERSION": "1.3.0",
            "LAYERS": GIBS_LAYER,
            "CRS": "EPSG:4326",
            "BBOX": f"{south},{west},{north},{east}",
            "WIDTH": width,
            "HEIGHT": height,
            "FORMAT": "image/png",
            "TIME": day.isoformat(),
            "TRANSPARENT": "TRUE",
        }
        for attempt in range(2):
            heavy_work.check_time()
            try:
                response = self.client.get(GIBS_WMS, params=params)
            except httpx.HTTPError:
                continue
            if response.status_code == 200 and response.headers.get("content-type", "").startswith(
                "image/png"
            ):
                codes = decode_dnb_codes(response.content)
                return codes if codes[..., 1].any() else None
            if response.status_code < 500:
                return None
        return None

    def grid(self, product: str, period, bbox) -> Optional[np.ndarray]:
        row0, row1, col0, col1 = grid_window(bbox)
        snapped = (
            col0 / PIXELS_PER_DEGREE - 180,
            90 - row1 / PIXELS_PER_DEGREE,
            col1 / PIXELS_PER_DEGREE - 180,
            90 - row0 / PIXELS_PER_DEGREE,
        )
        # Same cache key as before the whole-country view, so cached areas stay valid.
        key = json.dumps(["gibs", product, period, [round(v, 4) for v in bbox]])
        return self.grid_sized(product, period, snapped, col1 - col0, row1 - row0, key)

    def grid_sized(
        self, product: str, period, bbox, width: int, height: int, cache_key: str = ""
    ) -> Optional[np.ndarray]:
        """Radiance on a width x height grid over exactly this box (coarser than native for a whole country)."""
        year, month = period
        cache_key = cache_key or json.dumps(
            ["gibs", product, period, [round(v, 4) for v in bbox], width, height]
        )
        if month is None:
            days = [date(year, m, d) for m, d in YEAR_SAMPLE_DAYS]
        else:
            days = [date(year, month, d) for d in MONTH_SAMPLE_DAYS]
        today = date.today()
        days = [d for d in days if GIBS_FIRST_DAY <= d < today - timedelta(days=3)]
        # A yearly value needs most of the year: the current year counts once 4 of its 6 days are in.
        if not days or (month is None and len(days) < 4):
            return None
        if year >= today.year:  # the running year: one cache entry per set of days used so far
            cache_key += json.dumps([d.isoformat() for d in days])
        key = hashlib.sha256(cache_key.encode()).hexdigest()[:24]
        cached = self.cache_dir / "areas" / f"{key}.npy"
        if cached.exists():
            return np.load(cached)
        from concurrent.futures import ThreadPoolExecutor

        with ThreadPoolExecutor(self.workers) as pool:
            grids = [
                g
                for g in pool.map(heavy_work.carry(lambda d: self._day_codes(d, bbox, width, height)), days)
                if g is not None
            ]
        if len(grids) < (3 if month is None else 1):
            return None
        with _MEASURE:
            out = median_radiance(grids)
        if len(grids) == len(
            days
        ):  # complete: a past period never changes; a running one is keyed by its days
            cached.parent.mkdir(parents=True, exist_ok=True)
            heavy_work.save_whole(cached, lambda file: np.save(file, out))
        return out


def get_source(settings=None):
    settings = settings or get_settings()
    token = settings.nasa_earthdata_token.get_secret_value() if settings.nasa_earthdata_token else ""
    if settings.nightlights_sample:
        return SampleSource()
    if not token.strip():
        return GibsSource(Path(__file__).resolve().parents[1] / "data" / "cache" / "nightlights_free")
    cache = Path(__file__).resolve().parents[1] / "data" / "cache" / "nightlights"
    return BlackMarbleSource(token.strip(), cache, settings.nightlights_cache_gb)


# ---------------------------------------------------------------- analysis


# Faint glow below this (nW/cm²/sr) is treated as dark: it is mostly sensor noise, airglow and leftover
# moonlight, and NASA's daily pictures changed that background level in 2023. Counting it made huge
# dark countries (Sudan, Russia) look +100-200 % brighter from one year to the next; ignoring it gives
# trends that match known events (checked: docs/MODEL_ACCURACY.md, night lights).
BACKGROUND = 3.0


def lights_only(grid: np.ndarray) -> np.ndarray:
    """The grid with faint background glow set to 0 (missing values stay missing)."""
    return np.where(np.isfinite(grid) & (grid < BACKGROUND), 0.0, grid)


def stats(grid: np.ndarray) -> dict:
    valid = np.isfinite(grid)
    if not valid.any():
        return {"mean": None, "sum": None, "valid_fraction": 0.0}
    lit = lights_only(grid)
    return {
        "mean": round(float(np.nanmean(lit)), 3),
        "sum": round(float(np.nansum(lit)), 1),
        "valid_fraction": round(float(valid.mean()), 3),
    }


def pct_change(first: float | None, last: float | None) -> float | None:
    if first is None or last is None or first <= 0:
        return None
    return round((last - first) / first * 100, 1)


ROW_NAMES = ("Far north", "Upper middle", "Lower middle", "Far south")
COL_NAMES = ("far west", "west of centre", "east of centre", "far east")


def part_name(row: int, col: int, n: int = 4) -> str:
    """A unique, plain name for one square of the n x n grid (e.g. 'Far north, far west part')."""
    if n == 4:
        return f"{ROW_NAMES[row]}, {COL_NAMES[col]} part"
    return f"Row {row + 1}, column {col + 1} part"


def _where(name: str) -> str:
    """'Far south, west of centre part' -> 'far south, west of centre' for use inside a sentence."""
    name = name[0].lower() + name[1:]
    return name[: -len(" part")] if name.endswith(" part") else name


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
                    "name": part_name(r, c, n),
                    "row": r,
                    "col": c,
                    "centre": [round(lat, 4), round(lon, 4)],
                    "mean": round(float(np.nanmean(lights_only(part))), 3),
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


FULL_HD = 1920
RAMP = np.array([[5, 8, 25], [40, 30, 110], [200, 70, 60], [250, 180, 40], [255, 250, 220]], float)
LIT_THRESHOLD = 3.0  # nW/cm²/sr: brighter than this counts as "lit" ground (same as BACKGROUND)


def _paint(height: int, width: int, colours: Callable) -> np.ndarray:
    """An 8-bit RGB picture filled a strip of rows at a time: colours(slice) gives that strip's float RGB."""
    out = np.empty((height, width, 3), dtype="uint8")
    for top in range(0, height, BLOCK_ROWS):
        rows = slice(top, top + BLOCK_ROWS)
        out[rows] = colours(rows).astype("uint8")
    return out


def _brightness_rgb(grid: np.ndarray, vmax: float) -> np.ndarray:
    """Dark-to-bright colours of a radiance grid (log scale); grey where there is no value."""

    def colours(rows):
        part = grid[rows]
        # Faint background glow is drawn dark, as it is counted.
        rgb = _ramp(np.log1p(np.nan_to_num(lights_only(part), nan=0.0)) / math.log1p(vmax), RAMP)
        rgb[~np.isfinite(part)] = [70, 70, 70]
        return rgb

    return _paint(*grid.shape, colours)


def _ramp(t: np.ndarray, stops: np.ndarray) -> np.ndarray:
    pos = np.clip(t, 0, 1) * (len(stops) - 1)
    lo = np.floor(pos).astype(int).clip(0, len(stops) - 2)
    frac = (pos - lo)[..., None]
    return stops[lo] * (1 - frac) + stops[lo + 1] * frac


def _label(img: Image.Image, text: str) -> Image.Image:
    """Write a large, clear label (the year) in the top-left corner of a picture."""
    if not text:
        return img
    from PIL import ImageDraw, ImageFont

    draw = ImageDraw.Draw(img)
    size = max(18, img.width // 20)
    try:
        font = ImageFont.truetype(
            str(Path(__file__).resolve().parent / "fonts" / "DejaVuSans-Bold.ttf"), size
        )
    except OSError:
        font = ImageFont.load_default()
    pad = size // 2
    box = draw.textbbox((pad, pad), text, font=font)
    draw.rectangle(
        (box[0] - pad // 2, box[1] - pad // 2, box[2] + pad // 2, box[3] + pad // 2), fill=(0, 0, 0)
    )
    draw.text((pad, pad), text, font=font, fill=(255, 255, 255))
    return img


def _to_png(rgb: np.ndarray, size: int, label: str) -> str:
    img = Image.fromarray(rgb.astype("uint8"))
    if img.size != (size, size):
        img = img.resize((size, size), Image.NEAREST)  # every output picture is a Full HD square
    img = _label(img, label)
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return base64.b64encode(buf.getvalue()).decode()


def radiance_png(grid: np.ndarray, vmax: float | None = None, size: int = FULL_HD, label: str = "") -> str:
    """Night-lights map as a base64 PNG (Full HD): black (dark) to yellow-white (bright), log scale."""
    if not vmax:
        vmax = max(float(np.percentile(np.nan_to_num(lights_only(grid), nan=0.0), 99.5)), 1.0)
    return _to_png(_brightness_rgb(grid, vmax), size, label)


GROWTH_RAMP = np.array([[200, 40, 40], [235, 140, 120], [30, 30, 36], [120, 200, 130], [40, 190, 80]], float)


CAPPED_COLOUR = [150, 160, 190]


def growth_png(
    first: np.ndarray, last: np.ndarray, size: int = FULL_HD, label: str = "", cap: float | None = None
) -> tuple[str, float]:
    """Where it got brighter (green) or dimmer (red) between two years, as a Full HD PNG.

    With a cap (free mode), squares at the cap in both years are drawn blue-grey: too bright to compare.
    """
    diff = np.log1p(np.nan_to_num(last)) - np.log1p(np.nan_to_num(first))
    scale = max(float(np.nanpercentile(np.abs(diff), 99)), 0.1)
    rgb = _ramp(diff / scale / 2 + 0.5, GROWTH_RAMP)
    if cap is not None:
        rgb[(np.nan_to_num(first) >= cap) & (np.nan_to_num(last) >= cap)] = CAPPED_COLOUR
    rgb[~(np.isfinite(first) & np.isfinite(last))] = [70, 70, 70]
    return _to_png(rgb, size, label), round(float(math.expm1(scale)) * 100, 0)


def legend(vmax: float) -> list[dict]:
    """Colour stops of the brightness maps with their values (log scale), for the legend."""
    out = []
    for t in (0, 0.25, 0.5, 0.75, 1):
        value = math.expm1(t * math.log1p(vmax))
        r, g, b = _ramp(np.array(t), RAMP).astype(int).tolist()
        out.append({"value": round(value, 1), "color": f"#{r:02x}{g:02x}{b:02x}"})
    return out


def box_area_km2(bbox) -> float:
    """True ground area of a lon/lat box in km²."""
    west, south, east, north = bbox
    lat = math.radians((south + north) / 2)
    return abs(east - west) * 111.32 * math.cos(lat) * abs(north - south) * 110.57


def lit_area_km2(grid: np.ndarray, bbox) -> float | None:
    """Ground area brighter than LIT_THRESHOLD, in km².

    The grid is snapped outward to NASA's 15" pixels, so it covers a little more than the box. The lit
    share of the grid is therefore applied to the box's own area: lit ground can never exceed the box.
    """
    valid = np.isfinite(grid)
    if not valid.any():
        return None
    share = float((np.nan_to_num(grid) > LIT_THRESHOLD).sum()) / grid.size
    return round(share * box_area_km2(bbox), 1)


def _num(value: float) -> str:
    """Brightness with enough digits to see a change (0.053, 0.21, 3.4)."""
    return f"{value:.3f}" if value < 0.1 else f"{value:.2f}" if value < 1 else f"{value:.1f}"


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
            "Sample data (not real measurements): add a free NASA Earthdata token to see real lights."
        )
    if change is None:
        parts.append(
            f"{who} had an average night-time brightness of {_num(last['mean'])} in {last['period']}."
        )
    else:
        trend = "brighter" if change > 5 else "dimmer" if change < -5 else "about as bright"
        parts.append(
            f"{who} was {trend} at night in {last['period']} {'as' if trend == 'about as bright' else 'than'} in {first['period']} "
            f"({change:+.1f}%, brightness {_num(first['mean'])} → {_num(last['mean'])})."
        )
    if brightest and darkest:
        parts.append(
            f"The brightest part is in the {_where(brightest[0]['name'])}; the darkest is in the {_where(darkest[0]['name'])}."
        )
    elif brightest:
        parts.append(f"The brightest part is in the {_where(brightest[0]['name'])}.")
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


def _lit_sentence(growth: dict) -> str:
    a, b = growth.get("lit_km2_from"), growth.get("lit_km2_to")
    if a is None or b is None or growth["from"] == growth["to"]:
        return ""
    return f" Lit ground went from {a:,.0f} km² in {growth['from']} " f"to {b:,.0f} km² in {growth['to']}."


PERIOD_WORKERS = 4  # periods fetched at the same time (each also fetches its days in parallel)
COUNTRY_DAYS_AT_ONCE = 6  # days of one period fetched at the same time, whole-country view


def fetch_periods(fetch: Callable, periods: list, workers: int | None = None) -> dict:
    """{period: grid or None} for many years/months at once: a 10-year run waits for ~3 rounds, not 10."""
    from concurrent.futures import ThreadPoolExecutor

    if len(periods) <= 1:
        return {period: fetch(period) for period in periods}
    with ThreadPoolExecutor(min(workers or PERIOD_WORKERS, len(periods))) as pool:
        return dict(zip(periods, pool.map(heavy_work.carry(fetch), periods)))


class EndYears:
    """Keeps only the first and last year's grids of a run (the two that are drawn).

    A 14-year country run used to hold all 14 Full HD grids (about 30 MB each) until the end."""

    def __init__(self):
        self.grids: dict[int, np.ndarray] = {}
        self._lock = threading.Lock()

    def add(self, year: int, grid: np.ndarray) -> None:
        with self._lock:
            self.grids[year] = grid
            ends = {min(self.grids), max(self.grids)}
            for other in [y for y in self.grids if y not in ends]:
                del self.grids[other]


def running_year_note(year: int) -> str:
    """Plain note when the newest year shown is the year we are in (built from the days so far)."""
    today = date.today()
    if year != today.year:
        return ""
    return (
        f"{year} is still running: its value is built from NASA's pictures of {year} so far "
        f"(up to {today.strftime('%B')}), so it can still change a little."
    )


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
    series, missing, ends = [], [], EndYears()
    periods = [(y, None) for y in range(start_year, end_year + 1)]
    periods += [(monthly_year, m) for m in range(1, 13)] if monthly_year else []

    def measure(period) -> dict | None:
        grid = source.grid(MONTHLY if period[1] else ANNUAL, period, bbox)
        if grid is None:
            return None
        with _MEASURE:
            if period[1]:
                return stats(grid)
            ends.add(period[0], grid)
            return {**stats(grid), "lit_km2": lit_area_km2(grid, bbox)}

    fetched = fetch_periods(measure, periods)
    for year in range(start_year, end_year + 1):
        found = fetched.get((year, None))
        if found is None:
            missing.append(str(year))
            continue
        series.append({"period": str(year), **found})
    grids = ends.grids
    if not grids:
        raise NightLightsError(
            "NASA has no yearly night-light file for these years yet. Pick earlier years (the newest year "
            "usually appears a few months after it ends).",
            status=404,
        )
    monthly = []
    if monthly_year:
        for month in range(1, 13):
            found = fetched.get((monthly_year, month))
            if found is not None:
                monthly.append({"period": period_label((monthly_year, month)), **found})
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
    brightest = ranked[:3]
    darkest = [p for p in ranked[::-1] if p not in brightest][:3]  # never list one part twice
    blackouts = find_blackouts(monthly) + find_blackouts(series, window=2)
    vmax = max(max(float(np.nanpercentile(np.nan_to_num(g), 99.5)) for g in (first_grid, last_grid)), 1.0)
    sample = getattr(source, "kind", "") == "sample"
    free = getattr(source, "kind", "") == "nasa_free"
    first_label, last_label = str(years[0]), str(years[-1])
    growth_map, growth_scale = growth_png(
        first_grid, last_grid, label=f"{first_label} → {last_label}", cap=GIBS_TOP_VALUE if free else None
    )
    lit_first, lit_last = series[0].get("lit_km2"), series[-1].get("lit_km2")
    growth = {
        "from": first_label,
        "to": last_label,
        "brightness_change_pct": change,
        "lit_km2_from": lit_first,
        "lit_km2_to": lit_last,
        "lit_area_change_pct": pct_change(lit_first, lit_last),
        "newly_lit_km2": lit_area_km2(
            np.where(
                (np.nan_to_num(first_grid) <= LIT_THRESHOLD) & np.isfinite(first_grid), last_grid, np.nan
            ),
            bbox,
        ),
        "colour_scale_pct": growth_scale,
    }
    capped = float(np.mean(np.nan_to_num(last_grid) >= GIBS_TOP_VALUE)) if free else 0.0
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
            "first": {"period": first_label, "png": radiance_png(first_grid, vmax, label=first_label)},
            "last": {"period": last_label, "png": radiance_png(last_grid, vmax, label=last_label)},
            "growth": {"period": f"{first_label} → {last_label}", "png": growth_map},
        },
        "legend": legend(vmax),
        "growth": growth,
        "lit_threshold": LIT_THRESHOLD,
        "capped_share": round(capped, 3),
        "source_label": SOURCE_LABELS.get(getattr(source, "kind", ""), ""),
        "summary": summary_text(place, series, change, brightest, darkest, blackouts, sample)
        + _lit_sentence(growth),
        "caveats": ([running_year_note(years[-1])] if running_year_note(years[-1]) else [])
        + CAVEATS
        + (FREE_CAVEATS if free else []),
        "free_map": FREE_MAP,
        "credit": (
            "Night lights: NASA Black Marble (free and open NASA data)."
            if free
            else "Night lights: NASA Black Marble, NASA Earth Science Data (free and open)."
        ),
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


# ---------------------------------------------------------------- whole country

COUNTRY_LONG_SIDE = FULL_HD  # the whole-country picture is 1920 px on its long side
COUNTRY_MAX_POINTS = 200_000  # outline size limit (Russia's outline has about 11,000 points)


def geometry_polygons(geometry: dict) -> list:
    """Polygons ([outer, *holes] rings of [lon, lat]) of a GeoJSON Polygon / MultiPolygon."""
    kind, coords = geometry.get("type"), geometry.get("coordinates") or []
    if kind == "Polygon":
        return [coords]
    if kind == "MultiPolygon":
        return list(coords)
    return []


def geometry_bounds(polygons: list) -> tuple[float, float, float, float]:
    lons = [pt[0] for poly in polygons for pt in poly[0]]
    lats = [pt[1] for poly in polygons for pt in poly[0]]
    return min(lons), min(lats), max(lons), max(lats)


# Two parts of a country belong to the same picture when their boxes are at most this many degrees
# apart (about 650 km): island chains such as Indonesia or Japan stay together, far-away overseas parts
# (Hawaii, the Caribbean Netherlands, French Guiana) are left out so the country itself fills the picture.
PART_GAP_DEGREES = 6.0
# A part this large compared with the biggest one is always kept (Alaska for the USA).
PART_KEEP_SHARE = 0.15


def _box_area(box) -> float:
    return (box[2] - box[0]) * (box[3] - box[1]) * math.cos(math.radians((box[1] + box[3]) / 2))


def _box_gap(a, b) -> float:
    return max(max(a[0], b[0]) - min(a[2], b[2]), max(a[1], b[1]) - min(a[3], b[3]), 0.0)


def main_parts(polygons: list) -> tuple[list, int]:
    """The polygons of the country's main picture and how many far-away parts were left out.

    Parts across the 180° line are moved next to the main land (Chukotka for Russia, the Aleutians for
    the USA, Fiji's eastern islands), so longitudes can run past 180 and the country is never split.
    """
    valid = [poly for poly in polygons if poly and len(poly[0]) >= 3]
    if not valid:
        return [], 0
    boxes = [geometry_bounds([poly]) for poly in valid]
    main = max(range(len(valid)), key=lambda i: _box_area(boxes[i]))
    centre = (boxes[main][0] + boxes[main][2]) / 2
    shifted = []
    for poly, box in zip(valid, boxes):
        mid = (box[0] + box[2]) / 2
        # A ring that itself crosses 180° has points on both sides: bring each point next to the main land.
        crosses = box[2] - box[0] > 180
        shift = 0.0 if crosses else 360.0 * round((centre - mid) / 360.0)
        rings = []
        for ring in poly:
            if crosses:
                rings.append(
                    [
                        [x + 360.0 if x < centre - 180 else x - 360.0 if x > centre + 180 else x, y, *rest]
                        for x, y, *rest in ring
                    ]
                )
            else:
                rings.append([[x + shift, y, *rest] for x, y, *rest in ring])
        shifted.append(rings)
    boxes = [geometry_bounds([poly]) for poly in shifted]
    big = _box_area(boxes[main])
    keep = {main} | {i for i, box in enumerate(boxes) if _box_area(box) >= PART_KEEP_SHARE * big}
    grown = True
    while grown:  # add every part near a part already kept (island chains link up step by step)
        grown = False
        for i, box in enumerate(boxes):
            if i not in keep and any(_box_gap(box, boxes[k]) <= PART_GAP_DEGREES for k in keep):
                keep.add(i)
                grown = True
    kept = [shifted[i] for i in sorted(keep)]
    return kept, len(valid) - len(kept)


def parts_geometry(polygons: list) -> dict:
    """GeoJSON MultiPolygon of exactly the parts drawn, so the map border matches the picture."""
    return {"type": "MultiPolygon", "coordinates": polygons}


def country_grid_size(bbox) -> tuple[int, int]:
    """Width, height of the whole-country grid: 1920 px on the long side, never finer than NASA's 15" grid."""
    west, south, east, north = bbox
    span = max(east - west, north - south)
    per_degree = min(COUNTRY_LONG_SIDE / span, PIXELS_PER_DEGREE)
    return max(1, round((east - west) * per_degree)), max(1, round((north - south) * per_degree))


def country_mask(polygons: list, bbox, width: int, height: int) -> np.ndarray:
    """True for grid cells inside the country (holes such as enclaves are left out)."""
    from PIL import ImageDraw

    west, south, east, north = bbox
    sx, sy = width / (east - west), height / (north - south)
    img = Image.new("1", (width, height), 0)
    draw = ImageDraw.Draw(img)
    for outer, *holes in polygons:
        if len(outer) >= 3:
            draw.polygon([((x - west) * sx, (north - y) * sy) for x, y, *_ in outer], fill=1)
        for hole in holes:
            if len(hole) >= 3:
                draw.polygon([((x - west) * sx, (north - y) * sy) for x, y, *_ in hole], fill=0)
    return np.asarray(img, dtype=bool)


def country_grid(source, product: str, period, bbox, width: int, height: int) -> Optional[np.ndarray]:
    """Coarse radiance grid of the whole box. Free NASA pictures are asked for at this size directly."""
    west, south, east, north = bbox
    if east > 180 or west < -180:
        # Across the 180° line: ask for the two halves on the normal map and put them side by side.
        split = 180.0 if east > 180 else -180.0
        left_w = max(1, min(width - 1, round(width * (split - west) / (east - west))))
        halves = [(west, split), (split, east)]
        grids = []
        for (a, b), w in zip(halves, (left_w, width - left_w)):
            offset = -360.0 if a >= 180 else 360.0 if b <= -180 else 0.0
            part = country_grid(source, product, period, (a + offset, south, b + offset, north), w, height)
            if part is None:
                part = np.full((height, w), np.nan)
            grids.append(part)
        joined = np.concatenate(grids, axis=1)
        return joined if np.isfinite(joined).any() else None
    if hasattr(source, "grid_sized"):
        return source.grid_sized(product, period, bbox, width, height)
    grid = source.grid(product, period, bbox)
    if grid is None:
        return None
    rows = (np.arange(height) * grid.shape[0] // height).clip(0, grid.shape[0] - 1)
    cols = (np.arange(width) * grid.shape[1] // width).clip(0, grid.shape[1] - 1)
    return grid[np.ix_(rows, cols)]


def grid_lit_km2(grid: np.ndarray, bbox) -> float | None:
    """Lit ground in km² on any regular lon/lat grid (each row uses its own latitude)."""
    valid = np.isfinite(grid)
    if not valid.any():
        return None
    west, south, east, north = bbox
    height, width = grid.shape
    lats = north - (np.arange(height) + 0.5) * (north - south) / height
    cell_km2 = (
        (111.32 * (east - west) / width) * (110.57 * (north - south) / height) * np.cos(np.radians(lats))
    )
    lit = (np.nan_to_num(grid) > LIT_THRESHOLD).sum(axis=1)
    return round(float((lit * cell_km2).sum()), 1)


def country_png(grid: np.ndarray, inside: np.ndarray, vmax: float) -> str:
    """Night-lights picture of the country as a base64 PNG: transparent outside the border."""
    alpha = np.where(inside, 255, 0).astype("uint8")
    rgba = np.dstack([_brightness_rgb(grid, vmax), alpha])
    img = Image.fromarray(rgba, "RGBA")
    height, width = grid.shape
    scale = COUNTRY_LONG_SIDE / max(width, height)
    if scale > 1:  # small countries: still a Full HD picture on the long side
        img = img.resize((round(width * scale), round(height * scale)), Image.NEAREST)
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return base64.b64encode(buf.getvalue()).decode()


def analyse_country(
    geometry: dict, name: str, start_year: int, end_year: int, source=None, monthly_year: int | None = None
) -> dict:
    """Night lights of a whole country on a coarser grid, measured and drawn only inside its border."""
    source = source or get_source()
    if getattr(source, "kind", "") == "nasa":
        # A whole country needs dozens of 100 MB NASA files per year; NASA's free daily pictures cover it.
        source = GibsSource(
            Path(__file__).resolve().parents[1] / "data" / "cache" / "nightlights_free",
            workers=COUNTRY_DAYS_AT_ONCE,
        )
    polygons, left_out = main_parts(geometry_polygons(geometry))
    if not polygons:
        raise NightLightsError("The country outline is missing.", status=422)
    bbox = geometry_bounds(polygons)
    width, height = country_grid_size(bbox)
    inside = country_mask(polygons, bbox, width, height)
    if not inside.any():
        raise NightLightsError("The country outline is too small to measure.", status=422)
    year_list = list(range(start_year, end_year + 1))
    periods = [(y, None) for y in year_list] + (
        [(monthly_year, m) for m in range(1, 13)] if monthly_year else []
    )
    ends = EndYears()

    def measure(period) -> dict | None:
        grid = country_grid(source, MONTHLY if period[1] else ANNUAL, period, bbox, width, height)
        if grid is None:
            return None
        with _MEASURE:
            grid = np.where(inside, grid, np.nan)
            found = stats(grid)
            if period[1]:
                return found
            # valid_fraction is the share of the country (not of the box) that had clear data.
            found["valid_fraction"] = round(float(np.isfinite(grid).sum() / inside.sum()), 3)
            ends.add(period[0], grid)
            return {**found, "lit_km2": grid_lit_km2(grid, bbox)}

    fetched = fetch_periods(measure, periods)
    series, missing = [], []
    for year in year_list:
        found = fetched.get((year, None))
        if found is None:
            missing.append(str(year))
            continue
        series.append({"period": str(year), **found})
    grids = ends.grids
    if not grids:
        raise NightLightsError(
            "NASA has no night-light pictures for these years yet. Pick earlier years.", status=404
        )
    monthly = []
    for month in range(1, 13) if monthly_year else ():
        found = fetched.get((monthly_year, month))
        if found is not None:
            monthly.append({"period": period_label((monthly_year, month)), **found})
    years = sorted(grids)
    first_grid, last_grid = grids[years[0]], grids[years[-1]]
    change = pct_change(series[0]["mean"], series[-1]["mean"])
    parts = sub_areas(last_grid, bbox)
    first_parts = {(p["row"], p["col"]): p["mean"] for p in sub_areas(first_grid, bbox)}
    for p in parts:
        p["change_pct"] = pct_change(first_parts.get((p["row"], p["col"])), p["mean"])
    parts = [p for p in parts if p["mean"] is not None]
    ranked = sorted(parts, key=lambda p: p["mean"], reverse=True)
    brightest = ranked[:3]
    darkest = [p for p in ranked[::-1] if p not in brightest][:3]
    blackouts = find_blackouts(monthly) + find_blackouts(series, window=2)
    # Colour scale from the lit places only (a dark country's 99.5th percentile is background glow).
    lit_values = np.concatenate(
        [np.nan_to_num(g[inside])[np.nan_to_num(g[inside]) >= BACKGROUND] for g in (first_grid, last_grid)]
    )
    vmax = max(float(np.percentile(lit_values, 95)) if lit_values.size else 0.0, 2 * BACKGROUND)
    sample = getattr(source, "kind", "") == "sample"
    free = getattr(source, "kind", "") == "nasa_free"
    first_label, last_label = str(years[0]), str(years[-1])
    mid_lat = math.cos(math.radians((bbox[1] + bbox[3]) / 2))
    pixel_km = 111.32 * (bbox[2] - bbox[0]) / width * mid_lat
    lit_first, lit_last = series[0].get("lit_km2"), series[-1].get("lit_km2")
    growth = {
        "from": first_label,
        "to": last_label,
        "brightness_change_pct": change,
        "lit_km2_from": lit_first,
        "lit_km2_to": lit_last,
        "lit_area_change_pct": pct_change(lit_first, lit_last),
        "newly_lit_km2": None,
        "colour_scale_pct": 0,
    }
    capped = float(np.mean(np.nan_to_num(last_grid[inside]) >= GIBS_TOP_VALUE)) if free else 0.0
    who = name or "This country"
    caveats = [
        f"Whole-country view: each square of this picture is about {pixel_km:.1f} km wide (NASA's own grid is "
        "about 0.46 km), so towns blur together. Pick a city or your own box for street-level detail.",
        *(
            [
                f"Far-away islands or overseas parts of {who} ({left_out} small part{'s' if left_out > 1 else ''}) are "
                "left out, so the main country fills the picture."
            ]
            if left_out
            else []
        ),
        *([running_year_note(years[-1])] if running_year_note(years[-1]) else []),
        *CAVEATS,
        *(FREE_CAVEATS if free else []),
    ]
    return {
        "source": source.kind,
        "sample": sample,
        "scope": "country",
        "country_name": name,
        "geometry": parts_geometry(polygons),
        "left_out_parts": left_out,
        "pixel_km": round(pixel_km, 2),
        "product": "NASA Black Marble, whole country",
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
            "first": {"period": first_label, "png": country_png(first_grid, inside, vmax)},
            "last": {"period": last_label, "png": country_png(last_grid, inside, vmax)},
        },
        "legend": legend(vmax),
        "growth": growth,
        "lit_threshold": LIT_THRESHOLD,
        "capped_share": round(capped, 3),
        "source_label": SOURCE_LABELS.get(getattr(source, "kind", ""), ""),
        "summary": summary_text(who, series, change, brightest, darkest, blackouts, sample)
        + _lit_sentence(growth),
        "caveats": caveats,
        "free_map": FREE_MAP,
        "credit": "Source: NASA Black Marble.",
    }


# ---------------------------------------------------------------- API


def latest_year() -> int:
    """Newest year to offer. The year we are in counts once 4 of its 6 sample days (15 Jan, Mar, May,
    Jul, Sep, Nov) are in NASA's archive, i.e. from about 18 July; before that, last year."""
    today = date.today()
    return today.year if today >= date(today.year, 7, 18) else today.year - 1


class NightLightsRequest(CountryChecked):
    land_only: ClassVar[bool] = True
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
    "credit": "Night-lights picture: NASA Black Marble",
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
        "sample": settings.nightlights_sample,
        "mode": "sample" if settings.nightlights_sample else ("nasa" if has_token else "nasa_free"),
        "first_year": FIRST_YEAR,
        "latest_year": latest_year(),
        "free_map": FREE_MAP,
    }


# The same question again on the same day has the same answer: no second run, no waiting.
_ANSWERS = heavy_work.KeptAnswers(40)


async def _measured_once(request: BaseModel, measure, *args) -> dict:
    text = f"{type(request).__name__} {date.today()} {get_settings().nightlights_sample} "
    key = hashlib.sha256((text + request.model_dump_json()).encode()).hexdigest()
    if (kept := _ANSWERS.get(key)) is not None:
        return kept
    async with heavy_work.slot():
        result = await heavy_work.in_thread(measure, *args)
    _ANSWERS.put(key, result)
    return result


@router.post("/api/nightlights/analyze")
async def nightlights_analyze(request: NightLightsRequest):
    start, end = request.start_year, min(request.end_year, latest_year())
    if start > end:
        raise HTTPException(422, "The start year must be before the end year.")
    if end - start + 1 > MAX_YEARS:
        raise HTTPException(422, f"Pick at most {MAX_YEARS} years.")
    if request.monthly_year and request.monthly_year > latest_year():
        raise HTTPException(422, "Month by month is only available for past months.")
    try:
        return await _measured_once(
            request, analyse, tuple(request.bbox), start, end, request.monthly_year, request.place.strip()
        )
    except NightLightsError as exc:
        raise HTTPException(exc.status, str(exc)) from exc
    except HTTPException:
        raise
    except Exception as exc:  # never a bare 500 (the browser would only say "Failed to fetch")
        log.exception("night lights failed")
        raise HTTPException(
            500, "Night lights could not be measured for this area. Please try again."
        ) from exc


class CountryLightsRequest(BaseModel):
    """Whole-country night lights: the country code and the same outline the map shows."""

    country: str = Field(min_length=3, max_length=3)
    name: str = Field(default="", max_length=120)
    geometry: dict
    start_year: int = Field(default=FIRST_YEAR, ge=FIRST_YEAR)
    end_year: int = Field(default_factory=latest_year)
    monthly_year: Optional[int] = Field(default=None, ge=FIRST_YEAR)

    @field_validator("geometry")
    @classmethod
    def valid_geometry(cls, value: dict) -> dict:
        polygons = geometry_polygons(value)
        if not polygons:
            raise ValueError("The country outline must be a Polygon or MultiPolygon.")
        points = 0
        for poly in polygons:
            for ring in poly:
                for pt in ring:
                    if not (isinstance(pt, (list, tuple)) and len(pt) >= 2):
                        raise ValueError("The country outline has a broken point.")
                    lon, lat = pt[0], pt[1]
                    if not (-180 <= lon <= 180 and -90 <= lat <= 90):
                        raise ValueError("The country outline is outside the map.")
                    points += 1
        if points > COUNTRY_MAX_POINTS:
            raise ValueError("The country outline is too detailed.")
        return value


@router.post("/api/nightlights/country")
async def nightlights_country(request: CountryLightsRequest):
    start, end = request.start_year, min(request.end_year, latest_year())
    if start > end:
        raise HTTPException(422, "The start year must be before the end year.")
    if end - start + 1 > MAX_YEARS:
        raise HTTPException(422, f"Pick at most {MAX_YEARS} years.")
    if request.monthly_year and request.monthly_year > latest_year():
        raise HTTPException(422, "Month by month is only available for past months.")
    try:
        return await _measured_once(
            request,
            analyse_country,
            request.geometry,
            request.name.strip(),
            start,
            end,
            None,
            request.monthly_year,
        )
    except NightLightsError as exc:
        raise HTTPException(exc.status, str(exc)) from exc
    except HTTPException:
        raise
    except Exception as exc:  # never a bare 500 (the browser would only say "Failed to fetch")
        log.exception("whole-country night lights failed")
        raise HTTPException(
            500, "Night lights could not be measured for this country. Please try again."
        ) from exc
