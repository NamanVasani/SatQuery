"""The light server (SATQUERY_LIGHT_SERVER=1): saved real results for a few ready places, never a heavy run.

Why: a free host gives the whole app 512 MB of memory, and one live satellite check needs up to 1.4 GB. There
the pages work as always (accounts, reports, PDFs, country search), but every satellite check is answered with
an answer recorded from a real run on the full version (scripts/record_ready.py), or refused with REFUSAL.

* Only the routes in LIVE run; everything else under /api/ is a recording or a refusal. A new route is
  therefore refused here until somebody measures it and adds it to LIVE.
* The check happens in the middleware, before the route, its quota count or any download.
* Recordings are files sent straight from disk (JSON is stored gzipped); only the small index is in memory.
* Off (the default), nothing here runs and the full version behaves exactly as before.
"""

from __future__ import annotations

import asyncio
import gc
import io
import json
import re
from functools import lru_cache
from pathlib import Path
from urllib.parse import parse_qsl

from fastapi import Request
from fastapi.responses import FileResponse, JSONResponse, Response

from .client_address import client_address
from .config import get_settings

READY_DIR = Path(__file__).resolve().parent / "ready_data"
REFUSAL = "This free server shows ready examples only. Pick one of the ready places above."
# A saved report holds up to four recorded pictures (under 1.5 MB each); a 100 MB one would end the server.
MAX_REPORT = 16 * 1024 * 1024
MAX_BODY = 4 * 1024 * 1024  # the largest real request (a country outline) is well under this

# Measured on 27 December 2026 (memory added to the 123 MB of the idle API): places search +6, regions +0,
# usual rain +38, question routing without its farmland and river search under +45, all others about 0.
# Not here on purpose: night lights (a whole country adds 200 to 300 MB), the crop atlas (up to 270), the crop
# model card (115: it loads the model), and My places (reading the list starts its due checks).
LIVE = tuple(
    re.compile(pattern)
    for pattern in (
        r"(GET|POST) /api/auth/(captcha|signup|login|logout|me)",
        r"(GET|POST|PUT|DELETE) /api/reports(/.*)?",
        r"(GET|DELETE) /api/admin/users(/\d+)?",
        r"(GET|PUT) /api/admin/(imagery-providers|satellite-key|satellite-key/expiry)",
        r"GET /api/places/(search|regions/[A-Za-z]+)",
        r"GET /api/runs/[^/]+",
        r"GET /api/nightlights/status",
        r"GET /api/flood-risk/(model|season)",
        r"GET /api/monsoon/latest",
        r"POST /api/ask/route",
    )
)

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


def on() -> bool:
    return get_settings().satquery_light_server


def flag() -> dict:
    """Added to the sign-in answers, so the pages know at once. Empty on the full version."""
    return {"light": True} if on() else {}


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
    return JSONResponse({"detail": REFUSAL}, status_code=503)


def _recorded(key: str) -> Response | None:
    found = index()["answers"].get(key)
    if found is None:
        return None
    headers = {**found.get("headers", {}), "X-SatQuery-Saved": found["on"]}
    if found.get("gzip"):
        headers["Content-Encoding"] = "gzip"
    return FileResponse(READY_DIR / found["file"], media_type=found["type"], headers=headers)


async def answer(request: Request) -> Response | None:
    """The light server's answer to a request, or None when the normal route may run."""
    method, path = request.method, request.url.path
    if not path.startswith("/api/") or method == "OPTIONS":
        return None
    if method == "GET" and path == "/api/ready":
        return JSONResponse({"places": index()["places"]})
    if method == "GET" and path == "/api/satellite/status":
        return JSONResponse(
            {"ok": True, "state": "ready", "message": "This server shows saved real results."}
        )
    body = None
    length = request.headers.get("content-length", "")
    if path.startswith("/api/reports") and method in ("PUT", "POST"):
        if not length.isdecimal() or int(length) > MAX_REPORT:
            return JSONResponse({"detail": "This report is too large to save"}, status_code=413)
    if method == "POST" and path in KEY_FIELDS:
        if not length.isdecimal() or int(length) > MAX_BODY:
            return refusal()
        try:
            body = json.loads(await request.body())
        except ValueError:
            return refusal()
    saved = _recorded(request_key(method, path, request.url.query, body))
    if saved is not None:
        return saved
    if any(pattern.fullmatch(f"{method} {path}") for pattern in LIVE):
        return None
    return refusal()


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
    from .providers import release_free_memory

    try:
        return render(report, light_pictures(images))
    finally:
        gc.collect()
        release_free_memory()


PDF_ROUTE = re.compile(r"POST /api/reports/pdf|GET /api/reports/[^/]+/pdf")


class PdfSlot:
    """One report PDF at a time. The middleware takes the slot before the request body or any saved picture is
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


async def run_route(request: Request, call_next) -> Response:
    """The normal route; a report PDF waits for the slot first (light server only)."""
    if not on() or not PDF_ROUTE.fullmatch(f"{request.method} {request.url.path}"):
        return await call_next(request)
    user = getattr(request.state, "user", None)
    person = f"user:{user['id']}" if isinstance(user, dict) else f"client:{client_address(request)}"
    return await PDF_SLOT.run(person, lambda: call_next(request))
