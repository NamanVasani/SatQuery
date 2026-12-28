"""Backup imagery providers: free public Sentinel archives read as Cloud-Optimised GeoTIFFs.

When Copernicus Data Space (Sentinel Hub) cannot process a request (monthly quota used up, key
rejected, server error or timeout), the same Sentinel-2 / Sentinel-1 data is read from:

* Microsoft Planetary Computer STAC (sentinel-2-l2a, sentinel-1-rtc) - free, anonymous SAS tokens.
* Element84 Earth Search on AWS Open Data (sentinel-2-l2a COGs) - optical backup.

Only the requested box is read (HTTP range requests, overviews when the output is coarser than
10 m), reprojected onto the exact WGS84 grid Sentinel Hub would have returned, and mosaicked the
same way (optical: least-cloudy first, SCL classes 4-7 only; radar: most recent first). The result
feeds the unchanged question logic, so answers keep the same format and thresholds.
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import math
import re
import threading
from .config import get_settings
import time
from collections import OrderedDict
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
import contextlib
import ctypes
import contextvars
from datetime import datetime, timedelta, timezone

import logging
import os
from pathlib import Path

import httpx
import numpy as np
from fastapi import HTTPException
from PIL import Image
from rasterio.io import MemoryFile
from rasterio.transform import from_bounds

from . import heavy_work, key_store
from .cdse import (
    OPTICAL_BANDS,
    OPTICAL_FILL_DAYS,
    CDSEClient,
    fill_window,
)
from .imagery import enhance_true_color, sharpen_png
from .models import ImageRequest, ProcessingProvenance, Scene, SearchParams

COPERNICUS = "copernicus"
PLANETARY = "planetary"
EARTH_SEARCH = "earth-search"
PROVIDERS = (COPERNICUS, PLANETARY, EARTH_SEARCH)
PROVIDER_LABELS = {
    COPERNICUS: "Copernicus Data Space (Sentinel Hub)",
    PLANETARY: "Microsoft Planetary Computer",
    EARTH_SEARCH: "Element84 Earth Search (AWS Open Data)",
}
ATTRIBUTION = "Contains modified Copernicus Sentinel data {year}"
PC_STAC = "https://planetarycomputer.microsoft.com/api/stac/v1"
PC_SAS = "https://planetarycomputer.microsoft.com/api/sas/v1/token/{collection}"
ES_STAC = "https://earth-search.aws.element84.com/v1"
SETTINGS_NAME = "imagery_providers"
# Largest side of a native-resolution picture (10 m pixels); bigger boxes are shown coarser.
NATIVE_MAX_SIDE = 4096
# Scenes actually downloaded for one optical mosaic. Scenes whose footprint misses every still-empty
# pixel are skipped without a download, so this only counts useful reads.
MAX_OPTICAL_ITEMS = 16
# Scenes asked from the catalogue: a 60 x 80 km box touches 4-6 Sentinel-2 tiles, each seen every
# 2-5 days, so 20 scenes sorted by cloud could all come from the same few tiles (a whole tile stayed
# empty and showed as a black/white block on the land-cover page).
OPTICAL_SEARCH_LIMIT = 100
# Second pass for gaps: look this many days either side of the main date (inside the user's dates).
GAP_FILL_DAYS = 120
GAP_STOP_FRACTION = 0.002
# First pass stops when at most this share of the box is still empty (shown as "no data").
MAIN_STOP_FRACTION = 0.005
# Scenes (from different tiles) downloaded at the same time.
SCENES_PER_BATCH = 3
# Candidate scenes whose small clear-pixel mask is checked at once before any band download.
SCL_LOOKAHEAD = 4
# Gap filling stops starting new downloads after this many seconds (provider timeout is BACKUP_TIMEOUT).
GAP_FILL_SECONDS = 110
MAX_SAR_ITEMS = 6
# Quick preview pictures (shown while the Full HD result is made): at most this many scenes, and a
# few percent of cloud gaps are fine because the preview is replaced moments later.
PREVIEW_MAX_ITEMS = 3
PREVIEW_STOP_FRACTION = 0.05
# Previews may read an overview up to this much coarser than their pixels (4x fewer bytes).
PREVIEW_OVERVIEW_TOLERANCE = 2.0
# Analysis numbers (not pictures) of big boxes read the 20 m overview once the 1920 grid has pixels
# of 12.5 m or more (boxes from about 24 km): 4x fewer bytes, and the shares barely move (measured
# 14 Dec 2026, 30 km boxes, vegetation / water / built-up %: India 88.5/0.33/2.71 at 10 m vs
# 89.1/0.32/2.52 from the overview; Kenya 99.17/0.18/0.26 vs 99.4/0.18/0.22). Pictures keep full 10 m detail.
ANALYSIS_OVERVIEW_TOLERANCE = 1.6
# Sentinel-2 scene classes treated as clear (same as the Copernicus evalscripts).
CLEAR_SCL = (4, 5, 6, 7)
# Retry Copernicus this long after it refused processing for quota.
QUOTA_RETRY_SECONDS = 1800
# Seconds one backup provider may take for one raster (reads continue in the background and fill
# the cache, so "Try again" is fast even when a slow connection hits this limit).
# Raised 12 Dec 2026: the free backup provider needs 2-5 min for a Full HD (1920) picture,
# and 220 s cut real runs off ("provider request timed out").
BACKUP_TIMEOUT = 480

# Asset keys per provider for the Sentinel-2 bands the app uses.
S2_ASSETS = {
    PLANETARY: {b: b for b in ("B02", "B03", "B04", "B08", "B11", "B12", "SCL")},
    EARTH_SEARCH: {
        "B02": "blue",
        "B03": "green",
        "B04": "red",
        "B08": "nir",
        "B11": "swir16",
        "B12": "swir22",
        "SCL": "scl",
    },
}

ALL_FAILED = (
    "No satellite provider could deliver this picture right now (Copernicus, Microsoft Planetary Computer "
    "and Earth Search were all tried). Please try again in a few minutes, or choose other dates."
)
NO_PIXELS = (
    "No clear satellite pixels were found for this area and these dates. Try a wider date range or a higher "
    "cloud limit."
)

SLOW_SERVER = "The satellite server is slow right now — try again in a minute or pick a smaller area."
# Network reads of one band window at the same time (all requests together). More parallel reads on
# a saturated connection only make every read slower, until single reads hit the GDAL timeout.
COG_PARALLEL_READS = 6
# Attempts per band read; each retry waits longer and (after a timeout-like failure) reads the next
# coarser overview, which is 4x fewer bytes.
READ_ATTEMPTS = 3
READ_BACKOFF_SECONDS = 2.0
# Largest window side (pixels) read from one COG: bigger boxes read a coarser overview automatically.
MAX_READ_SIDE = 4608  # just above NATIVE_MAX_SIDE, so native pictures keep full detail

log = logging.getLogger("satquery.providers")
_executor = ThreadPoolExecutor(max_workers=16, thread_name_prefix="cog")
_READ_SLOTS = threading.BoundedSemaphore(COG_PARALLEL_READS)
# Background prefetches get their own small pool, so they never queue in front of a user's reads.
_prefetch_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="cog-prefetch")
# Set when the request that started a backup download has timed out or was cancelled. Python cannot
# kill a thread, so without this an abandoned download kept looping over scenes for minutes, holding
# the read slots and the "cog" workers: every NEW area then queued behind it and timed out, while
# cached areas (no download) still worked.
_abort: contextvars.ContextVar[threading.Event | None] = contextvars.ContextVar(
    "satquery_abort", default=None
)


# How much coarser than the output a satellite overview may be and still be read. 1.0 (default) keeps
# today's rule: an overview only when the output is at least 2x coarser. Ask the Earth's full-detail pass
# sets 1.25 (see overview_tolerance): a 33 km box on a 1920 grid has 17 m pixels, so the 20 m overview
# is read instead of the 10 m bands, 4x fewer bytes for almost the same numbers.
_overview_tolerance: contextvars.ContextVar[float] = contextvars.ContextVar(
    "satquery_overview_tolerance", default=1.0
)


@contextlib.contextmanager
def overview_tolerance(value: float):
    """Within this block, reads may use an overview up to `value` x coarser than the output pixels."""
    token = _overview_tolerance.set(value)
    try:
        yield
    finally:
        _overview_tolerance.reset(token)


class AbortedRead(RuntimeError):
    """The request that wanted this download is gone (timed out or cancelled): stop downloading."""


def check_abort() -> None:
    heavy_work.check_time()
    event = _abort.get()
    if event is not None and event.is_set():
        raise AbortedRead("download abandoned: the request timed out or was cancelled")


def _submit(fn, *args):
    """Submit to the read pool carrying the abort flag of the calling request."""
    return _executor.submit(contextvars.copy_context().run, heavy_work.carry(fn), *args)


def _acquire_slot() -> None:
    while not _READ_SLOTS.acquire(timeout=0.5):
        check_abort()


class SlowReadError(RuntimeError):
    """A band read kept failing (slow or broken connection to the imagery server)."""


def gdal_error_text(exc: BaseException) -> str:
    """The real GDAL/CPL reason behind rasterio's generic "Read failed" (exception chain joined)."""
    parts: list[str] = []
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen and len(parts) < 5:
        seen.add(id(current))
        # Signed URLs carry access tokens after "?": never log them.
        message = re.sub(r"\?[^\s'\"]*", "?…", str(current))[:300]
        text = f"{type(current).__name__}: {message}"
        if text not in parts:
            parts.append(text)
        current = current.__cause__ or current.__context__
    return " <- ".join(parts)


def _transient(exc: BaseException) -> bool:
    """Network-style failures worth a retry (not bad requests or programming errors)."""
    if isinstance(exc, (TimeoutError, ConnectionError)):
        return True
    text = gdal_error_text(exc)
    if " 404" in text or "Not Found" in text or "403" in text or "No such file" in text:
        return False  # missing or forbidden asset: retrying cannot help
    names = {type(e).__name__ for e in _chain(exc)}
    if names & {
        "RasterioIOError",
        "CPLE_HttpResponseError",
        "CPLE_OpenFailedError",
        "CPLE_FileIOError",
        "CPLE_AppDefinedError",
        "CPLE_ReadError",
    }:
        return True
    return isinstance(exc, OSError)


def _chain(exc: BaseException):
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        yield current
        current = current.__cause__ or current.__context__


HTTP_ATTEMPTS = 3


def _http_retryable(exc: BaseException) -> bool:
    """Catalogue/token calls worth repeating: network errors, timeouts, 429 and 5xx replies."""
    if isinstance(exc, httpx.HTTPStatusError):
        code = exc.response.status_code
        return code == 429 or code >= 500
    return isinstance(exc, (httpx.TransportError, TimeoutError, ConnectionError))


def with_http_retry(call, what: str):
    """Run `call()`; on a passing network hiccup wait 1 s, 2 s and try again (HTTP_ATTEMPTS in all)."""
    for attempt in range(1, HTTP_ATTEMPTS + 1):
        try:
            return call()
        except Exception as exc:
            if attempt == HTTP_ATTEMPTS or not _http_retryable(exc):
                raise
            log.warning("%s failed (attempt %d/%d): %s", what, attempt, HTTP_ATTEMPTS, exc)
            _sleep(READ_BACKOFF_SECONDS * attempt / 2)
    raise RuntimeError("unreachable")  # pragma: no cover


def _sleep(seconds: float) -> None:  # patched in tests
    time.sleep(seconds)


# ----------------------------------------------------------------------------------- settings
def read_settings() -> dict:
    """Admin choice of provider order and an optional forced provider."""
    try:
        value = json.loads(key_store._read(SETTINGS_NAME) or "{}")
    except Exception:
        value = {}
    order = [p for p in value.get("order", []) if p in PROVIDERS]
    order += [p for p in PROVIDERS if p not in order]
    force = value.get("force") if value.get("force") in PROVIDERS else None
    return {"order": order, "force": force}


def save_settings(order: list[str], force: str | None) -> dict:
    clean = [p for p in order if p in PROVIDERS]
    if len(set(clean)) != len(clean) or set(clean) != set(PROVIDERS):
        raise HTTPException(422, f"order must list each provider once: {', '.join(PROVIDERS)}")
    if force is not None and force not in PROVIDERS:
        raise HTTPException(422, "Unknown provider")
    key_store._write(SETTINGS_NAME, json.dumps({"order": clean, "force": force}))
    return read_settings()


def provider_order(optical: bool = True) -> list[str]:
    settings = read_settings()
    order = [settings["force"]] if settings["force"] else settings["order"]
    if not optical:
        order = [
            p for p in order if p != EARTH_SEARCH
        ]  # Earth Search has no radiometric-terrain-corrected radar
    return order


def copernicus_quota_recent() -> bool:
    status = key_store.read_status()
    blocked = status.get("quota_blocked_at")
    if not blocked or not key_store.quota_blocked(status):
        return False
    try:
        age = (datetime.now(timezone.utc) - datetime.fromisoformat(blocked)).total_seconds()
    except ValueError:
        return False
    return age < QUOTA_RETRY_SECONDS


def copernicus_usable() -> bool:
    """False when Copernicus processing is known to be refused or the admin forced a backup provider."""
    from . import quota_guard

    force = read_settings()["force"]
    if force in (PLANETARY, EARTH_SEARCH):
        return False
    if force == COPERNICUS:
        return True
    return not copernicus_quota_recent() and quota_guard.blocked_until() is None


def backup_available() -> bool:
    """True when at least one backup provider may serve requests (admin did not force Copernicus)."""
    settings = read_settings()
    if settings["force"]:
        return settings["force"] != COPERNICUS
    return any(p != COPERNICUS for p in settings["order"])


def dem_heights(bbox, width: int, height: int) -> np.ndarray | None:
    """Copernicus GLO-30 heights (metres) on the request grid from Planetary Computer; None on any problem."""
    try:
        items = _stac_search(PC_STAC, {"collections": ["cop-dem-glo-30"], "bbox": list(bbox), "limit": 8})
        out = np.full((height, width), np.nan, dtype="float32")
        for item in items:
            asset = item.get("assets", {}).get("data")
            if not asset:
                continue
            values = read_window(
                f"{asset['href']}?{SAS.get('cop-dem-glo-30')}", bbox, width, height, "bilinear"
            )
            if values is not None:
                out = np.where(np.isnan(out), values, out)
        return out if np.isfinite(out).any() else None
    except Exception as exc:  # the terrain check is optional
        log.warning("DEM backup failed: %s: %s", type(exc).__name__, str(exc)[:200])
        return None


def falls_back(exc: HTTPException) -> bool:
    """Copernicus failures worth trying another provider for (not user mistakes like bad input)."""
    return exc.status_code in (401, 403, 429, 500, 502, 503, 504)


def label_provenance(
    provenance: ProcessingProvenance, provider: str, year: int | None = None
) -> ProcessingProvenance:
    year = year or provenance.time_to.year
    return provenance.model_copy(
        update={
            "provider": provider,
            "provider_label": PROVIDER_LABELS[provider],
            "attribution": f"Imagery via {PROVIDER_LABELS[provider]} ({ATTRIBUTION.format(year=year)})",
        }
    )


# ----------------------------------------------------------------------------------- token + cache
# A Full HD picture built from the archives needs 400-600 MB of arrays while it is made. More
# than one at a time ran the live server out of memory (Germany and Australia before/after,
# 22 Dec; two slots were still too many), which killed every running analysis. Analysis reads
# (index, bands, multispectral) build the same 1920 px arrays, so they share the slot (Ask, 22 Dec). Extra pictures
# wait for a slot; quick 512 px previews never wait.
PICTURE_SLOTS = 1
PICTURE_SLOT_WAIT_SECONDS = 90
_picture_slots = threading.BoundedSemaphore(PICTURE_SLOTS)


def release_free_memory() -> None:
    """Hand freed picture memory back to the system (Linux glibc keeps it per thread otherwise)."""
    try:
        ctypes.CDLL("libc.so.6").malloc_trim(0)
    except (OSError, AttributeError):  # macOS / no glibc: nothing to do
        pass


_slot_held = threading.local()


@contextlib.contextmanager
def picture_slot(preview: bool = False):
    """One full-size optical build (picture or analysis read) at a time; re-entrant in one thread."""
    if preview or getattr(_slot_held, "depth", 0):
        _slot_held.depth = getattr(_slot_held, "depth", 0) + (0 if preview else 1)
        try:
            yield
        finally:
            if not preview:
                _slot_held.depth -= 1
        return
    if not _picture_slots.acquire(timeout=PICTURE_SLOT_WAIT_SECONDS):
        raise SlowReadError(SLOW_SERVER)
    _slot_held.depth = 1
    try:
        yield
    finally:
        _slot_held.depth = 0
        _picture_slots.release()
        release_free_memory()


class _SasTokens:
    def __init__(self):
        self._tokens: dict[str, tuple[str, float]] = {}
        self._lock = threading.Lock()

    def get(self, collection: str) -> str:
        with self._lock:
            token, expiry = self._tokens.get(collection, ("", 0.0))
            if token and time.time() < expiry - 300:
                return token

        def fetch():
            reply = httpx.get(PC_SAS.format(collection=collection), timeout=20)
            reply.raise_for_status()
            return reply

        response = with_http_retry(fetch, "Planetary Computer token")
        payload = response.json()
        token = payload["token"]
        try:
            expiry = datetime.fromisoformat(payload["msft:expiry"].replace("Z", "+00:00")).timestamp()
        except (KeyError, ValueError):
            expiry = time.time() + 1800
        with self._lock:
            self._tokens[collection] = (token, expiry)
        return token


SAS = _SasTokens()


class _WindowCache:
    """Small in-memory LRU of already-read windows (same box + size + asset), bounded by bytes."""

    # 128 MB (was 600, then 256): the live server shares a small machine, and every window is also kept in
    # the disk cache, so a memory miss costs a local file read, not a download.
    def __init__(self, limit_bytes: int = 128 * 1024 * 1024):
        self.limit = limit_bytes
        self.size = 0
        self.items: OrderedDict[tuple, np.ndarray] = OrderedDict()
        self.lock = threading.Lock()

    def get(self, key):
        with self.lock:
            value = self.items.get(key)
            if value is not None:
                self.items.move_to_end(key)
            return value

    def put(self, key, value):
        with self.lock:
            if key in self.items:
                return
            self.items[key] = value
            self.size += value[0].nbytes
            while self.size > self.limit and self.items:
                _, old = self.items.popitem(last=False)
                self.size -= old[0].nbytes

    def clear(self) -> None:
        with self.lock:
            self.items.clear()
            self.size = 0


WINDOWS = _WindowCache()


_disk_writer = ThreadPoolExecutor(max_workers=1, thread_name_prefix="cog-disk")


class _DiskWindows:
    """Downloaded windows kept on disk (survive a restart): the same box again is instant.

    Sentinel archive files never change, so a window (file + box + overview level) never goes stale.
    Bounded by bytes; the least recently used files are deleted first."""

    def __init__(self, folder: Path | None, limit_bytes: int = 3 * 1024**3):
        self.folder = folder
        self.limit = limit_bytes
        self.lock = threading.Lock()

    def _path(self, key) -> Path:
        digest = hashlib.sha256(repr(key).encode()).hexdigest()[:32]
        return self.folder / f"{digest}.npz"

    def get(self, key):
        if self.folder is None:
            return None
        path = self._path(key)
        try:
            with np.load(path, allow_pickle=False) as stored:
                from affine import Affine
                from rasterio.crs import CRS

                data = stored["data"]
                if data.dtype == np.uint16:  # whole-number band values: 65535 marked "no data"
                    data = np.where(data == 65535, np.nan, data.astype("float32")).astype("float32")
                value = (
                    data,
                    Affine(*stored["transform"].tolist()),
                    CRS.from_wkt(str(stored["crs"])),
                )
            os.utime(path)
            return value
        except FileNotFoundError:
            return None
        except Exception:  # half-written or damaged file: read it again from the archive
            path.unlink(missing_ok=True)
            return None

    def put(self, key, value) -> None:
        if self.folder is None:
            return
        if LEAN:  # not compressed, so quick; and nothing queues up in memory
            self._write(key, value)
            return
        # Written in the background: compressing takes about a second and the user should not wait.
        _disk_writer.submit(self._write, key, value)

    def _write(self, key, value) -> None:
        data, transform, crs = value
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            path = self._path(key)
            finite = data[np.isfinite(data)]
            if (
                finite.size
                and finite.min() >= 0
                and finite.max() < 65535
                and np.all(finite == np.round(finite))
            ):
                # Sentinel-2 digital numbers: store as 16-bit whole numbers (exact, 2x smaller before zip).
                data = np.where(np.isfinite(data), data, 65535).astype(np.uint16)
            tmp = path.with_suffix(f".{threading.get_ident()}.tmp")
            with open(tmp, "wb") as handle:
                (np.savez if LEAN else np.savez_compressed)(
                    handle, data=data, transform=np.array(list(transform)[:6]), crs=np.array(crs.to_wkt())
                )
            os.replace(tmp, path)
            self._prune()
        except Exception as exc:  # a full disk must never break an analysis
            log.warning("Could not keep window on disk: %s", exc)

    def _prune(self) -> None:
        with self.lock:
            files = sorted(self.folder.glob("*.npz"), key=lambda f: f.stat().st_mtime)
            total = sum(f.stat().st_size for f in files)
            while files and total > self.limit:
                old = files.pop(0)
                total -= old.stat().st_size
                old.unlink(missing_ok=True)


DISK_WINDOWS = _DiskWindows(Path(__file__).resolve().parents[1] / "data" / "cache" / "cog_windows")
if get_settings().satquery_cache_gb > 0:
    # Online budget: this cache may use at most half of it (the cache janitor trims the total).
    DISK_WINDOWS.limit = int(get_settings().satquery_cache_gb * 1024**3 / 2)
_INFLIGHT: dict = {}
_INFLIGHT_LOCK = threading.Lock()


# ----------------------------------------------------------------------------------- COG reads
GDAL_ENV = dict(
    GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR",
    CPL_VSIL_CURL_ALLOWED_EXTENSIONS=".tif,.TIF,.tiff",
    GDAL_HTTP_MAX_RETRY="3",
    GDAL_HTTP_RETRY_DELAY="1",
    GDAL_HTTP_TIMEOUT="60",
    GDAL_INGESTED_BYTES_AT_OPEN="65536",
    VSI_CACHE="TRUE",
)


def read_source(href: str, bbox, target_res_deg: float):
    """Read (and cache) the raw source pixels covering the box: (data with NaN nodata, transform, crs).

    Cached per asset + box + overview level, so the picture and the analysis of one run share downloads.
    Transient failures are retried with backoff (and a coarser overview); the real GDAL reason is logged.
    """
    name = href.split("?")[0].rsplit("/", 1)[-1]
    coarser = 1
    for attempt in range(1, READ_ATTEMPTS + 1):
        check_abort()
        try:
            return _read_source_once(href, bbox, target_res_deg, coarser)
        except Exception as exc:
            if isinstance(exc, (AbortedRead, HTTPException)) or not _transient(exc):
                raise
            log.warning(
                "COG read %s failed (attempt %d/%d): %s", name, attempt, READ_ATTEMPTS, gdal_error_text(exc)
            )
            if attempt == READ_ATTEMPTS:
                raise SlowReadError(SLOW_SERVER) from exc
            text = gdal_error_text(exc).lower()
            if any(word in text for word in ("timeout", "timed out", "read failed", "operation too slow")):
                coarser *= 2  # 4x fewer bytes on the next try
            _sleep(READ_BACKOFF_SECONDS * attempt)
    raise SlowReadError(SLOW_SERVER)  # pragma: no cover - loop always returns or raises


def _overview_level(src_res: float, target: float, window_side: float, coarser: int = 1) -> int:
    """Overview factor: >= 2x coarser output reads an overview; huge windows are capped at MAX_READ_SIDE."""
    level = 1
    tolerance = _overview_tolerance.get()
    while level * 2 * abs(src_res) <= target * tolerance and level < 64:
        level *= 2
    while window_side / level > MAX_READ_SIDE and level < 64:
        level *= 2
    return min(64, level * coarser)


def _request_key(href: str, bbox, target_res_deg: float, coarser: int) -> tuple:
    """Cache key known before opening the remote file (no network round trip for a repeat)."""
    key = ("v1", href.split("?")[0], tuple(round(v, 7) for v in bbox), round(target_res_deg, 10), coarser)
    tolerance = _overview_tolerance.get()
    return key if tolerance == 1.0 else (*key, round(tolerance, 3))


def _read_source_once(href: str, bbox, target_res_deg: float, coarser: int = 1):
    stored = DISK_WINDOWS.get(_request_key(href, bbox, target_res_deg, coarser))
    if stored is not None:
        return stored
    _acquire_slot()
    try:
        return _read_source_locked(href, bbox, target_res_deg, coarser)
    finally:
        _READ_SLOTS.release()


def _read_source_locked(href: str, bbox, target_res_deg: float, coarser: int = 1):
    import rasterio
    from rasterio.warp import transform_bounds

    with rasterio.Env(**GDAL_ENV), rasterio.open(href) as src:
        left, bottom, right, top = transform_bounds("EPSG:4326", src.crs, *bbox, densify_pts=21)
        # Output pixel size in source units (metres); read a coarser overview only when it is >= 2x coarser.
        target = target_res_deg * (right - left) / max(1e-12, bbox[2] - bbox[0])
        side = max(right - left, top - bottom) / max(1e-12, abs(src.res[0]))
        level = _overview_level(src.res[0], target, side, coarser)
        key = (href.split("?")[0], tuple(bbox), level)
        cached = WINDOWS.get(key)
        if cached is not None:
            return cached
        # One download per window: a second caller (e.g. picture after prefetch) waits for the first.
        with _INFLIGHT_LOCK:
            gate = _INFLIGHT.setdefault(key, threading.Lock())
        try:
            with gate:
                cached = WINDOWS.get(key)
                if cached is not None:
                    return cached
                value = _download_hedged(href, src, bbox, left, bottom, right, top, level)
                if value is not None:
                    WINDOWS.put(key, value)
                    DISK_WINDOWS.put(_request_key(href, bbox, target_res_deg, coarser), value)
                return value
        finally:
            with _INFLIGHT_LOCK:
                _INFLIGHT.pop(key, None)


# Hedged reads (14 Dec 2026, measured): most band reads take 2-12 s, but now and then one connection
# stalls until GDAL's 60 s timeout and its retry (Kenya 10 km: one B03 read took 67 s while the other
# 29 took 0.4-12 s), and the whole analysis waited for it. When a read is much slower than its size
# should need, a second copy of the same read starts on a fresh connection; the first to finish wins.
HEDGE_BASE_SECONDS = 8.0
HEDGE_PIXELS_PER_SECOND = 100_000
_hedge_executor = ThreadPoolExecutor(max_workers=12, thread_name_prefix="cog-hedge")


def hedge_after(pixels: int) -> float:
    """Seconds to wait before starting a second copy of a read of this many pixels."""
    return HEDGE_BASE_SECONDS + pixels / HEDGE_PIXELS_PER_SECOND


def _download_fresh(href, bbox, left, bottom, right, top, level):
    import rasterio

    with rasterio.Env(**GDAL_ENV), rasterio.open(href) as src:
        return _download(src, bbox, left, bottom, right, top, level)


def _download_hedged(href, src, bbox, left, bottom, right, top, level):
    """_download, plus a second copy on a fresh connection when the first one is stuck."""
    from rasterio.windows import from_bounds as window_from_bounds

    window = window_from_bounds(left, bottom, right, top, src.transform)
    pixels = int(abs(window.width * window.height) / max(1, level * level))
    run = lambda: _hedge_executor.submit(  # noqa: E731
        contextvars.copy_context().run, _download_fresh, href, bbox, left, bottom, right, top, level
    )
    first = run()
    done, _ = wait([first], timeout=hedge_after(pixels))
    if first in done:
        return first.result()
    check_abort()
    log.info("COG read %s is slow; starting a second copy", href.split("?")[0].rsplit("/", 1)[-1])
    pending = {first, run()}
    error: BaseException | None = None
    while pending:
        done, pending = wait(pending, return_when=FIRST_COMPLETED)
        for future in done:
            if future.exception() is None:
                return future.result()
            error = future.exception()
    raise error  # both copies failed: the normal retry in read_source takes over


STRIP_ROWS = 384  # output rows read at a time in LEAN mode


def _read_in_strips(src, window, out_h: int, out_w: int) -> np.ndarray:
    """The same pixels as one read, a strip at a time: GDAL otherwise fetches the whole window at once."""
    from rasterio.enums import Resampling
    from rasterio.windows import Window

    data = np.empty((out_h, out_w), dtype="float32")
    for top in range(0, out_h, STRIP_ROWS):
        check_abort()
        rows = min(STRIP_ROWS, out_h - top)
        first, last = (window.row_off + r * window.height / out_h for r in (top, top + rows))
        part = Window(window.col_off, first, window.width, last - first)
        data[top : top + rows] = src.read(
            1, window=part, out_shape=(rows, out_w), resampling=Resampling.nearest
        )
    return data


def _download(src, bbox, left, bottom, right, top, level):
    from affine import Affine
    from rasterio.enums import Resampling
    from rasterio.windows import Window, from_bounds as window_from_bounds

    window = window_from_bounds(left, bottom, right, top, src.transform)
    col0, row0 = max(0, math.floor(window.col_off) - 2), max(0, math.floor(window.row_off) - 2)
    col1 = min(src.width, math.ceil(window.col_off + window.width) + 2)
    row1 = min(src.height, math.ceil(window.row_off + window.height) + 2)
    if col1 <= col0 or row1 <= row0:
        return None
    window = Window(col0, row0, col1 - col0, row1 - row0)
    out_h, out_w = max(1, round(window.height / level)), max(1, round(window.width / level))
    if LEAN:
        data = _read_in_strips(src, window, out_h, out_w)
    else:
        data = src.read(1, window=window, out_shape=(out_h, out_w), resampling=Resampling.nearest)
        data = data.astype("float32")
    if src.nodata is not None:
        data[data == src.nodata] = np.nan
    transform = src.window_transform(window) * Affine.scale(window.width / out_w, window.height / out_h)
    return (data, transform, src.crs)


def read_window(
    href: str,
    bbox,
    width: int,
    height: int,
    resampling: str = "nearest",
    scale: float = 1.0,
    offset: float = 0.0,
) -> np.ndarray | None:
    """Read one COG asset onto the exact WGS84 grid of the request (NaN where no data)."""
    if LEAN:  # few source pictures in memory at once, from the download until they are on the grid
        while not LEAN_READS.acquire(timeout=0.5):
            check_abort()
        try:
            return _read_window(href, bbox, width, height, resampling, scale, offset)
        finally:
            LEAN_READS.release()
            release_free_memory()
    return _read_window(href, bbox, width, height, resampling, scale, offset)


def _read_window(href, bbox, width, height, resampling, scale, offset) -> np.ndarray | None:
    from rasterio.enums import Resampling
    from rasterio.warp import reproject

    source = read_source(href, bbox, (bbox[2] - bbox[0]) / width)
    if source is None:
        return None
    data, transform, crs = source
    dst = np.full((height, width), np.nan, dtype="float32")
    reproject(
        data,
        dst,
        src_transform=transform,
        src_crs=crs,
        src_nodata=np.nan,
        dst_transform=from_bounds(*bbox, width, height),
        dst_crs="EPSG:4326",
        dst_nodata=np.nan,
        resampling=getattr(Resampling, resampling),
    )
    if scale != 1.0 or offset != 0.0:
        dst = dst * scale + offset
    return dst


def _band_scaling(asset: dict, item_props: dict) -> tuple[float, float]:
    bands = asset.get("raster:bands") or []
    if item_props.get("earthsearch:boa_offset_applied"):
        # Earth Search already subtracted the 1000 offset from the pixels, yet still lists offset -0.1
        # (checked live: same scene, Earth Search DN = Planetary Computer DN - 1000). Do not apply it twice.
        return float(bands[0].get("scale", 0.0001)) if bands else 0.0001, 0.0
    if bands and "scale" in bands[0]:
        return float(bands[0].get("scale", 1.0)), float(bands[0].get("offset", 0.0))
    # Processing baseline 04.00+ adds 1000 to every reflectance digital number.
    baseline = str(item_props.get("s2:processing_baseline", "00.00"))
    return 0.0001, -0.1 if baseline >= "04.00" else 0.0


def _source(item: dict, provider: str, cloud: bool = True) -> dict:
    props = item["properties"]
    return {
        "id": item["id"],
        "datetime": props["datetime"],
        "data_path": f"{provider}:{item.get('collection', '')}/{item['id']}",
        "cloud_cover": min(100.0, max(0.0, float(props.get("eo:cloud_cover", 0)))) if cloud else None,
    }


def _sign(href: str, provider: str, collection: str) -> str:
    if provider == PLANETARY:
        return f"{href}?{SAS.get(collection)}"
    if href.startswith("s3://"):
        bucket, _, path = href[5:].partition("/")
        return f"https://{bucket}.s3.amazonaws.com/{path}"
    return href


def mosaic_optical(
    items: list[dict], provider: str, bands: tuple[str, ...], bbox, width, height, resampling: str = "nearest"
):
    """Least-cloudy-first mosaic of clear (SCL 4-7) pixels; returns ({band: reflectance}, mask, sources)."""
    out = {b: np.full((height, width), np.nan, dtype="float32") for b in bands}
    filled = np.zeros((height, width), dtype=bool)
    sources: list[dict] = []
    fill_optical(items, provider, bands, bbox, width, height, resampling, out, filled, sources)
    return out, filled, sources


def footprint_mask(item: dict, bbox, width: int, height: int) -> np.ndarray | None:
    """Pixels of the request grid inside the scene footprint (None when the item has no geometry)."""
    from rasterio.features import rasterize

    geometry = item.get("geometry")
    if not geometry or geometry.get("type") not in ("Polygon", "MultiPolygon"):
        return None
    try:
        return rasterize(
            [(geometry, 1)],
            out_shape=(height, width),
            transform=from_bounds(*bbox, width, height),
            fill=0,
            all_touched=True,
            dtype="uint8",
        ).astype(bool)
    except Exception:
        return None


def fill_optical(
    items,
    provider,
    bands,
    bbox,
    width,
    height,
    resampling,
    out,
    filled,
    sources,
    stop_fraction: float | None = None,
    deadline: float | None = None,
    max_items: int | None = None,
) -> None:
    """Fill still-empty pixels of `out` from clear pixels of `items` (best first), in place.

    Stops when at most `stop_fraction` of the box is still empty (a few cloud specks are not worth
    another full scene download; they are shown as "no data" and left out of every statistic).

    Speed (13 Dec 2026): the band downloads are the slow part (the link gives 1-3 MB/s), so
    - the small clear-pixel masks (SCL, 20 m) of a few candidate scenes are read first, at once,
      and full bands are downloaded (together) only for scenes that really fill empty pixels,
    - the first pass stops at MAIN_STOP_FRACTION instead of chasing the last 0.2 % of pixels
      (Karachi 20 km used 7 scenes for 100 %; scene 1 alone gave 99.8 %).
    """
    if stop_fraction is None:
        stop_fraction = MAIN_STOP_FRACTION
    if max_items is None:
        max_items = MAX_OPTICAL_ITEMS
    keys = S2_ASSETS[provider]
    reads = 0
    queue = list(items)
    while queue:
        if (~filled).mean() <= stop_fraction or reads >= max_items:
            break
        check_abort()
        if deadline is not None and time.monotonic() > deadline:
            break  # keep well inside the provider timeout; what is left shows as "no data"
        candidates = _next_candidates(queue, keys, bands, bbox, width, height, filled)
        if not candidates:
            break
        # 1. The clear-pixel masks (SCL, 20 m: small) of a few candidates at once.
        masks = [
            _submit(
                read_window,
                _sign(item["assets"][keys["SCL"]]["href"], provider, "sentinel-2-l2a"),
                bbox,
                width,
                height,
            )
            for item in candidates
        ]
        # 2. Full bands only for scenes that really fill empty pixels (footprints are rough outlines:
        #    a swath edge inside the outline has no data, and clouds count too).
        planned = filled.copy()
        picked = []
        for item, future in zip(candidates, masks):
            scl = future.result()
            if scl is None:
                continue
            gain = np.isin(scl, CLEAR_SCL) & ~planned
            if not gain.any():
                continue
            planned |= gain
            picked.append((item, scl))
            if len(picked) + reads >= max_items or (~planned).mean() <= stop_fraction:
                break
        reads += len(picked)
        jobs = [
            (
                item,
                scl,
                {
                    b: _submit(
                        read_window,
                        _sign(item["assets"][keys[b]]["href"], provider, "sentinel-2-l2a"),
                        bbox,
                        width,
                        height,
                        resampling,
                        *_band_scaling(item["assets"][keys[b]], item["properties"]),
                    )
                    for b in bands
                },
            )
            for item, scl in picked
        ]
        for item, scl, futures in jobs:  # merge in rank order: the best scene wins each pixel
            values = {b: f.result() for b, f in futures.items()}
            if any(v is None for v in values.values()):
                continue
            good = np.isin(scl, CLEAR_SCL) & ~filled
            valid = good & np.all([np.isfinite(v) for v in values.values()], axis=0)
            if not valid.any():
                continue
            for b in bands:
                # Like Sentinel Hub's harmonised L2A: the -0.1 offset can push dark pixels below zero,
                # which would blow up ratios (NDVI of 15 in dark forest); clamp reflectance at 0.
                out[b][valid] = np.maximum(values[b][valid], 0)
            filled |= valid
            sources.append(_source(item, provider))


def _next_candidates(queue, keys, bands, bbox, width, height, filled):
    """Take up to SCL_LOOKAHEAD usable scenes from the front of `queue` (removed from it).

    Scenes missing a band, or whose footprint misses every empty pixel, are dropped unread."""
    picked: list[dict] = []
    while queue and len(picked) < SCL_LOOKAHEAD:
        item = queue.pop(0)
        if any(keys[b] not in item["assets"] for b in (*bands, "SCL")):
            continue
        footprint = footprint_mask(item, bbox, width, height)
        if footprint is not None and not (footprint & ~filled).any():
            continue  # this scene cannot fill any gap: do not download it
        picked.append(item)
    return picked


# Bands each picture needs (natural colour underlies every highlight map).
PICTURE_BANDS = {
    "true_color": ("B02", "B03", "B04"),
    "ndvi": ("B02", "B03", "B04", "B08", "B11"),  # B11 to keep water out of the vegetation colour
    "ndwi": ("B02", "B03", "B04", "B08"),
    "ndbi": ("B02", "B03", "B04", "B08", "B11"),
    "ndmi": ("B02", "B03", "B04", "B08", "B11"),
    "mndwi": ("B02", "B03", "B04", "B08", "B11"),
    "bsi": ("B02", "B03", "B04", "B08", "B11"),
}


def prefetch_picture_bands(items: list[dict], provider: str, sources: list[dict], bbox, width: int) -> None:
    """After an analysis, start downloading the natural-colour bands in the background.

    The result picture is requested right after the answer; with the same box and overview level it
    then comes from the window cache instead of waiting for fresh downloads.
    """
    used = {s["id"] for s in sources}
    keys = S2_ASSETS[provider]
    for item in items:
        if item["id"] not in used:
            continue
        for band in PICTURE_BANDS["ndvi"]:
            asset = item["assets"].get(keys[band])
            if asset:
                _prefetch_executor.submit(_quiet_prefetch, asset["href"], provider, bbox, width)


def _quiet_prefetch(href: str, provider: str, bbox, width: int) -> None:
    try:
        read_source(_sign(href, provider, "sentinel-2-l2a"), bbox, (bbox[2] - bbox[0]) / width)
    except Exception:
        pass


def mosaic_sar(items: list[dict], bbox, width, height, resampling: str = "nearest"):
    """Most-recent-first mosaic of Sentinel-1 RTC gamma0 (linear) -> dB, like the Sentinel Hub evalscript.

    Scenes of different swaths/tiles that together cover the box are downloaded at the same time;
    the mosaic stops once at most MAIN_STOP_FRACTION of the box is empty (shown as "no data")."""
    vv_db = np.full((height, width), np.nan, dtype="float32")
    vh_db = np.full((height, width), np.nan, dtype="float32")
    filled = np.zeros((height, width), dtype=bool)
    sources = []
    queue = [item for item in items[:MAX_SAR_ITEMS] if "vv" in item["assets"] and "vh" in item["assets"]]
    while queue and (~filled).mean() > MAIN_STOP_FRACTION:
        check_abort()
        batch: list[dict] = []
        reach = np.zeros_like(filled)
        while queue and len(batch) < SCENES_PER_BATCH:
            footprint = footprint_mask(queue[0], bbox, width, height)
            if footprint is not None and not (footprint & ~filled).any():
                queue.pop(0)
                continue
            if batch and (footprint is None or not (footprint & ~filled & ~reach).any()):
                break
            batch.append(queue.pop(0))
            reach |= footprint if footprint is not None else True
            if reach[~filled].all():
                break
        if not batch:
            break
        jobs = [
            (
                item,
                *(
                    _submit(
                        read_window,
                        _sign(item["assets"][pol]["href"], PLANETARY, "sentinel-1-rtc"),
                        bbox,
                        width,
                        height,
                        resampling,
                    )
                    for pol in ("vv", "vh")
                ),
            )
            for item in batch
        ]
        for item, fv, fh in jobs:
            vv, vh = fv.result(), fh.result()
            if vv is None or vh is None:
                continue
            valid = ~filled & np.isfinite(vv) & np.isfinite(vh) & (vv > 0) & (vh > 0)
            if not valid.any():
                continue
            vv_db[valid] = 10 * np.log10(vv[valid])
            vh_db[valid] = 10 * np.log10(vh[valid])
            filled |= valid
            sources.append(_source(item, PLANETARY, cloud=False))
    return vv_db, vh_db, filled, sources


# ----------------------------------------------------------------------------------- pictures
# Set on the light server (light_server.tune_copy): the same numbers with less memory and less work.
LEAN = False
LEAN_READS = threading.BoundedSemaphore(2)


def _fingerprint(layers: list[np.ndarray], bbox) -> bytes:
    """What the checksum of the measured pixels is made of: the raster file, or (light server) its layers one after
    the other, so the file with all of them is never built."""
    if not LEAN:
        return _tiff(np.stack(layers), bbox, "float32")
    digest = hashlib.sha256(repr([round(float(v), 7) for v in bbox]).encode())
    for layer in layers:
        digest.update(np.ascontiguousarray(layer))
    return digest.digest()


def _tiff(stack: np.ndarray, bbox, dtype: str) -> bytes:
    count, height, width = stack.shape
    with MemoryFile() as memory:
        with memory.open(
            driver="GTiff",
            width=width,
            height=height,
            count=count,
            dtype=dtype,
            crs="EPSG:4326",
            transform=from_bounds(*bbox, width, height),
        ) as ds:
            ds.write(stack.astype(dtype))
        return memory.read()


def _png(rgba: np.ndarray) -> bytes:
    buffer = io.BytesIO()
    Image.fromarray(np.clip(rgba * 255 + 0.5, 0, 255).astype("uint8"), "RGBA").save(buffer, format="PNG")
    return buffer.getvalue()


def true_color_tiff(bands: dict, mask: np.ndarray, bbox) -> bytes:
    rgb = [np.clip(np.nan_to_num(bands[b]) * 10000, 0, 65535) for b in ("B04", "B03", "B02")]
    return _tiff(np.stack([*rgb, mask.astype("float32")]), bbox, "uint16")


def _natural(b04, b03, b02):
    g = 3.0
    return [np.minimum(1, np.power(np.maximum(0, x * g), 0.85) * 0.8) for x in (b04, b03, b02)]


# Highlight colours for the newer optical questions: (index threshold, span, colour at the threshold,
# colour at threshold + span). Kept identical to cdse.VISUAL_EVALSCRIPTS.
EXTRA_HIGHLIGHTS = {
    "ndmi": (0.0, 0.3, (0.95, 0.76, 0.0), (0.70, 0.35, 0.0)),  # dry plants: yellow to brown
    "mndwi": (0.0, 0.5, (0.10, 0.55, 1.0), (0.0, 0.90, 1.0)),  # open water: blue to cyan
    "bsi": (0.10, 0.3, (0.85, 0.63, 0.40), (0.63, 0.26, 0.11)),  # bare soil: tan to red-brown
}


def _ratio(num: np.ndarray, den: np.ndarray) -> np.ndarray:
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(den == 0, 0, num / den)


def extra_highlight_rgba(render: str, b: dict, mask: np.ndarray) -> np.ndarray:
    """Leaf moisture (NDMI < 0 among vegetation), open water (MNDWI > 0), bare soil (BSI > 0.1, NDVI < 0.2)."""
    ndvi = _ratio(b["B08"] - b["B04"], b["B08"] + b["B04"])
    if render == "ndmi":
        value = -_ratio(b["B08"] - b["B11"], b["B08"] + b["B11"])  # drier = larger
        hit = (ndvi > 0.3) & (value > 0)
    elif render == "mndwi":
        value = _ratio(b["B03"] - b["B11"], b["B03"] + b["B11"])
        hit = value > 0
    else:
        value = _ratio(
            (b["B11"] + b["B04"]) - (b["B08"] + b["B02"]), (b["B11"] + b["B04"]) + (b["B08"] + b["B02"])
        )
        hit = (value > 0.10) & (ndvi < 0.2)
    cut, span, low, high = EXTRA_HIGHLIGHTS[render]
    t = np.clip((value - cut) / span, 0, 1)
    natural = _natural(b["B04"], b["B03"], b["B02"])
    channels = [np.where(hit, low[i] + (high[i] - low[i]) * t, natural[i]) for i in range(3)]
    alpha = mask & ((b["B08"] + b["B04"]) != 0)  # no-data pixels stay transparent, like the evalscripts
    return np.stack([*channels, alpha.astype("float32")], axis=-1)


def highlight_rgba(
    render: str,
    bands: dict,
    mask: np.ndarray,
    pixel_m: float = 10.0,
    water_reference: np.ndarray | None = None,
) -> np.ndarray:
    """numpy port of cdse.VISUAL_EVALSCRIPTS; the built-up picture uses the same rule as the built-up number."""
    b = {k: np.nan_to_num(v) for k, v in bands.items()}
    if render in EXTRA_HIGHLIGHTS:
        return extra_highlight_rgba(render, b, mask)
    if render == "ndvi":
        num, den, cut, span = b["B08"] - b["B04"], b["B08"] + b["B04"], 0.30, 0.55
        colours = lambda t: (
            np.maximum(0, 0.35 * (1 - t)),
            np.minimum(1, 0.75 + 0.25 * t),
            np.maximum(0, 0.12 * (1 - t)),
        )
    elif render == "ndwi":
        num, den, cut, span = b["B03"] - b["B08"], b["B03"] + b["B08"], 0.20, 0.50
        colours = lambda t: (
            np.maximum(0, 0.05 * (1 - t)),
            np.minimum(1, 0.45 + 0.35 * t),
            np.minimum(1, 0.85 + 0.15 * t),
        )
    else:
        num, den, cut, span = b["B11"] - b["B08"], b["B11"] + b["B08"], 0.10, 0.50
        colours = lambda t: (
            np.minimum(1, 0.92 + 0.08 * t),
            np.maximum(0, 0.52 * (1 - t * 0.5)),
            np.maximum(0, 0.10 * (1 - t)),
        )
    with np.errstate(divide="ignore", invalid="ignore"):
        index = np.where(den == 0, 0, num / den)
    t = np.clip((index - cut) / span, 0, 1)
    hr, hg, hb = colours(t)
    nr, ng, nb = _natural(b["B04"], b["B03"], b["B02"])
    if render == "ndbi":  # see-through orange so roofs and streets stay visible under the highlight
        hr, hg, hb = 0.6 * hr + 0.4 * nr, 0.6 * hg + 0.4 * ng, 0.6 * hb + 0.4 * nb
    hit = index > cut
    if render == "ndvi" and "B11" in b:
        from .optical_questions import water_mask

        hit &= ~water_mask(b, water_reference)  # the same water rule as the vegetation number
    if render == "ndbi":
        from .optical_questions import built_up_mask

        hit, _ = built_up_mask(b, pixel_m)
    rgba = np.stack(
        [
            np.where(hit, hr, nr),
            np.where(hit, hg, ng),
            np.where(hit, hb, nb),
            (mask & (den != 0)).astype("float32"),
        ],
        axis=-1,
    )
    return rgba


def sar_rgba(vv: np.ndarray, vh: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """numpy port of cdse.SAR_VISUAL_EVALSCRIPT."""
    r = np.clip((np.nan_to_num(vv, nan=-99) + 22) / 24, 0, 1)
    g = np.clip((np.nan_to_num(vh, nan=-99) + 28) / 25, 0, 1)
    return np.stack([r, g, np.clip(r - g + 0.35, 0, 1), mask.astype("float32")], axis=-1)


def native_size(bbox) -> tuple[int, int]:
    """Output size giving ~10 m pixels for the box, capped at NATIVE_MAX_SIDE on the longer side."""
    west, south, east, north = bbox
    mid = math.radians((south + north) / 2)
    w_m = abs(east - west) * 111_320 * math.cos(mid)
    h_m = abs(north - south) * 110_574
    w, h = w_m / 10, h_m / 10
    shrink = max(1.0, max(w, h) / NATIVE_MAX_SIDE)
    return max(256, round(w / shrink)), max(256, round(h / shrink))


# ----------------------------------------------------------------------------------- STAC
def _stac_search(url: str, body: dict) -> list[dict]:
    def post():
        reply = httpx.post(f"{url}/search", json=body, timeout=30)
        reply.raise_for_status()
        return reply

    response = with_http_retry(post, "Catalogue search")
    features = response.json()["features"]
    if not isinstance(features, list):
        raise ValueError("bad STAC reply")
    return features


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def optical_items(
    provider: str, bbox, start: datetime, end: datetime, max_cloud: float, limit: int = 20
) -> list[dict]:
    url = PC_STAC if provider == PLANETARY else ES_STAC
    items = _stac_search(
        url,
        {
            "collections": ["sentinel-2-l2a"],
            "bbox": list(bbox),
            "datetime": f"{_iso(start)}/{_iso(end - timedelta(seconds=1))}",
            "query": {"eo:cloud_cover": {"lte": max_cloud}},
            # Same order as Copernicus: least cloudy first, newest first among equally clear scenes
            # (deserts have dozens of 0% scenes; without the date tie-break the oldest ones filled the page).
            "sortby": [
                {"field": "properties.eo:cloud_cover", "direction": "asc"},
                {"field": "properties.datetime", "direction": "desc"},
            ],
            "limit": limit,
        },
    )
    return rank_optical_items(items, bbox)


def _rings(geometry: dict | None) -> list[list]:
    if not geometry:
        return []
    if geometry.get("type") == "Polygon":
        return [geometry["coordinates"][0]]
    if geometry.get("type") == "MultiPolygon":
        return [polygon[0] for polygon in geometry["coordinates"]]
    return []


def _inside(x: float, y: float, ring: list) -> bool:
    """Ray-casting point-in-polygon test (lon/lat degrees)."""
    hit = False
    for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1]):
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / ((y2 - y1) or 1e-12) + x1:
            hit = not hit
    return hit


def covers_box(item: dict, bbox) -> bool:
    """True when the scene footprint contains the whole box (corners and centre)."""
    west, south, east, north = bbox
    points = [
        (west, south),
        (west, north),
        (east, south),
        (east, north),
        ((west + east) / 2, (south + north) / 2),
    ]
    rings = _rings(item.get("geometry"))
    return bool(rings) and all(any(_inside(x, y, ring) for ring in rings) for x, y in points)


def rank_optical_items(items: list[dict], bbox) -> list[dict]:
    """Within each 10% cloud band: scenes covering the whole box first (no seams), then newest.

    Copernicus sorts the same way (cloud ascending, newest first); ranking only by tile cloud % made a
    partial tile win and another date fill the rest, which showed as a visible seam."""

    def key(item: dict):
        stamp = datetime.fromisoformat(item["properties"]["datetime"].replace("Z", "+00:00")).timestamp()
        cloud = item["properties"].get("eo:cloud_cover", 100)
        # Inside one band, tile cloud % (0.002% vs 3%) says little - cloudy pixels are masked anyway -
        # so the newest picture wins.
        return (int(cloud // 10), not covers_box(item, bbox), -stamp, cloud)

    return sorted(items, key=key)


def sar_items(bbox, start: datetime, end: datetime, limit: int = 20) -> list[dict]:
    items = _stac_search(
        PC_STAC,
        {
            "collections": ["sentinel-1-rtc"],
            "bbox": list(bbox),
            "datetime": f"{_iso(start)}/{_iso(end - timedelta(seconds=1))}",
            "sortby": [{"field": "properties.datetime", "direction": "desc"}],
            "limit": limit,
        },
    )
    items = [
        i
        for i in items
        if i["properties"].get("sar:instrument_mode", "IW") == "IW"
        and {"VV", "VH"}.issubset(i["properties"].get("sar:polarizations", ["VV", "VH"]))
    ]
    return rank_sar_items(sorted(items, key=lambda i: i["properties"]["datetime"], reverse=True), bbox)


# Radar passes within this many days of the newest one count as "the same date" for picking a pass that
# covers the whole box, so one pass fills the picture instead of two dates joined with a visible seam.
SAR_SAME_WINDOW_DAYS = 6


def prefer_selected(items: list[dict], scene) -> list[dict]:
    """Put the scenes taken on the selected scene's day first (the user picked that date).

    Before 13 Dec 2026 the backup mosaic re-sorted by cloud only, so a clearer scene a few days
    away silently replaced the selected one (Surat: 7 Dec selected, 12 Dec delivered). Other
    dates still fill pixels the selected day cannot (clouds, swath edges), and are listed."""
    day = scene.datetime.date()

    def taken_that_day(item: dict) -> bool:
        try:
            return datetime.fromisoformat(item["properties"]["datetime"].replace("Z", "+00:00")).date() == day
        except (KeyError, ValueError):
            return False

    return [i for i in items if taken_that_day(i)] + [i for i in items if not taken_that_day(i)]


def rank_sar_items(items: list[dict], bbox) -> list[dict]:
    """Newest first, but inside the newest few days a pass covering the whole box goes first (no seam)."""
    if not items:
        return items

    def stamp(item: dict) -> float:
        return datetime.fromisoformat(item["properties"]["datetime"].replace("Z", "+00:00")).timestamp()

    newest = stamp(items[0])
    window = SAR_SAME_WINDOW_DAYS * 86400
    recent = [i for i in items if newest - stamp(i) <= window]
    older = [i for i in items if newest - stamp(i) > window]
    recent.sort(key=lambda i: (not covers_box(i, bbox), -stamp(i)))
    return recent + older


def items_to_scenes(items: list[dict], collection: str) -> list[Scene]:
    scenes = []
    for item in items:
        props = item["properties"]
        try:
            scenes.append(
                Scene(
                    id=item["id"],
                    datetime=props["datetime"],
                    cloud_cover=min(100, max(0, props.get("eo:cloud_cover", 0)))
                    if collection == "sentinel-2-l2a"
                    else 0,
                    bbox=item["bbox"],
                    collection=collection,
                    relative_orbit=props.get("sat:relative_orbit"),
                )
            )
        except Exception:
            continue
    return scenes


# ----------------------------------------------------------------------------------- client
async def run_abortable(fn, *args, timeout: float):
    """Run a blocking download in a thread; if we stop waiting (timeout or cancel), tell it to stop.

    The thread then gives up at its next scene/read instead of downloading on for minutes."""
    heavy_work.check_time()
    event = threading.Event()

    def call():
        _abort.set(event)
        return fn(*args)

    try:
        return await asyncio.wait_for(heavy_work.in_thread(call), timeout=heavy_work.time_left(timeout))
    except BaseException as exc:
        event.set()
        if isinstance(exc, TimeoutError):
            heavy_work.check_time()  # the whole run's time is over, not only this provider's
        raise


class ProviderClient(CDSEClient):
    """CDSEClient that falls back to Planetary Computer / Earth Search when Copernicus cannot process."""

    def __init__(self, settings):
        super().__init__(settings)
        self.last_provider: str | None = None

    # ---- search: Copernicus catalogue, else Planetary Computer, else Earth Search
    async def search(self, params: SearchParams) -> list[Scene]:
        force = read_settings()["force"]
        if force != PLANETARY and force != EARTH_SEARCH:
            try:
                return await super().search(params)
            except HTTPException as exc:
                if not falls_back(exc) or force == COPERNICUS:
                    raise
        start = datetime.combine(params.date_from, datetime.min.time(), tzinfo=timezone.utc)
        end = datetime.combine(params.date_to, datetime.min.time(), tzinfo=timezone.utc) + timedelta(days=1)
        for provider in [p for p in provider_order() if p != COPERNICUS]:
            try:
                items = await heavy_work.in_thread(
                    optical_items, provider, params.bbox, start, end, params.max_cloud_cover, 10
                )
                return self._remember(items_to_scenes(items, "sentinel-2-l2a"))
            except Exception:
                continue
        raise HTTPException(502, "Satellite catalogue search failed at every provider")

    async def search_sar(self, params: SearchParams) -> list[Scene]:
        force = read_settings()["force"]
        if force != PLANETARY:
            try:
                return await super().search_sar(params)
            except HTTPException as exc:
                if not falls_back(exc) or force == COPERNICUS:
                    raise
        start = datetime.combine(params.date_from, datetime.min.time(), tzinfo=timezone.utc)
        end = datetime.combine(params.date_to, datetime.min.time(), tzinfo=timezone.utc) + timedelta(days=1)
        try:
            items = await heavy_work.in_thread(sar_items, params.bbox, start, end, 10)
        except Exception as exc:
            raise HTTPException(502, "Satellite radar catalogue search failed at every provider") from exc
        return self._remember(items_to_scenes(items, "sentinel-1-grd"))

    # ---- generic provider loop
    async def _run(self, optical: bool, copernicus_call, backup_call, order: list[str] | None = None):
        errors: list[HTTPException] = []
        if order is None or read_settings()["force"]:
            order = provider_order(optical)
        for provider in order:
            if provider == COPERNICUS:
                if copernicus_quota_recent() and read_settings()["force"] != COPERNICUS:
                    continue
                try:
                    result = await copernicus_call()
                except HTTPException as exc:
                    if not falls_back(exc) or read_settings()["force"] == COPERNICUS:
                        raise
                    errors.append(exc)
                    continue
                self.last_provider = COPERNICUS
                return result, COPERNICUS
            try:
                result = await run_abortable(backup_call, provider, timeout=BACKUP_TIMEOUT)
            except HTTPException as exc:
                if exc.status_code == 422:
                    raise
                errors.append(exc)
                continue
            except Exception as exc:  # network, GDAL read, timeout
                log.warning("Imagery provider %s failed: %s", provider, gdal_error_text(exc))
                slow = isinstance(
                    exc, (SlowReadError, TimeoutError, asyncio.TimeoutError, httpx.TimeoutException)
                )
                errors.append(
                    HTTPException(
                        504 if slow else 502, f"{PROVIDER_LABELS[provider]} failed: {type(exc).__name__}"
                    )
                )
                continue
            self.last_provider = provider
            return result, provider
        if any(e.status_code == 422 for e in errors):
            raise next(e for e in errors if e.status_code == 422)
        if errors and any(e.status_code == 504 for e in errors):
            # Slow or broken reads, not a refusal: say so plainly instead of a generic failure.
            raise HTTPException(503, SLOW_SERVER)
        raise HTTPException(503, ALL_FAILED)

    def _optical_backup(
        self, provider, request: ImageRequest, scene: Scene, bands, width, height, resampling="nearest"
    ):
        started = time.monotonic()
        start, end = fill_window(request, scene, OPTICAL_FILL_DAYS)
        items = prefer_selected(
            optical_items(provider, request.bbox, start, end, request.max_cloud_cover, OPTICAL_SEARCH_LIMIT),
            scene,
        )
        if getattr(request, "preview", False):
            return self._optical_preview(
                provider, items, bands, request.bbox, width, height, resampling, start, end
            )
        values, mask, sources = mosaic_optical(
            items, provider, bands, request.bbox, width, height, resampling
        )
        if (~mask).mean() > MAIN_STOP_FRACTION:
            # Gaps left (a tile with no clear look near the main date): fill them from the other
            # dates the user allowed, so the whole box is covered. Every date used is in provenance.
            wide_start, wide_end = fill_window(request, scene, GAP_FILL_DAYS)
            if (wide_start, wide_end) != (start, end):
                more = optical_items(
                    provider,
                    request.bbox,
                    wide_start,
                    wide_end,
                    request.max_cloud_cover,
                    OPTICAL_SEARCH_LIMIT,
                )
                seen = {item["id"] for item in items}
                more = [item for item in more if item["id"] not in seen]
                before = len(sources)
                fill_optical(
                    more,
                    provider,
                    bands,
                    request.bbox,
                    width,
                    height,
                    resampling,
                    values,
                    mask,
                    sources,
                    stop_fraction=MAIN_STOP_FRACTION,
                    deadline=started + GAP_FILL_SECONDS,
                )
                if len(sources) > before:
                    start, end = min(start, wide_start), max(end, wide_end)
        if not sources:
            raise HTTPException(422, NO_PIXELS)
        prefetch_picture_bands(items, provider, sources, request.bbox, width)
        return values, mask, sources, start, end

    @staticmethod
    def _optical_preview(provider, items, bands, bbox, width, height, resampling, start, end):
        """Quick low-resolution picture: a few best scenes, small cloud gaps allowed, no gap filling.

        At 512 px the reads come from the small overviews of each file, so this takes seconds; the
        full-detail picture replaces it when ready (and never comes from this path)."""
        out = {b: np.full((height, width), np.nan, dtype="float32") for b in bands}
        filled = np.zeros((height, width), dtype=bool)
        sources: list[dict] = []
        with overview_tolerance(PREVIEW_OVERVIEW_TOLERANCE):
            fill_optical(
                items,
                provider,
                bands,
                bbox,
                width,
                height,
                resampling,
                out,
                filled,
                sources,
                stop_fraction=PREVIEW_STOP_FRACTION,
                max_items=PREVIEW_MAX_ITEMS,
            )
        if not sources:
            raise HTTPException(422, NO_PIXELS)
        return out, filled, sources, start, end

    def _sar_backup(self, request: ImageRequest, scene: Scene, width, height, resampling="nearest"):
        start, end = fill_window(request, scene, 12)
        items = prefer_selected(sar_items(request.bbox, start, end), scene)
        vv, vh, mask, sources = mosaic_sar(items, request.bbox, width, height, resampling)
        if not sources:
            raise HTTPException(
                422,
                "The radar archive has no usable pixels for this area on these dates (Sentinel-1 does not image every place on every pass, e.g. much of South America and Africa since 2022). Try another end date or a nearby area.",
            )
        return vv, vh, mask, sources, start, end

    @staticmethod
    def _provenance(collection, start, end, order, sources, raster: bytes, provider) -> ProcessingProvenance:
        sources = [
            s for s in sources if start <= datetime.fromisoformat(s["datetime"].replace("Z", "+00:00")) < end
        ]
        provenance = ProcessingProvenance(
            collection=collection,
            time_from=start,
            time_to=end,
            mosaicking_order=order,
            sources=sources,
            raster_sha256=hashlib.sha256(raster).hexdigest(),
        )
        return label_provenance(provenance, provider)

    # ---- optical
    async def image(self, request: ImageRequest, scene: Scene, native: bool = False):
        def backup(provider):
            with picture_slot(preview=getattr(request, "preview", False)):
                return build(provider)

        def build(provider):
            width, height = native_size(request.bbox) if native else (request.width, request.height)
            values, mask, sources, start, end = self._optical_backup(
                provider, request, scene, PICTURE_BANDS[request.render], width, height, "cubic"
            )
            if request.render == "true_color":
                data = enhance_true_color(true_color_tiff(values, mask, request.bbox))
            else:
                west, south, east, north = request.bbox
                pixel_m = (
                    (east - west)
                    * 111_320
                    * math.cos(math.radians((south + north) / 2))
                    / max(1, values["B04"].shape[1])
                )
                water = None
                if request.render == "ndvi" and width == height:
                    from . import worldcover

                    water = worldcover.water_reference(request.bbox, width)
                data = sharpen_png(_png(highlight_rgba(request.render, values, mask, pixel_m, water)))
            return data, self._provenance("sentinel-2-l2a", start, end, "leastCC", sources, data, provider)

        async def copernicus():
            data, provenance = await CDSEClient.image(self, request, scene)
            return data, label_provenance(provenance, COPERNICUS)

        if native:
            # Native 10 m pictures come from the COG archives first (no size limit, no quota).
            order = [p for p in provider_order() if p != COPERNICUS] + [COPERNICUS]
            return (await self._run(True, copernicus, backup, order))[0]
        result, _ = await self._run(True, copernicus, backup)
        return result

    async def index_data(self, request: ImageRequest, scene: Scene, index: str):
        pairs = {"ndvi": ("B08", "B04"), "ndwi": ("B03", "B08"), "ndbi": ("B11", "B08")}
        if index not in pairs:
            raise HTTPException(422, "Unsupported spectral index")

        def backup(provider):
            with picture_slot(preview=getattr(request, "preview", False)):
                return build(provider)

        def build(provider):
            a, b = pairs[index]
            with overview_tolerance(ANALYSIS_OVERVIEW_TOLERANCE):
                values, mask, sources, start, end = self._optical_backup(
                    provider, request, scene, (a, b), request.width, request.height
                )
            with np.errstate(divide="ignore", invalid="ignore"):
                den = values[a] + values[b]
                result = np.where(den == 0, 0, (values[a] - values[b]) / den).astype("float32")
            mask = mask & (den != 0) & np.isfinite(result)
            raster = _fingerprint([result, mask.astype("float32")], request.bbox)
            return (
                result,
                mask,
                self._provenance("sentinel-2-l2a", start, end, "leastCC", sources, raster, provider),
            )

        async def copernicus():
            values, mask, provenance = await CDSEClient.index_data(self, request, scene, index)
            return values, mask, label_provenance(provenance, COPERNICUS)

        result, _ = await self._run(True, copernicus, backup)
        return result

    async def band_data(self, request: ImageRequest, scene: Scene):
        def backup(provider):
            with picture_slot(preview=getattr(request, "preview", False)):
                return build(provider)

        def build(provider):
            with overview_tolerance(ANALYSIS_OVERVIEW_TOLERANCE):
                values, mask, sources, start, end = self._optical_backup(
                    provider, request, scene, OPTICAL_BANDS, request.width, request.height
                )
            raster = _fingerprint([values[b] for b in OPTICAL_BANDS] + [mask.astype("float32")], request.bbox)
            return (
                values,
                mask,
                self._provenance("sentinel-2-l2a", start, end, "leastCC", sources, raster, provider),
            )

        async def copernicus():
            bands, mask, provenance = await CDSEClient.band_data(self, request, scene)
            return bands, mask, label_provenance(provenance, COPERNICUS)

        result, _ = await self._run(True, copernicus, backup)
        return result

    async def multispectral_data(self, request: ImageRequest, scene: Scene):
        names = ("B02", "B03", "B04", "B08", "B11", "B12")

        def backup(provider):
            with picture_slot(preview=getattr(request, "preview", False)):
                return build(provider)

        def build(provider):
            values, mask, sources, start, end = self._optical_backup(
                provider, request, scene, names, request.width, request.height
            )
            stack = np.stack(
                [np.where(mask, np.nan_to_num(values[b]), 0) for b in names] + [mask.astype("float32")]
            )
            data = _tiff(stack, request.bbox, "float32")
            return data, self._provenance("sentinel-2-l2a", start, end, "leastCC", sources, data, provider)

        async def copernicus():
            data, provenance = await CDSEClient.multispectral_data(self, request, scene)
            return data, label_provenance(provenance, COPERNICUS)

        result, _ = await self._run(True, copernicus, backup)
        return result

    async def farm_indices(self, request: ImageRequest, scene: Scene, evalscript: str) -> bytes:
        """Farm health raster (NDVI, NDMI, clear mask as a 3-band float GeoTIFF) with backup providers."""

        def backup(provider):
            values, mask, _, _, _ = self._optical_backup(
                provider, request, scene, ("B04", "B08", "B11"), request.width, request.height
            )
            b04, b08, b11 = (np.nan_to_num(values[b]) for b in ("B04", "B08", "B11"))
            with np.errstate(divide="ignore", invalid="ignore"):
                ndvi = np.where(b08 + b04 == 0, 0, (b08 - b04) / (b08 + b04))
                ndmi = np.where(b08 + b11 == 0, 0, (b08 - b11) / (b08 + b11))
            return _tiff(np.stack([ndvi, ndmi, mask.astype("float32")]), request.bbox, "float32")

        async def copernicus():
            data, _ = await CDSEClient._process(self, request, scene, evalscript, "image/tiff")
            return data

        result, _ = await self._run(True, copernicus, backup)
        return result

    # ---- radar
    async def sar_data(self, request: ImageRequest, scene: Scene):
        def backup(provider):
            vv, vh, mask, sources, start, end = self._sar_backup(
                request, scene, request.width, request.height
            )
            raster = _fingerprint([np.nan_to_num(vv), np.nan_to_num(vh), mask.astype("float32")], request.bbox)
            return (
                vv,
                vh,
                mask,
                self._provenance("sentinel-1-grd", start, end, "mostRecent", sources, raster, provider),
            )

        async def copernicus():
            vv, vh, mask, provenance = await CDSEClient.sar_data(self, request, scene)
            return vv, vh, mask, label_provenance(provenance, COPERNICUS)

        result, _ = await self._run(False, copernicus, backup)
        return result

    async def sar_image(self, request: ImageRequest, scene: Scene, native: bool = False):
        def backup(provider):
            width, height = native_size(request.bbox) if native else (request.width, request.height)
            with overview_tolerance(PREVIEW_OVERVIEW_TOLERANCE if request.preview else 1.0):
                vv, vh, mask, sources, start, end = self._sar_backup(
                    request, scene, width, height, "bilinear"
                )
            data = sharpen_png(_png(sar_rgba(vv, vh, mask)))
            return data, self._provenance("sentinel-1-grd", start, end, "mostRecent", sources, data, provider)

        async def copernicus():
            data, provenance = await CDSEClient.sar_image(self, request, scene)
            return data, label_provenance(provenance, COPERNICUS)

        if native:
            order = [p for p in provider_order(False) if p != COPERNICUS] + [COPERNICUS]
            return (await self._run(False, copernicus, backup, order))[0]
        result, _ = await self._run(False, copernicus, backup)
        return result
