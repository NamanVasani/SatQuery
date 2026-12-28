"""Fast month-by-month Sentinel-2 greenness (NDVI) and leaf moisture (NDMI) for a box, from free COGs.

Used by Farm health. Why not the general picture code: it builds a cloud-free mosaic per month (several
scenes per month plus picture bands), which took 2-3 minutes for a 1 km field on a ~1 MB/s link
(measured 15 Dec 2026: 168 s). Here:

* one catalogue search covers the whole season (Planetary Computer first, Earth Search as backup);
* each month gets ONE scene (least cloudy that covers the box), read as four small windows
  (red B04, near infrared B08, short-wave infrared B11, scene classes SCL) on a grid whose pixel is
  10 m for a field and coarser for a large area (the COG overviews are read, so a 30 km area needs
  about as many bytes as a 3 km one);
* all months are read at the same time; the window reads are cached on disk, so repeats are instant.

When a month's best scene is cloudy over the box, the next-best scene of that month is tried once.
"""

from __future__ import annotations

import calendar
import logging
import math
from concurrent.futures import ThreadPoolExecutor, wait
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta, timezone

import numpy as np

from . import heavy_work, providers

log = logging.getLogger("satquery.farm_series")

CLEAR_SCL = (4, 5, 6, 7)  # vegetation, bare soil, water, unclassified
MAX_SIDE_PX = 300  # largest grid side: a 3 km field stays at 10 m, a 30 km area reads at 100 m (speed)
MIN_SIDE_PX = 12
NATIVE_M = 10.0
CANDIDATES_PER_MONTH = 2
SEARCH_LIMIT = 400
BANDS_AT_ONCE, MONTHS_AT_ONCE = 16, 12  # the light server reads fewer at once (light_server.tune)


@dataclass
class MonthPicture:
    month: str  # "YYYY-MM"
    scene_id: str | None
    day: date | None
    cloud: float | None
    ndvi: np.ndarray | None = None
    ndmi: np.ndarray | None = None
    mask: np.ndarray | None = None
    provider: str | None = None
    # The archive had not finished answering for this month when the time was up: unknown, not cloudy.
    late: bool = False


def grid_for(bbox, max_side: int = MAX_SIDE_PX) -> tuple[int, int, float]:
    """(width, height, pixel metres): native 10 m for fields, coarser so no side exceeds max_side."""
    west, south, east, north = bbox
    lat = math.radians((south + north) / 2)
    width_m = (east - west) * 111_320 * math.cos(lat)
    height_m = (north - south) * 110_574
    pixel = max(NATIVE_M, max(width_m, height_m) / max_side)
    w = int(min(max_side, max(MIN_SIDE_PX, round(width_m / pixel))))
    h = int(min(max_side, max(MIN_SIDE_PX, round(height_m / pixel))))
    return w, h, pixel


def month_windows(end: date, months: int) -> list[tuple[date, date]]:
    """Calendar-month windows, oldest first, ending with the month containing `end` (cut at `end`)."""
    windows = []
    year, month = end.year, end.month
    for _ in range(months):
        first = date(year, month, 1)
        last = min(date(year, month, calendar.monthrange(year, month)[1]), end)
        windows.append((first, last))
        month -= 1
        if month == 0:
            year, month = year - 1, 12
    return windows[::-1]


def _search(provider: str, bbox, start: date, end: date, max_cloud: float) -> list[dict]:
    return providers.optical_items(
        provider,
        bbox,
        datetime(start.year, start.month, start.day, tzinfo=timezone.utc),
        datetime(end.year, end.month, end.day, tzinfo=timezone.utc) + timedelta(days=1),
        max_cloud,
        SEARCH_LIMIT,
    )


def _item_day(item: dict) -> date:
    return datetime.fromisoformat(item["properties"]["datetime"].replace("Z", "+00:00")).date()


def plan_months(items: list[dict], windows: list[tuple[date, date]], bbox) -> list[list[dict]]:
    """For each month, up to CANDIDATES_PER_MONTH scenes: covering the whole box first, then least cloudy."""
    plan: list[list[dict]] = []
    for first, last in windows:
        inside = [i for i in items if first <= _item_day(i) <= last]
        inside.sort(
            key=lambda i: (
                not providers.covers_box(i, bbox),
                float(i["properties"].get("eo:cloud_cover", 100)),
            )
        )
        plan.append(inside[:CANDIDATES_PER_MONTH])
    return plan


def _read(item: dict, provider: str, band: str, bbox, w: int, h: int) -> np.ndarray | None:
    asset = item["assets"].get(providers.S2_ASSETS[provider][band])
    if not asset:
        return None
    href = providers._sign(asset["href"], provider, "sentinel-2-l2a")
    if band == "SCL":
        return providers.read_window(href, bbox, w, h, "nearest")
    return providers.read_window(
        href, bbox, w, h, "nearest", *providers._band_scaling(asset, item["properties"])
    )


def read_scene(item: dict, provider: str, bbox, w: int, h: int, pool: ThreadPoolExecutor):
    """(ndvi, ndmi, clear mask) for one scene on the request grid, or None when unreadable."""
    futures = {
        b: pool.submit(heavy_work.carry(_read), item, provider, b, bbox, w, h)
        for b in ("SCL", "B04", "B08", "B11")
    }
    bands = {b: f.result() for b, f in futures.items()}
    if any(v is None for v in bands.values()):
        return None
    red, nir, swir = (np.maximum(np.nan_to_num(bands[b], nan=0.0), 0.0) for b in ("B04", "B08", "B11"))
    with np.errstate(divide="ignore", invalid="ignore"):
        ndvi = np.where(nir + red > 0, (nir - red) / (nir + red), 0.0).astype("float32")
        ndmi = np.where(nir + swir > 0, (nir - swir) / (nir + swir), 0.0).astype("float32")
    scl = bands["SCL"]
    mask = np.isin(np.nan_to_num(scl, nan=0), CLEAR_SCL)
    mask &= np.isfinite(bands["B04"]) & np.isfinite(bands["B08"]) & np.isfinite(bands["B11"])
    mask &= (nir + red) > 0
    return ndvi, ndmi, mask


def monthly_pictures(
    bbox,
    end: date,
    months: int,
    max_cloud: float,
    min_clear: float,
    on_step=None,
    max_side: int = MAX_SIDE_PX,
    budget_s: float | None = None,
) -> tuple[list[MonthPicture], int, int, float, str | None]:
    """One picture per month (oldest first). Returns (pictures, width, height, pixel metres, provider).

    budget_s: months whose reads are still running after this many seconds are left out (no picture, as if
    cloudy) instead of holding up the answer; a slow archive tile can otherwise add a minute."""
    windows = month_windows(end, months)
    w, h, pixel = grid_for(bbox, max_side)
    last_error: Exception | None = None
    for provider in (providers.PLANETARY, providers.EARTH_SEARCH):
        try:
            items = _search(provider, bbox, windows[0][0], windows[-1][1], max_cloud)
        except Exception as exc:  # network / catalogue down: try the next archive
            log.warning("farm search on %s failed: %s", provider, exc)
            last_error = exc
            continue
        if on_step:
            on_step("search")
        plan = plan_months(items, windows, bbox)
        pictures = [MonthPicture(f"{first:%Y-%m}", None, None, None) for first, _ in windows]
        bands_pool = ThreadPoolExecutor(max_workers=BANDS_AT_ONCE)
        months_pool = ThreadPoolExecutor(max_workers=min(MONTHS_AT_ONCE, len(windows)))
        try:

            def one(index: int):
                for item in plan[index]:
                    got = read_scene(item, provider, bbox, w, h, bands_pool)
                    if got is None:
                        continue
                    ndvi, ndmi, mask = got
                    pic = MonthPicture(
                        pictures[index].month,
                        item["id"],
                        _item_day(item),
                        round(float(item["properties"].get("eo:cloud_cover", 0)), 1),
                        ndvi,
                        ndmi,
                        mask,
                        provider,
                    )
                    if mask.mean() >= min_clear:
                        return pic
                    pictures[index] = pic  # keep the cloudy one; the next candidate may be clearer
                return pictures[index]

            try:
                jobs = [months_pool.submit(heavy_work.carry(one), i) for i in range(len(windows))]
                wait(jobs, timeout=budget_s)
                late = [i for i, job in enumerate(jobs) if not job.done()]
                if late:
                    log.warning(
                        "farm reads: %d month(s) still reading after %s s, left out", len(late), budget_s
                    )
                pictures = [
                    replace(pictures[i], late=True) if i in late else job.result()
                    for i, job in enumerate(jobs)
                ]
            except Exception as exc:  # a broken archive: try the next one
                log.warning("farm reads on %s failed: %s", provider, providers.gdal_error_text(exc))
                last_error = exc
                continue
        finally:
            # Do not wait for late reads: they finish (or time out) in the background.
            months_pool.shutdown(wait=budget_s is None, cancel_futures=budget_s is not None)
            bands_pool.shutdown(wait=budget_s is None, cancel_futures=budget_s is not None)
        return pictures, w, h, pixel, provider
    raise RuntimeError(f"No satellite archive answered: {last_error}")
