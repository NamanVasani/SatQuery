"""The light server (SATQUERY_LIGHT_SERVER=1): a small free host. A few light checks run live for any place, one at
a time; every other satellite check is a saved real result for a few ready places.

Why: a free host gives the whole app 512 MB of memory and a tenth of a processor, and most live checks need up to
1.4 GB. There the pages work as always (accounts, reports, PDFs, country search). A satellite check is answered with
an answer recorded from a real run on the full version (scripts/record_ready.py) when there is one; else it runs if
it is in LIVE_CHECKS; else it is refused with REFUSAL.

* Only the routes in LIVE, LIVE_CHECKS and EXTRAS run; everything else under /api/ is a recording or a refusal. A new
  route is therefore refused here until somebody measures it and adds it.
* The check happens in the middleware, before the route, its quota count or any download.
* Live checks and report PDFs share one place in the line (heavy_work.QUEUE): never two of them at once.
* Recordings are files sent straight from disk (JSON is stored gzipped); only the small index is in memory.
* Off (the default), nothing here runs and the full version behaves exactly as before.
"""

from __future__ import annotations

import asyncio
import contextlib
import gc
import io
import json
import os
import re
import sys
import threading
from functools import lru_cache
from pathlib import Path
from urllib.parse import parse_qsl

from fastapi import HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response

from . import crop_atlas
from .config import get_settings

READY_DIR = Path(__file__).resolve().parent / "ready_data"
REFUSAL = (
    "This check needs the full version of SatQuery. On this free version, pick one of the ready places "
    "to see its saved real result."
)
# A saved report holds up to four recorded pictures (under 1.5 MB each); a 100 MB one would end the server.
MAX_REPORT = 16 * 1024 * 1024
MAX_BODY = 4 * 1024 * 1024  # any other request; the largest real one (a country outline) is well under this

# Measured on 27 December 2026 (memory added to the 123 MB of the idle API): places search +6, regions +0,
# usual rain +38, question routing without its farmland and river search under +45, all others about 0.
# Not here on purpose: the crop model card (115: it loads the model) and My places (reading the list starts its due
# checks).
LIVE = tuple(
    re.compile(pattern)
    for pattern in (
        r"(GET|POST) /api/auth/(captcha|signup|login|logout|me)",
        r"(GET|POST|PUT|DELETE) /api/reports(/.*)?",
        r"(GET|DELETE) /api/admin/users(/\d+)?",
        r"(GET|PUT) /api/admin/(imagery-providers|satellite-key|satellite-key/expiry)",
        r"GET /api/places/(search|regions/[A-Za-z]+)",
        r"(GET|DELETE) /api/runs/[^/]+",
        r"GET /api/runs/[^/]+/result",
        r"POST /api/satellite/search",
        r"GET /api/crop-atlas/options",
        r"GET /api/nightlights/status",
        r"GET /api/flood-risk/(model|season)",
        r"GET /api/monsoon/latest",
        r"POST /api/ask/route",
    )
)

# Satellite checks that run live for any place: route -> the pages that use it. Each was measured in a container with
# 512 MB and a tenth of a processor, the whole app in it (28 Dec 2026).
LIVE_CHECKS: dict[str, tuple[str, ...]] = {
    "/api/flood-risk/area": ("/flood-risk",),
    "/api/nightlights/analyze": ("/night-lights",),
    "/api/analysis/flood-check": ("/flood", "/monsoon"),
    "/api/analysis/question": ("/analysis",),
    "/api/analysis/change": ("/change",),
    "/api/analysis/farm-health": ("/farm",),
    "/api/crop-map/area": ("/crop-type",),
    "/api/analysis/landcover": ("/landcover",),
    "/api/analysis/sar": ("/radar",),
    "/api/crop-atlas/analyse": ("/crop-atlas",),
    "/api/nightlights/country": ("/night-lights",),
    "/api/cityreport/build": ("/city-report",),
}
# Pictures and small extras that belong to those checks: same line, same limits, but not a check of their own.
EXTRAS = (
    "/api/satellite/image",
    "/api/satellite/sar-image",
    "/api/analysis/optical-sar",
    "/api/analysis/scene-question",
    "/api/infrastructure/history",
    "/api/cityreport/pdf",
)
PER_OWNER = 6
# Pictures and the other extras have a daily number of their own: this many for each check a person may run
# (a before/after comparison needs five).
EXTRAS_PER_CHECK = 6
EXTRAS_PER_MINUTE = 30
WAIT_SECONDS = 280  # for a turn
RUN_SECONDS = 280
# Seconds. The page asks how it is going, so nothing waits in silence.
LONG_RUNS = {"/api/cityreport/build": 600, "/api/analysis/change": 420, "/api/analysis/sar": 420}
# Pictures and maps are made this wide and high here (the full version: 1920). A square of about 10 km loses
# nothing by it: Sentinel-2 itself has 10 m pixels.
SIZE = 1024
CROP_SIDE = 180  # crop map: squares per side (the full version: 300). The model is the slow part here.
REASON_CELLS = 400  # flood risk: cells used for the average reasons
KEPT_MB = 8  # finished answers kept in memory, for each of these checks

# What makes two requests the same question, besides the area. Everything else the pages send (country, picture
# size, cloud limit of a chosen picture) does not change which recording answers it.
_DATES = ("date_from", "date_to")
KEY_FIELDS: dict[str, tuple[str, ...]] = {
    "/api/satellite/search": (*_DATES, "max_cloud_cover"),
    "/api/satellite/image": ("scene_id", "render", "native", "preview"),
    "/api/satellite/sar-image": ("scene_id", "native", "preview"),
    "/api/analysis/question": (*_DATES, "scene_id", "question_id"),
    "/api/analysis/change": ("before_from", "before_to", "after_from", "after_to", "index"),
    "/api/analysis/sar": (*_DATES, "question_id"),
    "/api/analysis/optical-sar": _DATES,
    "/api/analysis/landcover": _DATES,
    "/api/analysis/scene-question": (*_DATES, "question"),
    "/api/analysis/farm-health": ("months",),
    "/api/analysis/flood-check": ("date_to",),
    "/api/infrastructure/history": ("year_from", "year_to"),
    "/api/flood-risk/area": (),
    "/api/crop-map/area": ("year",),
    "/api/crop-atlas/analyse": ("crop", "country"),
    "/api/nightlights/analyze": ("start_year", "end_year", "monthly_year"),
    "/api/nightlights/country": ("country", "start_year", "end_year", "monthly_year"),
    "/api/cityreport/start": ("year_a", "year_b"),
    "/api/cityreport/pdf": ("year_a", "year_b"),
}


OUTLINES = re.compile(r"/api/crop-atlas/geo/([A-Za-z]{3})/(adm1|adm2)")


def on() -> bool:
    return get_settings().satquery_light_server


def flag() -> dict:
    """Added to the sign-in answers, so the pages know at once. Empty on the full version."""
    return {"light": True, "live": sorted({page for pages in LIVE_CHECKS.values() for page in pages})} if on() else {}


def tune() -> None:
    """Once at the start, light server only: map reads that fit a small machine. GDAL alone would otherwise keep up
    to 5% of the HOST's memory in map blocks, whatever the limit of this container is."""
    if on():
        os.environ["GDAL_CACHEMAX"] = "16"  # MB
        # Each open map file otherwise gets 25 MB of read buffer of its own, and all together 16 MB more.
        os.environ["VSI_CACHE_SIZE"] = "2000000"
        os.environ["CPL_VSIL_CURL_CACHE_SIZE"] = "8000000"
        # Several threads waiting for each other burn a tenth of a processor on nothing.
        os.environ["OMP_NUM_THREADS"] = "1"
        os.environ["OMP_WAIT_POLICY"] = "PASSIVE"
        # LightGBM alone is 7 MB; the scikit-learn it loads beside itself when it can is 57 MB, and unused here.
        if "lightgbm" not in sys.modules and "sklearn" not in sys.modules:
            sys.modules["sklearn"] = None  # type: ignore[assignment]
            try:
                import lightgbm  # noqa: F401
            finally:
                del sys.modules["sklearn"]
        from . import crop_world, farm_series, flood_check, models, providers

        # On the checked values, not on the visitor's text: no spelling of a request gets a larger map.
        models.MAX_SIDE = flood_check.GRID = SIZE

        # A tenth of a processor works through twelve months slowly: fewer at once, more time, and no second copy
        # of a read that is only slow because the processor is.
        farm_series.BANDS_AT_ONCE, farm_series.MONTHS_AT_ONCE = 4, 2
        crop_world.READ_BUDGET_S = 150
        providers.HEDGE_BASE_SECONDS = 60.0
        providers.WINDOWS.limit = 16 * 1024 * 1024


def _then_forget(module, name: str, kept) -> None:
    """After module.name(...) has answered, drop what it keeps in memory for a next time that never comes here."""
    ask = getattr(module, name)

    def run(*args, **kwargs):
        try:
            return ask(*args, **kwargs)
        finally:
            kept.cache_clear()

    setattr(module, name, run)


def tune_copy(known: dict) -> None:
    """In the short-lived copy that runs one check (light_run): few things at once, nothing for later, and no
    database. known: the provider settings and counters (no secret) that the API read for it."""
    from . import accounts, city_report, country_check, crop_world, flood_features, key_store, landcover_s2
    from . import light_run, nightlights, providers

    # World maps used for one look each: the outlines of all countries (30 MB) and the usual rain (53 MB).
    _then_forget(country_check, "check", country_check._country)
    _then_forget(country_check, "check_not_open_sea", country_check._world)
    _then_forget(flood_features, "monthly_rain", flood_features.climate)
    _then_forget(flood_features, "rain_grid", flood_features.climate)

    @contextlib.contextmanager
    def no_database():
        raise RuntimeError("the copy that runs a check has no database")
        yield

    accounts.connect = no_database
    key_store._read = known.get
    key_store._write = lambda *_: None
    key_store._cache.update(credentials=None)
    providers.LEAN = True
    providers.WINDOWS.limit = 0  # the disk copy is enough
    providers.SCL_LOOKAHEAD = 1  # one scene at a time, best first
    # One rule for the check and its pictures, so the pictures find the pixels the check already read.
    providers.ANALYSIS_OVERVIEW_TOLERANCE = 1.0
    crop_world.PREDICT_THREADS = landcover_s2.PREDICT_THREADS = 1
    crop_world.MAX_SIDE_PX = CROP_SIDE
    landcover_s2.PREDICT_ROWS = 20_000
    providers.prefetch_picture_bands = lambda *_: None
    # Whole countries: one year after the other.
    nightlights.PERIOD_WORKERS, nightlights.COUNTRY_DAYS_AT_ONCE = 1, 2
    nightlights.COUNTRY_LONG_SIDE = SIZE
    # City report: one part after the other (two, because the flood part waits for the rain part).
    city_report.PARTS_AT_ONCE = city_report.BANDS_AT_ONCE = city_report.SHARP_AT_ONCE = 2
    city_report.SCENES_AT_ONCE = 1
    city_report.PART_WAIT = city_report.SCORE_WAIT = LONG_RUNS["/api/cityreport/build"] - 60
    city_report.FULL_HD = SIZE
    city_report._REPORTS = light_run.Shelf("city")  # "Download PDF" is another copy


def give_back() -> None:
    """After every live check: drop its models, maps and pictures. Kept for the next visitor they add up to over
    300 MB; loading them again takes a few seconds."""
    from . import crop_world, flood_risk, providers, worldcover

    providers.WINDOWS.clear()
    worldcover._CACHE.clear()
    for kept in (flood_risk.load_model, crop_world.load_model, crop_world.prior_grids):
        kept.cache_clear()
    gc.collect()


def may_run(method: str, path: str) -> bool:
    return method == "POST" and (path in LIVE_CHECKS or path in EXTRAS)


def run_seconds(path: str) -> int:
    return LONG_RUNS.get(path, RUN_SECONDS)


def _box(body: dict) -> str:
    raw = body.get("bbox") or [body.get(side) for side in ("west", "south", "east", "north")]
    try:
        return ",".join(f"{float(v):.4f}" for v in raw)
    except (TypeError, ValueError):
        return ""


def request_key(method: str, path: str, query: str = "", body: object = None) -> str:
    """One text per question, the same for the recorder and the server."""
    if method == "GET":
        return " ".join(["GET", path, *(f"{k}={v}" for k, v in sorted(parse_qsl(query)))])
    if path not in KEY_FIELDS or not isinstance(body, dict):
        return f"{method} {path}"
    parts = [method, path, _box(body)]
    for name in KEY_FIELDS[path]:
        value = body.get(name)
        if value is None or value is False or value == "true_color":
            continue
        if isinstance(value, float) and value.is_integer():
            value = int(value)
        parts.append(f"{name}={' '.join(str(value).split()).casefold()}")
    return " ".join(part for part in parts if part)


@lru_cache
def index() -> dict:
    """{"places": [...], "answers": {request key: {"file", "type", "gzip", "headers", "on"}}}"""
    try:
        return json.loads((READY_DIR / "index.json").read_text())
    except FileNotFoundError:
        return {"places": [], "answers": {}}


def refusal() -> JSONResponse:
    return JSONResponse({"detail": REFUSAL, "code": "ready_only"}, status_code=503)


def _recorded(key: str) -> Response | None:
    found = index()["answers"].get(key)
    if found is None:
        return None
    headers = {**found.get("headers", {}), "X-SatQuery-Saved": found["on"]}
    if found.get("gzip"):
        headers["Content-Encoding"] = "gzip"
    return FileResponse(READY_DIR / found["file"], media_type=found["type"], headers=headers)


def _too_much(request: Request) -> Response | None:
    """Every request says how long it is before a byte of it is read, whatever its route: a long one, or one that
    does not say, would fill this server's memory."""
    reports = request.url.path.startswith("/api/reports")
    length = request.headers.get("content-length", "0")  # neither header = no body at all (HTTP/1.1)
    if "transfer-encoding" in request.headers or not length.isdecimal():
        return JSONResponse({"detail": "This request does not say how long it is."}, status_code=411)
    if int(length) > (MAX_REPORT if reports else MAX_BODY):
        detail = "This report is too large to save" if reports else "This request is too large."
        return JSONResponse({"detail": detail}, status_code=413)
    return None


async def answer(request: Request) -> Response | None:
    """The light server's answer to a request, or None when the normal route may run."""
    method, path = request.method, request.url.path
    if not path.startswith("/api/") or method == "OPTIONS":
        return None
    if method == "GET" and path == "/api/ready":
        return JSONResponse({"places": index()["places"]})
    if method == "GET" and path == "/api/satellite/status":
        return JSONResponse({"ok": True, "state": "ready", "message": "This free version is working."})
    body = None
    if (too_much := _too_much(request)) is not None:
        return too_much
    if method == "POST" and path in KEY_FIELDS:
        try:
            body = json.loads(await request.body())
        except ValueError:
            return refusal()
    saved = _recorded(request_key(method, path, request.url.query, body))
    if saved is not None:
        return saved
    if method == "GET" and (outline := OUTLINES.fullmatch(path)):
        file = crop_atlas.DATA_DIR / "geo" / f"{outline[1].upper()}_{outline[2]}.json"
        if file.is_file():  # straight from disk: up to 1 MB each
            return FileResponse(file, media_type="application/json", headers={"Cache-Control": "private, max-age=86400"})
    if any(pattern.fullmatch(f"{method} {path}") for pattern in LIVE):
        return None
    return None if may_run(method, path) else refusal()


def light_pictures(images: list[tuple[str, str, bytes]]) -> list[tuple[str, str, bytes]]:
    """Report pictures as JPEG at their full size. A PDF takes a JPEG as it is; a PNG is unpacked several times
    over (about 30 MB more for each Full HD map), which this small server has no room for."""
    from PIL import Image

    small = []
    for name, kind, data in images:
        if kind == "image/png":
            with Image.open(io.BytesIO(data)) as picture:
                picture = picture.convert("RGBA")
                page = Image.new("RGB", picture.size, "white")
                page.paste(picture, mask=picture.getchannel("A"))
            out = io.BytesIO()
            page.save(out, "JPEG", quality=85, subsampling=0)
            kind, data = "image/jpeg", out.getvalue()
        small.append((name, kind, data))
    return small


def small_pdf(render, report: dict, images: list[tuple[str, str, bytes]]) -> bytes:
    """A report PDF with its memory handed back afterwards (one at a time: PdfSlot)."""
    from . import heavy_work
    from .providers import release_free_memory

    try:  # carry: the run keeps its place until this thread is done, even when the visitor has gone
        return heavy_work.carry(lambda: render(report, light_pictures(images)))()
    finally:
        gc.collect()
        release_free_memory()


PDF_ROUTE = re.compile(r"POST /api/reports/pdf|GET /api/reports/[^/]+/pdf")


class PdfSlot:
    """One report PDF at a time, and none beside a live check. The middleware takes the slot before the request body or any saved picture is
    read, and waits without holding a thread, so other requests go on as usual."""

    WAIT_SECONDS = 15.0
    WAITING = 3  # people waiting; one more is told to come back
    RETRY_SECONDS = 20

    def __init__(self) -> None:
        self.free = asyncio.Semaphore(1)
        self.people: set = set()  # who has a PDF being made or waiting

    async def run(self, person, make) -> Response:
        if person in self.people:
            return self.busy("Your last PDF is still being made. Try again in a moment.")
        if len(self.people) > self.WAITING:
            return self.busy("Other PDFs are being made right now. Try again in a moment.")
        self.people.add(person)
        try:
            try:
                await asyncio.wait_for(self.free.acquire(), self.WAIT_SECONDS)
            except asyncio.TimeoutError:
                return self.busy("Other PDFs are being made right now. Try again in a moment.")
            try:
                return await make()
            finally:
                self.free.release()
        finally:
            self.people.discard(person)

    def busy(self, detail: str) -> JSONResponse:
        return JSONResponse(
            {"detail": detail}, status_code=503, headers={"Retry-After": str(self.RETRY_SECONDS)}
        )


PDF_SLOT = PdfSlot()


async def run_route(request: Request, call_next, refund=None) -> Response:
    """The normal route. On the light server a live check or a report PDF first waits for the one place in the line."""
    if not on():
        return await call_next(request)
    from . import heavy_work, light_run  # the first imports this module

    check = may_run(request.method, request.url.path)

    async def in_turn() -> Response:
        try:
            async with heavy_work.slot():
                if check and light_run.ready():
                    return await light_run.run(request)
                return await call_next(request)
        except HTTPException as problem:  # the line is full, or the wait or the run was too long
            return JSONResponse({"detail": problem.detail}, problem.status_code, headers=problem.headers)

    if check:
        run_id = request.headers.get(heavy_work.RUN_HEADER, "")
        if not (light_run.ready() and request.headers.get(light_run.POLL_HEADER) and heavy_work.RUN_ID.match(run_id)):
            return await in_turn()
        await request.body()
        heavy_work.forget(request, run_id)  # the background run takes this id over

        async def work() -> Response:
            answer = await in_turn()
            if refund and heavy_work.was_refused():
                refund(request)
            return answer

        try:
            heavy_work.later(request, run_id, work)
        except HTTPException as problem:
            return JSONResponse({"detail": problem.detail}, problem.status_code, headers=problem.headers)
        return JSONResponse({"run": run_id}, status_code=202)
    if PDF_ROUTE.fullmatch(f"{request.method} {request.url.path}"):
        return await PDF_SLOT.run(heavy_work.owner_of(request), in_turn)
    return await call_next(request)
