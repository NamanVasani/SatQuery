import asyncio
import hmac
import base64
from pathlib import Path
from collections import defaultdict, deque
from ipaddress import ip_address
import math
import re
import time
import json
from typing import Literal
import httpx
import numpy as np
from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse
from rasterio.errors import RasterioIOError
from rasterio.io import MemoryFile
from starlette.concurrency import run_in_threadpool
from .landcover import analyze_rgb
from . import cache_limits
from . import crop_type
from . import crop_atlas
from . import country_regions
from .upload_change import analyze_pair
from .satellite_model import analyze_multispectral
from . import worldcover
from .fusion import joint_statistics
from .upload_fusion import FusionUploadSpec, analyze_uploaded_fusion
from pydantic import BaseModel, Field, model_validator, ValidationError
from .scene_question import answer_scene, class_question, caption_question
from .caption import caption_image
from .vqa import answer_image, validate_question as validate_vqa_question
from .grounding import target_class, ground_mask
from .change_vqa import answer_pair as answer_change_pair, normalize_question as validate_change_question
from .performance import processing_calls, peak_rss_mib
from .api_docs import api_docs
from .optical_questions import INDEX_ONLY, built_change_masks, measure_bands, optical_question_id
from .optical_questions import QUESTIONS as OPTICAL_QUESTIONS
from .optical_questions import limitations as optical_limitations
from .sar_questions import LABELS as SAR_LABELS
from .sar_questions import apply_dry_land_check, despeckle, dry_land_check, sar_limitations, sar_measure, sar_target
from .sar_questions import vegetation_check
from . import cdse as cdse_messages
from . import sar_change
from . import key_store
from .account_routes import _admin as admin_only
from typing import Optional
from datetime import date
from .imagery import metres_per_pixel
from datetime import timedelta
from .geocode import name_coordinates, search_place
from .scene_reasons import check_dates, no_scene_reason
from fastapi.exceptions import RequestValidationError
from . import accounts, demo, quota_guard
from .account_routes import MAX_REPORT_BYTES, router as account_router
from .monsoon import router as monsoon_router
from .planet_chat import router as planet_router
from .city_report import router as city_report_router
from .nightlights import router as nightlights_router
from .flood_risk import router as flood_risk_router
from .request_limits import UploadBodyLimit
from .watch_routes import router as watch_router
from . import watch
from .assistant import QuestionInterpreter, QuestionPlan, QuestionRequest
from .cdse import CDSEClient
from . import providers
from .providers import ProviderClient
from .config import Settings, get_settings
from .farm_flood_routes import router as farm_flood_router
from .infrastructure import InfrastructureClient
from .models import (
    ChangeAnalysisResponse,
    ChangeRequest,
    ImageRequest,
    IndexStatistics,
    InfrastructureFeaturesRequest,
    InfrastructureFeaturesResponse,
    InfrastructureHistoryRequest,
    InfrastructureHistoryResponse,
    RasterMetadata,
    LandcoverAnalysisResponse,
    WorldCoverReference,
    SarAnalysisRequest,
    SarAnalysisResponse,
    SarStatistics,
    Scene,
    SearchParams,
    SpectralAnalysisRequest,
    SpectralAnalysisResponse,
)

MAX_UPLOAD_BYTES = 50 * 1024 * 1024
TIFF_SIGNATURES = (b"II*\x00", b"MM\x00*", b"II+\x00", b"MM\x00+")

app = FastAPI(
    title="SatQuery API",
    version="0.1.0",
    description="Local evidence-first Sentinel-2, Sentinel-1 and raster analysis",
    docs_url=None,
    redoc_url=None,
)
settings = get_settings()
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.origins,
    allow_methods=["GET", "POST", "PUT", "DELETE"],
    allow_headers=["Content-Type", accounts.CSRF_HEADER, "X-Report-Date"],
    allow_credentials=True,
    expose_headers=["X-SatQuery-Provenance", "X-SatQuery-Demo", "Content-Disposition"],
)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver"])
app.add_middleware(UploadBodyLimit, max_bytes=MAX_UPLOAD_BYTES + 1024 * 1024)
request_times: dict[tuple[str, str], deque[float]] = defaultdict(deque)
landcover_jobs = asyncio.Semaphore(1)
# Same scene + same box = same answer: repeat land-cover requests return instantly.
landcover_results: dict = {}
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'; base-uri 'none'",
    "Cross-Origin-Resource-Policy": "same-site",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    "Cache-Control": "no-store",
}


def _demo_cors(request: Request, response):
    """Demo replies return before CORSMiddleware runs, so add its CORS headers here."""
    origin = request.headers.get("origin")
    if origin and origin in settings.origins:
        response.headers["Access-Control-Allow-Origin"] = origin
        response.headers["Access-Control-Allow-Credentials"] = "true"
        response.headers["Access-Control-Expose-Headers"] = "X-SatQuery-Provenance, X-SatQuery-Demo"
        response.headers["Vary"] = "Origin"
    return response


PUBLIC_API = frozenset(
    {"/api/auth/login", "/api/auth/signup", "/api/auth/logout", "/api/auth/me", "/api/monsoon/latest", "/api/watch/run-due"}
)
CSRF_EXEMPT = frozenset({"/api/auth/login", "/api/auth/signup", "/api/auth/logout"})


async def authorize(request: Request) -> JSONResponse | None:
    """Require a signed-in user for the API (not in demo mode) and a CSRF token on writes."""
    request.state.user = None
    if settings.satquery_demo or not settings.auth_required:
        return None
    session = await run_in_threadpool(accounts.session_user, request.cookies.get(accounts.SESSION_COOKIE))
    path = request.url.path
    if session is None:
        if path in PUBLIC_API:
            return None
        return JSONResponse({"detail": "Please sign in."}, status_code=401)
    request.state.user, request.state.csrf = session
    if request.method in {"POST", "PUT", "PATCH", "DELETE"} and path not in CSRF_EXEMPT:
        sent = request.headers.get(accounts.CSRF_HEADER, "")
        if not hmac.compare_digest(sent.encode(), request.state.csrf.encode()):
            return JSONResponse(
                {"detail": "Your session check failed. Refresh the page and try again."}, status_code=403
            )
    return None


# Each signed-in person may start this many satellite analyses per minute (each one spends Copernicus quota).
USER_ANALYSIS_PER_MINUTE = 10
user_request_times: dict[str, deque[float]] = defaultdict(deque)
# Per-person daily count (setting USER_DAILY_ANALYSES; 0 = off): key -> (UTC day, analyses started).
user_daily_counts: dict[str, tuple[str, int]] = {}


def user_rate_limit(request: Request, client: str) -> JSONResponse | None:
    """Per-user limit on analysis requests (falls back to the client address when nobody is signed in)."""
    path = request.url.path
    if request.method != "POST" or "/analysis/" not in path or path.endswith("/plan"):
        return None
    user = getattr(request.state, "user", None)
    key = f"user:{user['id']}" if isinstance(user, dict) and "id" in user else f"client:{client}"
    now = time.monotonic()
    bucket = user_request_times[key]
    while bucket and bucket[0] < now - 60:
        bucket.popleft()
    if len(bucket) >= USER_ANALYSIS_PER_MINUTE:
        wait = max(1, math.ceil(60 - (now - bucket[0])))
        return JSONResponse(
            {
                "detail": f"You have started {USER_ANALYSIS_PER_MINUTE} analyses in the last minute, which is the "
                f"limit. Please wait {wait} seconds and try again."
            },
            status_code=429,
            headers={"Retry-After": str(wait)},
        )
    daily = get_settings().user_daily_analyses
    is_admin = isinstance(user, dict) and user.get("is_admin")
    if daily > 0 and not is_admin:
        today = time.strftime("%Y-%m-%d", time.gmtime())
        day, used = user_daily_counts.get(key, (today, 0))
        if day != today:
            used = 0
        if used >= daily:
            return JSONResponse(
                {
                    "detail": f"You have used today's {daily} satellite analyses on this free server. "
                    "Please come back tomorrow (the count resets at midnight UTC)."
                },
                status_code=429,
                headers={"Retry-After": "3600"},
            )
        user_daily_counts[key] = (today, used + 1)
    bucket.append(now)
    return None


@app.middleware("http")
async def local_security(request: Request, call_next):
    """Allow only local clients and trusted hosts."""
    client = request.client.host if request.client else ""
    try:
        is_local = ip_address(client).is_loopback
    except ValueError:
        is_local = client == "testclient"
    if settings.local_only and not is_local:
        return JSONResponse({"detail": "Local access only"}, status_code=403)
    origin = request.headers.get("origin")
    if (
        request.method in {"POST", "PUT", "PATCH", "DELETE"}
        and origin
        and origin not in settings.origins
        and origin != str(request.base_url).rstrip("/")
    ):
        return JSONResponse({"detail": "Browser origin is not allowed"}, status_code=403)
    if request.url.path.startswith("/api/uploads/"):
        length = request.headers.get("content-length")
        if length and (not length.isdecimal() or int(length) > MAX_UPLOAD_BYTES + 1024 * 1024):
            return JSONResponse({"detail": "Upload request exceeds the 50 MiB file limit"}, status_code=413)
    if request.url.path.startswith("/api/reports"):
        length = request.headers.get("content-length")
        if length and (not length.isdecimal() or int(length) > MAX_REPORT_BYTES):
            return JSONResponse({"detail": "This report is too large to save"}, status_code=413)
    if request.method != "OPTIONS" and request.url.path.startswith("/api/"):
        group = (
            # Every page load asks "who am I?": keep it out of the strict sign-in bucket so
            # browsing quickly never looks like a password-guessing attack.
            "session"
            if request.url.path in ("/api/auth/me", "/api/auth/logout")
            else "auth"
            if request.url.path.startswith("/api/auth/")
            else "reports"
            if request.url.path.startswith(("/api/reports", "/api/admin/"))
            else "upload"
            if "/uploads/" in request.url.path
            else "image"
            if request.url.path.endswith(("/image", "/sar-image"))
            else "planner"
            if request.url.path.endswith("/plan")
            else "analysis"
            if "/analysis/" in request.url.path
            else "search"
        )
        limit = {
            "auth": 30,
            "session": 600,
            "reports": 600,
            "upload": 60,
            "image": 300,
            "planner": 120,
            "analysis": 120,
            "search": 120,
        }[group]
        now = time.monotonic()
        bucket = request_times[(client, group)]
        while bucket and bucket[0] < now - 60:
            bucket.popleft()
        if len(bucket) >= limit:
            return JSONResponse(
                {
                    "detail": "Too many requests from this computer in the last minute. Please wait a minute and try again."
                },
                status_code=429,
                headers={"Retry-After": "60"},
            )
        bucket.append(now)
    if request.method != "OPTIONS" and request.url.path.startswith("/api/"):
        refused = await authorize(request)
        if refused is not None:
            return _demo_cors(request, refused)
        limited = user_rate_limit(request, client)
        if limited is not None:
            return _demo_cors(request, limited)
    if settings.satquery_demo and request.method == "POST" and request.url.path in demo.REPLAYED:
        try:
            body = json.loads(await request.body() or b"{}")
        except ValueError:
            body = {}
        return _demo_cors(request, demo.replay(request.url.path, body if isinstance(body, dict) else {}))
    if (
        settings.satquery_demo
        and request.method == "POST"
        and request.url.path.startswith(demo.LIVE_ONLY_PREFIXES)
    ):
        # Never mix live provider results into the recorded sample.
        return _demo_cors(
            request,
            JSONResponse({"detail": demo.NOT_IN_DEMO}, status_code=503, headers=demo.DEMO_HEADER),
        )
    return await call_next(request)


@app.middleware("http")
async def response_security(request: Request, call_next):
    """Add security headers and processing counters to every response."""
    counts = {"raster": 0}
    token = processing_calls.set(counts)
    try:
        response = await call_next(request)
    finally:
        processing_calls.reset(token)
    response.headers["X-SatQuery-Processing-Requests"] = str(counts["raster"])
    response.headers["X-SatQuery-Auth-Retries"] = str(counts.get("auth_retries", 0))
    response.headers["X-SatQuery-Peak-RSS-MiB"] = f"{peak_rss_mib():.2f}"
    for name, value in SECURITY_HEADERS.items():
        if name not in response.headers:
            response.headers[name] = value
    return response


_FRIENDLY_FIELDS = {
    "west": "west edge",
    "east": "east edge",
    "south": "south edge",
    "north": "north edge",
    "date_from": "start date",
    "date_to": "end date",
    "question": "question",
    "width": "picture size",
    "height": "picture size",
    "max_cloud_cover": "cloud limit",
}
_FRIENDLY_TEXT = {
    "Bounding box must satisfy west < east and south < north": "The area box is empty or flipped. Draw the area again.",
    "date_from must be on or before date_to": "The start date is after the end date. Swap them.",
    "Observation window cannot exceed 366 days": "Pick a date range of one year or less.",
    "Area of interest cannot exceed 2 degrees per axis": "The area is too big: keep it under about 220 km "
    "(2 degrees) on each side. Zoom in or pick a city instead of a whole country.",
    "width and height must be 256, 512, 1024, 1080 or 1920": "Picture size must be 1920 (Full HD).",
}


def friendly_validation(errors: list) -> list[dict]:
    """Plain-English validation messages (never echoing the raw input back)."""
    friendly = []
    for error in errors:
        message = str(error.get("msg", "")).removeprefix("Value error, ")
        field = next((str(part) for part in reversed(error.get("loc", ())) if isinstance(part, str)), "")
        name = _FRIENDLY_FIELDS.get(field, field.replace("_", " ") or "request")
        kind = str(error.get("type", ""))
        if message in _FRIENDLY_TEXT:
            message = _FRIENDLY_TEXT[message]
        elif kind == "missing":
            message = f"The {name} is missing."
        elif kind.startswith(("greater_than", "less_than")):
            message = f"The {name} is outside the allowed range."
        elif kind == "string_too_short":
            message = f"The {name} is too short."
        elif kind == "string_too_long":
            message = f"The {name} is too long (500 characters at most)."
        elif kind.startswith(("date", "datetime")):
            message = f"The {name} is not a valid date (use YYYY-MM-DD)."
        elif kind in ("float_parsing", "int_parsing", "float_type", "int_type"):
            message = f"The {name} must be a number."
        elif kind in ("literal_error", "enum"):
            message = f"That {name} is not one of the supported choices."
        friendly.append({"loc": list(error.get("loc", ())), "msg": message, "type": kind})
    return friendly


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    """Return friendly validation messages without the raw input."""
    return JSONResponse({"detail": friendly_validation(exc.errors())}, status_code=422)


@app.exception_handler(Exception)
async def unexpected_error(request: Request, exc: Exception):
    # Do not return provider URLs, credentials or native raster/runtime errors.
    """Return a generic error instead of leaking internal details."""
    return JSONResponse(
        {"detail": "The local service could not complete this request. Check the server log and retry."},
        status_code=500,
        headers=SECURITY_HEADERS,
    )


app.include_router(account_router)
app.include_router(watch_router)
app.include_router(farm_flood_router)
app.include_router(planet_router)
app.include_router(monsoon_router)
app.include_router(nightlights_router)
app.include_router(city_report_router)
app.include_router(flood_risk_router)
accounts.seed_admin_from_env()


async def service(config: Settings = Depends(get_settings)) -> CDSEClient:
    """Return the shared satellite client (Copernicus with automatic backup providers)."""
    if not hasattr(app.state, "cdse"):
        app.state.cdse = ProviderClient(config)
    return app.state.cdse


async def interpreter_service(config: Settings = Depends(get_settings)) -> QuestionInterpreter:
    """Return a question interpreter for the current settings."""
    return QuestionInterpreter(config)


@app.post("/api/analysis/plan", response_model=QuestionPlan)
async def plan_question(
    request: QuestionRequest, interpreter: QuestionInterpreter = Depends(interpreter_service)
):
    """Turn a question into an analysis plan."""
    try:
        if request.context_index:
            return await interpreter.plan(request.question, context_index=request.context_index)
        return await interpreter.plan(request.question)
    except HTTPException as exc:
        hint = page_hint(request.question) if exc.status_code == 422 and isinstance(exc.detail, str) else ""
        if hint:
            raise HTTPException(422, f"{exc.detail} {hint}") from exc
        raise


# Questions AI Query cannot plan, but another page answers: point people there (deep QA P14).
PAGE_HINTS = (
    (
        re.compile(r"\b(ships?|boats?|vessels?|tankers?|oil[ -]?(spill|slick))\b", re.I),
        "Tip: open SAR Radar and pick the ships or oil-slick question for a sea area.",
    ),
    (
        re.compile(
            r"\bflood(ed|ing|s)?\b.*\b(now|today|this week|latest|currently)\b|\bis .* flooded\b", re.I
        ),
        "Tip: open Flood check to compare the latest radar picture with the dry season.",
    ),
    (
        re.compile(r"\b(night ?lights?|electricity|blackouts?|power cut)\b", re.I),
        "Tip: open Night lights for brightness at night over the years.",
    ),
    (
        re.compile(r"\b(crop type|which crop|what crop|wheat|mustard|sugarcane)\b", re.I),
        "Tip: open Crop type and click a field in India.",
    ),
    (
        re.compile(r"\b(flood risk|likely to flood|chance of flood)\b", re.I),
        "Tip: open Flood risk (sample regions in India).",
    ),
)


def page_hint(question: str) -> str:
    """A pointer to the page that answers this kind of question, or an 'ask in English' tip."""
    for pattern, hint in PAGE_HINTS:
        if pattern.search(question):
            return hint
    letters = [c for c in question if c.isalpha()]
    if letters and sum(1 for c in letters if c.isascii()) < len(letters) / 2:
        return "Tip: AI Query understands English questions, e.g. 'How green is Delhi?'."
    return ""


async def infrastructure_service() -> InfrastructureClient:
    """Return the shared infrastructure client."""
    if not hasattr(app.state, "infrastructure"):
        app.state.infrastructure = InfrastructureClient()
    return app.state.infrastructure


@app.get("/health")
async def health():
    """Report that the service is running and which features are configured."""
    return {
        "status": "ok",
        "collection": "sentinel-2-l2a",
        "credentials_configured": bool(settings.cdse_client_id and settings.cdse_client_secret),
        "demo": settings.satquery_demo,
        "auth": settings.auth_required and not settings.satquery_demo,
    }


_satellite_status: dict = {}


def _key_details(value: dict) -> dict:
    """Add the non-secret key health record (last success, expiry reminder) to a status reply."""
    record = key_store.read_status()
    days, warning = key_store.expiry_warning(record)
    return {
        **value,
        "last_success": record.get("last_success"),
        "last_processing_ok": record.get("last_processing_ok"),
        "processing_month": record.get("processing_month"),
        "processing_calls": record.get("processing_calls", 0),
        "processing_refused": record.get("processing_refused", 0),
        "expires_on": record.get("expires_on"),
        "expires_in_days": days,
        "warning": warning,
    }


@app.get("/api/satellite/status")
async def satellite_status(client: CDSEClient = Depends(service)):
    """Check whether the Copernicus key works (cached: 5 minutes when fine, 1 minute after a failure)."""
    if settings.satquery_demo:
        return {"ok": True, "state": "demo", "message": "Demo mode uses a saved satellite run."}
    now = time.monotonic()
    if not (_satellite_status and now < _satellite_status["expires"]):
        try:
            import httpx

            async with httpx.AsyncClient() as http:
                await client.token(http)
            value = {"ok": True, "state": "ok", "message": "Copernicus satellite sign-in works."}
        except HTTPException as exc:
            state = {
                cdse_messages.AUTH_NOT_CONFIGURED: "missing",
                cdse_messages.AUTH_REJECTED: "rejected",
            }.get(exc.detail, "unavailable")
            message = exc.detail
            if state != "unavailable":
                message += " Saved reports stay available on the Reports page."
            value = {"ok": False, "state": state, "message": message}
        _satellite_status.update(value=value, expires=now + (300 if value["ok"] else 60))
    value = _satellite_status["value"]
    record = await run_in_threadpool(key_store.read_status)
    known_block = quota_guard.blocked_until()
    if value.get("ok") and (key_store.quota_blocked(record) or known_block):
        # Sign-in works but Copernicus refused the last processing call for quota, or the operator
        # configured SATELLITE_QUOTA_BLOCKED_UNTIL (sign-in still works while processing is refused).
        reset = (
            known_block.strftime("%d %B %Y").lstrip("0") if known_block else cdse_messages.quota_reset_date()
        )
        value = {
            "ok": False,
            "state": "quota",
            "message": cdse_messages.QUOTA_USED.format(reset=reset),
            "quota_blocked_until": known_block.isoformat() if known_block else None,
        }
    value = await run_in_threadpool(_with_backup, value)
    return await run_in_threadpool(_key_details, value)


def _with_backup(value: dict) -> dict:
    """When Copernicus cannot process, analyses still run through the backup providers: say so."""
    settings = providers.read_settings()
    backups = [p for p in settings["order"] if p != providers.COPERNICUS]
    value = {**value, "provider_order": settings["order"], "provider_forced": settings["force"]}
    if (
        value.get("ok")
        or settings["force"] == providers.COPERNICUS
        or not backups
        or value.get("state") == "demo"
    ):
        return value
    label = providers.PROVIDER_LABELS[settings["force"] or backups[0]]
    reason = value.get("message", "")
    if value.get("state") == "quota":
        until = value.get("quota_blocked_until")
        renews = (
            date.fromisoformat(until).strftime("%d %B %Y").lstrip("0")
            if until
            else cdse_messages.quota_reset_date()
        )
        reason = f"The free Copernicus processing allowance is used up; it renews on {renews}."
    # ok stays False (Copernicus itself is not working); backup_active tells the page analyses still run.
    return {
        **value,
        "backup_active": True,
        "backup_provider": label,
        "message": f"{reason} Analyses still work: SatQuery automatically uses the free backup "
        f"provider {label} for the same Copernicus Sentinel-1/Sentinel-2 data.",
    }


class ProviderSettings(BaseModel):
    """Admin: order in which imagery providers are tried, and an optional forced provider."""

    order: list[str]
    force: Optional[str] = None


@app.get("/api/admin/imagery-providers")
async def admin_providers(request: Request):
    """Admin: current provider order / forced provider, with names."""
    admin_only(request)
    settings = await run_in_threadpool(providers.read_settings)
    return {**settings, "labels": providers.PROVIDER_LABELS}


@app.put("/api/admin/imagery-providers")
async def admin_providers_update(update: ProviderSettings, request: Request):
    """Admin: choose the provider order or force one provider."""
    admin_only(request)
    await run_in_threadpool(providers.save_settings, update.order, update.force)
    _satellite_status.clear()
    return await admin_providers(request)


class KeyUpdate(BaseModel):
    """Admin: a new Copernicus key (client id + secret) and optional expiry date."""

    client_id: str = Field(min_length=3, max_length=200)
    client_secret: str = Field(min_length=8, max_length=500)
    expires_on: Optional[date] = None

    def __repr__(self) -> str:  # never show the secret in logs or tracebacks
        return f"KeyUpdate(client_id=…{self.client_id[-4:]}, client_secret=***)"

    __str__ = __repr__


class KeyExpiry(BaseModel):
    expires_on: Optional[date] = None


@app.get("/api/admin/satellite-key")
async def admin_key_status(request: Request, client: CDSEClient = Depends(service)):
    """Admin: Copernicus key health (never the secret itself)."""
    admin_only(request)
    status = await satellite_status(client)
    client_id, _ = client.credentials()
    record = await run_in_threadpool(key_store.read_status)
    return {
        **status,
        "client_id_hint": key_store.mask_id(client_id),
        "source": "admin" if await run_in_threadpool(key_store.stored_credentials) else "server settings",
        "last_failure": record.get("last_failure"),
        "last_failure_state": record.get("last_failure_state"),
        "updated_at": record.get("updated_at"),
        "updates_enabled": await run_in_threadpool(key_store.updates_enabled),
    }


@app.put("/api/admin/satellite-key")
async def admin_key_update(update: KeyUpdate, request: Request, client: CDSEClient = Depends(service)):
    """Admin: test a new Copernicus key with Copernicus, then save it encrypted and use it at once."""
    admin_only(request)
    if not await run_in_threadpool(key_store.updates_enabled):
        raise HTTPException(
            409,
            "Key updates from this page are switched off because SATQUERY_SECRET_KEY is not set on the server. "
            "Set it (any long random text) in the hosting secrets and restart once.",
        )
    import httpx

    client_id, client_secret = update.client_id.strip(), update.client_secret.strip()
    async with httpx.AsyncClient() as http:
        try:
            await client.fetch_token(http, client_id, client_secret)
        except HTTPException as exc:
            raise HTTPException(
                400,
                "Copernicus did not accept this key, so it was not saved. Check the client id and secret "
                "(copy them again from the Copernicus dashboard). "
                + ("" if exc.detail == cdse_messages.AUTH_REJECTED else exc.detail),
            ) from None
    await run_in_threadpool(key_store.save_credentials, client_id, client_secret, update.expires_on)
    client.forget_token()
    _satellite_status.clear()
    return await admin_key_status(request, client)


@app.put("/api/admin/satellite-key/expiry")
async def admin_key_expiry(update: KeyExpiry, request: Request, client: CDSEClient = Depends(service)):
    """Admin: set or clear the date the current key expires (for the 14-day reminder)."""
    admin_only(request)
    await run_in_threadpool(key_store.set_expiry, update.expires_on)
    return await admin_key_status(request, client)


def _cdse_client() -> CDSEClient:
    """The shared satellite client (also used by the background place watcher).

    Same object as ``service()``: Copernicus with the automatic backup providers. Building a
    plain CDSEClient here would silently switch off the backups for the whole app whenever the
    watcher or a place check happened to create the client first."""
    if not hasattr(app.state, "cdse"):
        app.state.cdse = ProviderClient(settings)
    return app.state.cdse


app.state.watch_client = _cdse_client


async def _satellite_ok() -> bool:
    """Reuse the cached key check: the watcher skips its run while the key is broken."""
    status = await satellite_status(_cdse_client())
    return bool(status.get("ok") or status.get("backup_active"))


async def _start_watcher() -> None:
    """Hourly background check of watched places (off in demo mode or with SATQUERY_WATCH=0)."""
    import os

    if settings.satquery_demo or os.environ.get("SATQUERY_WATCH", "1") == "0":
        return
    app.state.watcher = asyncio.create_task(watch.scheduler(_cdse_client, _satellite_ok))


async def _stop_watcher() -> None:
    task = getattr(app.state, "watcher", None)
    if task is not None:
        task.cancel()


app.router.on_startup.append(_start_watcher)
app.router.on_startup.append(lambda: cache_limits.start(get_settings().satquery_cache_gb))
app.router.on_shutdown.append(_stop_watcher)


@app.get("/api/places/search")
async def places_search(q: str):
    """Worldwide place search (OpenStreetMap Nominatim) or "lat, lon"; boxes are trimmed to 2 degrees."""
    places = await search_place(q)
    if places and places[0].get("kind") == "coordinates":
        places = [await name_coordinates(places[0])]
    return {"places": places}


async def no_scene(client: CDSEClient, params, mission: str = "sentinel-2"):
    """Raise 404 with the most likely plain reason that no picture was found."""
    exists = False
    if mission == "sentinel-2":
        try:
            exists = bool(await client.search(params.model_copy(update={"max_cloud_cover": 100})))
        except HTTPException:
            exists = None
    raise HTTPException(404, no_scene_reason(params, exists, mission))


@app.get("/docs", include_in_schema=False)
async def docs():
    """Serve the API docs page."""
    return api_docs(app.openapi())


@app.get("/redoc", include_in_schema=False)
async def legacy_docs():
    """Serve the API docs page at the old /redoc path."""
    return api_docs(app.openapi())


@app.post("/api/satellite/search", response_model=list[Scene])
async def search(params: SearchParams, client: CDSEClient = Depends(service)):
    """Search Sentinel-2 scenes."""
    check_dates(params)
    return await client.search(params)


@app.post("/api/satellite/image", responses={200: {"content": {"image/png": {}}}})
async def image(request: ImageRequest, client: CDSEClient = Depends(service)):
    """Return a rendered image of a searched scene."""
    scene = client.cached_scene(request.scene_id, request)
    if scene is None:
        scenes = await client.search(request)
        scene = (
            next((s for s in scenes if s.id == request.scene_id), None)
            if request.scene_id
            else (scenes[0] if scenes else None)
        )
    if scene is None:
        await no_scene(client, request)
    data, provenance = await client.image(request, scene, **({"native": True} if request.native else {}))
    return Response(
        data,
        media_type="image/png",
        headers={
            "X-SatQuery-Scene-Id": scene.id,
            "X-SatQuery-Cloud-Cover": str(scene.cloud_cover),
            "X-SatQuery-Provenance": provenance.model_dump_json(),
        },
    )


def route_question(question: str, index=None) -> tuple[str, str, float, str]:
    """Pick the analysis intent, index and threshold for a question."""
    text = question.casefold()
    if index == "ndvi" or (
        index is None
        and any(word in text for word in ("vegetation", "green", "crop", "forest", "plant", "ndvi"))
    ):
        return "vegetation", "ndvi", 0.30, "Vegetation coverage"
    if index == "ndwi" or (
        index is None and any(word in text for word in ("water", "river", "lake", "flood", "pond", "ndwi"))
    ):
        return "water", "ndwi", 0.20, "Surface-water coverage"
    if index == "ndbi" or (
        index is None
        and any(
            word in text
            for word in (
                "building",
                "built-up",
                "built up",
                "urban",
                "construction",
                "infrastructure",
                "ndbi",
            )
        )
    ):
        return "built_up", "ndbi", 0.10, "Built-up-surface indication"
    raise HTTPException(
        422,
        "This question is not supported by a verified analysis tool yet. Ask about vegetation, water, or built-up surfaces.",
    )


def summarize_index(
    values: np.ndarray, mask: np.ndarray, index: str, target_threshold: float
) -> IndexStatistics:
    """Compute statistics for index values inside the valid mask."""
    valid = values[mask]
    if valid.size == 0:
        raise HTTPException(422, "No valid pixels were available for analysis")
    return IndexStatistics(
        index=index,
        mean=round(float(np.mean(valid)), 4),
        median=round(float(np.median(valid)), 4),
        p10=round(float(np.percentile(valid, 10)), 4),
        p90=round(float(np.percentile(valid, 90)), 4),
        target_fraction=round(float(np.mean(valid > target_threshold)), 4),
        valid_fraction=round(float(mask.mean()), 4),
        target_threshold=target_threshold,
        valid_pixels=int(mask.sum()),
        total_pixels=int(mask.size),
    )


def data_quality(valid_fraction: float, *cloud_values: float) -> float:
    """Score data quality from valid pixel share and cloud cover (0 to 1)."""
    cloud_quality = 1 - (sum(cloud_values) / len(cloud_values)) / 100 if cloud_values else 1
    return round(max(0.0, min(1.0, valid_fraction * cloud_quality)), 3)


def bbox_area_km2(bbox: list[float]) -> float:
    """Approximate area of a bounding box in square kilometres."""
    west, south, east, north = bbox
    radius = 6371.0088
    return (
        radius
        * radius
        * abs(math.sin(math.radians(north)) - math.sin(math.radians(south)))
        * abs(math.radians(east - west))
    )


@app.post("/api/analysis/question", response_model=SpectralAnalysisResponse)
async def analyze_question(request: SpectralAnalysisRequest, client: CDSEClient = Depends(service)):
    """Answer a spectral question about a Sentinel-2 scene."""
    question_id = optical_question_id(request.question, request.question_id, request.analysis_index)
    check_dates(request)
    scene = client.cached_scene(request.scene_id, request)
    if scene is None:
        scenes = await client.search(request)
        scene = (
            next((item for item in scenes if item.id == request.scene_id), None)
            if request.scene_id
            else (scenes[0] if scenes else None)
        )
    if scene is None:
        await no_scene(client, request)
    if question_id in INDEX_ONLY:
        index = OPTICAL_QUESTIONS[question_id].index
        intent, index, target_threshold, label = route_question(request.question, index)
        values, mask, provenance = await client.index_data(request, scene, index)
        statistics = summarize_index(values, mask, index, target_threshold)
        statistics.target_label = OPTICAL_QUESTIONS[question_id].target_label
        percent = statistics.target_fraction * 100
        answer = f"{statistics.target_label} covers {percent:.1f}% of this area."
        if index == "ndwi":
            loose = float(np.mean(values[mask] > 0)) if mask.any() else 0.0
            if loose >= statistics.target_fraction + 0.10:
                # Turbid or green lake water often has NDWI between 0 and 0.2 (Lake Victoria: 0.07).
                answer += (
                    f" Note: up to {loose * 100:.1f}% may be muddy or green water that this test misses; "
                    "the open water question gives a second reading."
                )
    else:
        intent = OPTICAL_QUESTIONS[question_id].intent
        bands, mask, provenance = await client.band_data(request, scene)
        pixel_m = math.sqrt(bbox_area_km2(request.bbox)) * 1000 / max(request.width, request.height)
        water_reference = None
        if question_id == "vegetation":
            water_reference = await asyncio.to_thread(
                worldcover.water_reference, request.bbox, request.width
            ) if request.width == request.height else None
        statistics, answer = measure_bands(question_id, bands, mask, pixel_m, water_reference)
    return SpectralAnalysisResponse(
        intent=intent,
        question_id=question_id,
        answer=answer,
        confidence=data_quality(
            statistics.valid_fraction,
            *[source.cloud_cover for source in provenance.sources if source.cloud_cover is not None],
        ),
        scene=scene,
        provenance=provenance,
        statistics=statistics,
        limitations=optical_limitations(question_id),
    )


@app.post("/api/analysis/change", response_model=ChangeAnalysisResponse)
async def analyze_change(request: ChangeRequest, client: CDSEClient = Depends(service)):
    """Compare a spectral index between two dates."""
    check_dates(request.search_params("before"))
    check_dates(request.search_params("after"))
    before_scenes, after_scenes = await asyncio.gather(
        client.search(request.search_params("before")), client.search(request.search_params("after"))
    )
    if not before_scenes or not after_scenes:
        raise HTTPException(404, "A matching scene was not found in one or both comparison periods")
    after_scene = after_scenes[0]
    before_scene = same_season_scene(before_scenes, after_scene)
    before_request = ImageRequest(
        **request.search_params("before").model_dump(),
        width=request.width,
        height=request.height,
        scene_id=before_scene.id,
    )
    after_request = ImageRequest(
        **request.search_params("after").model_dump(),
        width=request.width,
        height=request.height,
        scene_id=after_scene.id,
    )
    if request.index == "ndbi":
        # Built-up: the same rule as the Optical built-up number (built_up_mask), not raw NDBI, which
        # swings with haze and soil moisture (Ahmedabad 2017-2026: NDBI said 10.1% of the city LOST
        # built-up land).
        (b_bands, before_mask, before_provenance), (a_bands, after_mask, after_provenance) = await asyncio.gather(
            client.band_data(before_request, before_scene), client.band_data(after_request, after_scene)
        )
        pixel_m = math.sqrt(bbox_area_km2(request.bbox)) * 1000 / max(request.width, request.height)
        before_built, after_built, gained, lost = built_change_masks(b_bands, a_bands, pixel_m)
        before, after = before_built.astype("float32"), after_built.astype("float32")
    else:
        (before, before_mask, before_provenance), (after, after_mask, after_provenance) = await asyncio.gather(
            client.index_data(before_request, before_scene, request.index),
            client.index_data(after_request, after_scene, request.index),
        )
    valid = before_mask & after_mask
    if not valid.any():
        raise HTTPException(422, "The before and after scenes have no overlapping valid pixels")
    if request.index != "ndbi":
        difference = after - before
        gained = difference > request.threshold
        lost = difference < -request.threshold
    gain = float(np.mean(gained[valid]))
    loss = float(np.mean(lost[valid]))
    stable = max(0.0, 1 - gain - loss)
    valid_fraction = float(valid.mean())
    mean_before = float(np.mean(before[valid]))
    mean_after = float(np.mean(after[valid]))
    mean_delta = mean_after - mean_before
    # WGS84 output pixels have different ground areas by latitude. Weight the
    # actual gain/loss pixels, rather than multiplying a pixel fraction by AOI area.
    lat_edges = np.deg2rad(np.linspace(request.north, request.south, valid.shape[0] + 1))
    row_area = (
        6371.0088**2
        * (np.sin(lat_edges[:-1]) - np.sin(lat_edges[1:]))
        * math.radians(request.east - request.west)
        / valid.shape[1]
    )
    gain_km2 = float(np.sum(row_area[:, None] * (valid & gained)))
    loss_km2 = float(np.sum(row_area[:, None] * (valid & lost)))
    if request.index == "ndbi":
        # The after share follows from the clear changes only, so the two shares never disagree with
        # the gained and lost areas (haze alone moved the raw shares by several points).
        mean_after = min(1.0, max(0.0, mean_before + gain - loss))
        mean_delta = mean_after - mean_before
        answer = (
            f"Built-up land went from {mean_before * 100:.1f}% to {mean_after * 100:.1f}% of this area "
            f"(about {gain_km2:.1f} km² newly built-up, {loss_km2:.1f} km² no longer looks built-up)."
        )
        return change_response(
            request, answer, before_scene, after_scene, before_provenance, after_provenance,
            mean_before, mean_after, mean_delta, gain, loss, stable, valid_fraction, gain_km2, loss_km2,
        )
    direction = "increase" if mean_delta > 0 else "decrease" if mean_delta < 0 else "no net change"
    label = {"ndbi": "built-up indication", "ndvi": "vegetation", "ndwi": "surface-water indication"}[
        request.index
    ]
    answer = f"The {label} shows {direction}: mean {request.index.upper()} changed from {mean_before:.3f} to {mean_after:.3f}. {gain*100:.1f}% of valid pixels increased and {loss*100:.1f}% decreased beyond the {request.threshold:.2f} threshold."
    return change_response(
        request, answer, before_scene, after_scene, before_provenance, after_provenance,
        mean_before, mean_after, mean_delta, gain, loss, stable, valid_fraction, gain_km2, loss_km2,
    )


def same_season_scene(scenes: list, target):
    """Among the clear before-scenes, the one taken closest in the year to the after-scene.

    A monsoon picture against a winter one makes fields, dust and haze look like change. The candidates
    stay within one cloud band (10%) of the clearest scene, so a cloudy picture is never chosen for its date.
    """
    clearest = min(scene.cloud_cover for scene in scenes)
    clear = [scene for scene in scenes if scene.cloud_cover <= clearest + 10]

    def days_apart(scene) -> int:
        gap = abs(scene.datetime.timetuple().tm_yday - target.datetime.timetuple().tm_yday)
        return min(gap, 365 - gap)

    return min(clear, key=lambda scene: (days_apart(scene), scenes.index(scene)))


def change_response(
    request, answer, before_scene, after_scene, before_provenance, after_provenance,
    mean_before, mean_after, mean_delta, gain, loss, stable, valid_fraction, gain_km2, loss_km2,
) -> ChangeAnalysisResponse:
    return ChangeAnalysisResponse(
        index=request.index,
        answer=answer,
        confidence=data_quality(
            valid_fraction,
            *[
                source.cloud_cover
                for source in before_provenance.sources + after_provenance.sources
                if source.cloud_cover is not None
            ],
        ),
        before_scene=before_scene,
        after_scene=after_scene,
        before_provenance=before_provenance,
        after_provenance=after_provenance,
        mean_before=round(mean_before, 4),
        mean_after=round(mean_after, 4),
        mean_delta=round(mean_delta, 4),
        gain_fraction=round(gain, 4),
        loss_fraction=round(loss, 4),
        stable_fraction=round(stable, 4),
        valid_fraction=round(valid_fraction, 4),
        estimated_gain_km2=round(gain_km2, 3),
        estimated_loss_km2=round(loss_km2, 3),
        limitations=[
            "Change is measured from the colours of the land, not by counting buildings.",
            "Different seasons, shadows, atmospheric conditions, and bare soil can create apparent change; "
            "the two pictures are picked from the same time of year to keep this small.",
        ],
    )


@app.post("/api/infrastructure/history", response_model=InfrastructureHistoryResponse)
async def infrastructure_history(
    request: InfrastructureHistoryRequest, client: InfrastructureClient = Depends(infrastructure_service)
):
    """Return yearly building counts for an area."""
    return await client.history(request)


@app.post("/api/infrastructure/features", response_model=InfrastructureFeaturesResponse)
async def infrastructure_features(
    request: InfrastructureFeaturesRequest,
    http_request: Request,
    client: InfrastructureClient = Depends(infrastructure_service),
):
    """Return map features for an area, cancelling if the client disconnects."""
    job = asyncio.create_task(client.features(request))

    async def disconnected():
        # FastAPI has consumed the JSON body. Waiting directly for the next
        # ASGI event avoids polling/cancellation races in is_disconnected().
        while (await http_request.receive())["type"] != "http.disconnect":
            pass

    watcher = asyncio.create_task(disconnected())
    try:
        done, _ = await asyncio.wait((job, watcher), return_when=asyncio.FIRST_COMPLETED)
        if job in done:
            return await job
        return Response(status_code=499)
    finally:
        for task in (job, watcher):
            if not task.done():
                task.cancel()
        await asyncio.gather(job, watcher, return_exceptions=True)


async def sar_dry_land(client: CDSEClient, request, vv, vh, mask, vegetation: bool = False) -> dict | None:
    """Check dark radar pixels against a same-period cloud-free optical picture (None when there is none)."""
    try:
        scenes = await client.search(
            request.model_copy(update={"max_cloud_cover": min(request.max_cloud_cover, 30)})
        )
        if not scenes:
            return None
        bands, clear, _ = await client.band_data(request, scenes[0])
    except (HTTPException, AttributeError, TypeError, ValueError):
        return None
    if getattr(clear, "shape", None) != mask.shape:
        return None
    both = mask & clear
    if both.sum() < 0.5 * mask.sum():
        return None  # optical picture too cloudy over this area to judge

    def nd(a, b):
        total = a + b
        return np.where(total != 0, (a - b) / np.where(total != 0, total, 1), 0.0)

    if vegetation:
        ndvi = nd(bands["B08"], bands["B04"])
        return vegetation_check(vv[both], vh[both], ndvi[both])
    mndwi = nd(bands["B03"], bands["B11"])
    bsi = nd(bands["B11"] + bands["B04"], bands["B08"] + bands["B02"])
    return dry_land_check(vv[both], vh[both], mndwi[both], bsi[both])


@app.post("/api/analysis/sar", response_model=SarAnalysisResponse)
async def analyze_sar(request: SarAnalysisRequest, client: CDSEClient = Depends(service)):
    """Analyse Sentinel-1 radar backscatter for an area (see sar_questions for the supported questions)."""
    target = sar_target(request.question, request.analysis_index, request.question_id)
    check_dates(request, "sentinel-1")
    if target in sar_change.TWO_DATE:
        return await analyze_sar_change(request, client, target)
    scenes = await client.search_sar(request)
    scene = (
        next((item for item in scenes if item.id == request.scene_id), None)
        if request.scene_id
        else (scenes[0] if scenes else None)
    )
    if scene is None:
        await no_scene(client, request, "sentinel-1")
    vv, vh, mask, provenance = await client.sar_data(request, scene)
    scene = scene_as_used(scene, provenance)
    valid_vv = vv[mask]
    valid_vh = vh[mask]
    if valid_vv.size == 0:
        raise HTTPException(422, "No valid Sentinel-1 pixels were available")
    if target in sar_change.SEA:
        return sea_response(request, target, scene, provenance, vv, vh, mask)
    if target in ("surface_water", "open_water"):
        # Water is measured on speckle-filtered radar (see sar_questions.despeckle).
        pixel_m = math.sqrt(bbox_area_km2(request.bbox)) * 1000 / max(vv.shape)
        vv, vh = despeckle(vv, pixel_m), despeckle(vh, pixel_m)
    intent, answer, fractions = sar_measure(target, vv[mask], vh[mask])
    check = (
        await sar_dry_land(client, request, vv, vh, mask, vegetation=target == "vegetation")
        if target in ("surface_water", "open_water", "vegetation")
        else None
    )
    answer, target_share = apply_dry_land_check(target, answer, fractions, check)
    confidence = float(mask.mean())
    if check is None and target in ("surface_water", "open_water") and fractions["surface_water"] >= 0.05:
        confidence *= 0.5  # not cross-checked: dark sand, radar shadow or smooth ground may be counted
    statistics = SarStatistics(
        mean_vv_db=round(float(np.mean(valid_vv)), 3),
        mean_vh_db=round(float(np.mean(valid_vh)), 3),
        mean_vv_vh_difference_db=round(float(np.mean(valid_vv - valid_vh)), 3),
        low_backscatter_fraction=round(fractions["surface_water"], 4),
        strong_backscatter_fraction=round(fractions["rough_surface"], 4),
        valid_fraction=round(float(mask.mean()), 4),
        target_fraction=round(target_share, 4),
        target_label=SAR_LABELS[target],
    )
    return SarAnalysisResponse(
        intent=intent,
        question_id=target,
        answer=answer,
        confidence=round(confidence, 3),
        scene=scene,
        provenance=provenance,
        statistics=statistics,
        limitations=sar_limitations(target),
    )


MIN_CHANGE_DAYS = 12


def scene_as_used(scene, provenance):
    """The scene with the date of the radar pass whose pixels were really used.

    The backup provider may pick a pass a day or two older that covers the whole box (no seam), so the
    searched scene's date can differ from the picture's; every date shown must be the picture's."""
    dates = [source.datetime for source in (getattr(provenance, "sources", None) or []) if source.datetime]
    if not dates:
        return scene
    newest = max(dates)
    return scene if newest.date() == scene.datetime.date() else scene.model_copy(update={"datetime": newest})


def sar_statistics(vv, vh, mask, target, share) -> SarStatistics:
    valid_vv, valid_vh = vv[mask], vh[mask]
    return SarStatistics(
        mean_vv_db=round(float(np.mean(valid_vv)), 3),
        mean_vh_db=round(float(np.mean(valid_vh)), 3),
        mean_vv_vh_difference_db=round(float(np.mean(valid_vv - valid_vh)), 3),
        low_backscatter_fraction=round(float(np.mean(valid_vv < -17)), 4),
        strong_backscatter_fraction=round(float(np.mean(valid_vv > -8)), 4),
        valid_fraction=round(float(mask.mean()), 4),
        target_fraction=round(float(share), 4),
        target_label=SAR_LABELS[target],
    )


def sea_response(request, target, scene, provenance, vv, vh, mask) -> SarAnalysisResponse:
    """One-date sea questions: ships/boats and calm oil-like patches."""
    masks = sar_change.sea_masks(vv, mask, vh)
    answer, share, extra = sar_change.sea_answer(
        target, masks, mask, metres_per_pixel(request.bbox, request.width)
    )
    picture, legend = sar_change.findings_png(vv, mask, masks, target)
    return SarAnalysisResponse(
        intent="sea",
        question_id=target,
        answer=answer,
        confidence=round(float(mask.mean()), 3),
        scene=scene,
        provenance=provenance,
        statistics=sar_statistics(vv, vh, mask, target, share),
        limitations=sar_limitations(target),
        map_png=picture,
        map_legend=legend,
        extra={key: round(float(value), 4) for key, value in extra.items()},
    )


async def analyze_sar_change(request, client: CDSEClient, target: str) -> SarAnalysisResponse:
    """Compare a radar picture near the start of the dates with one near the end."""
    span = (request.date_to - request.date_from).days
    if span < MIN_CHANGE_DAYS * 2:
        raise HTTPException(
            422,
            f"This radar question compares two dates, so the dates must be at least {MIN_CHANGE_DAYS * 2} days apart "
            f"(yours are {span} days). Set From to before the event and To to after it.",
        )
    window = timedelta(days=MIN_CHANGE_DAYS)
    early = request.model_copy(update={"date_to": request.date_from + window})
    late = request.model_copy(update={"date_from": request.date_to - window})
    before_scenes, after_scenes = await asyncio.gather(client.search_sar(early), client.search_sar(late))
    if not before_scenes or not after_scenes:
        missing = "start" if not before_scenes else "end"
        raise HTTPException(
            404,
            f"No Sentinel-1 radar picture was found in the first/last {MIN_CHANGE_DAYS} days near the {missing} of "
            "your dates. Move From or To by a couple of weeks and try again.",
        )
    after = after_scenes[0]
    same_track = [
        s for s in before_scenes if after.relative_orbit and s.relative_orbit == after.relative_orbit
    ]
    before = (same_track or before_scenes)[0]
    (vv0, vh0, mask0, before_provenance), (vv1, vh1, mask1, provenance) = await asyncio.gather(
        client.sar_data(early, before), client.sar_data(late, after)
    )
    before, after = scene_as_used(before, before_provenance), scene_as_used(after, provenance)
    mask = mask0 & mask1
    if mask.sum() == 0:
        raise HTTPException(
            422, "The two radar pictures do not overlap with valid pixels here. Try other dates."
        )
    masks = sar_change.change_masks(vv0, vh0, vv1, vh1, mask)
    answer, share, extra = sar_change.change_answer(
        target, masks, before.datetime.strftime("%d %b %Y"), after.datetime.strftime("%d %b %Y")
    )
    limitations = sar_limitations(target)
    if not same_track:
        limitations.insert(
            0,
            "The two radar pictures were taken from different orbit tracks (different viewing angles), which adds "
            "false change on slopes and buildings.",
        )
    picture, legend = sar_change.findings_png(vv1, mask, masks, target)
    return SarAnalysisResponse(
        intent="radar_change",
        question_id=target,
        answer=answer,
        confidence=round(float(mask.mean()), 3),
        scene=after,
        before_scene=before,
        provenance=provenance,
        statistics=sar_statistics(vv1, vh1, mask, target, share),
        limitations=limitations,
        map_png=picture,
        map_legend=legend,
        extra={key: round(float(value), 4) for key, value in extra.items()},
    )


@app.post("/api/analysis/optical-sar")
async def analyze_optical_sar(request: ImageRequest, client: CDSEClient = Depends(service)):
    """Combine the closest optical and radar scenes for an area."""
    optical, radar = await asyncio.gather(client.search(request), client.search_sar(request))
    pairs = [(abs((o.datetime - r.datetime).total_seconds()), o, r) for o in optical for r in radar]
    if not pairs:
        raise HTTPException(404, "Both optical and dual-polarization SAR observations are required.")
    gap, optical_scene, radar_scene = min(pairs, key=lambda pair: pair[0])
    if gap > 3 * 86400:
        raise HTTPException(422, "No optical/SAR pair within three days. Choose another observation window.")
    optical_data, radar_data = await asyncio.gather(
        client.index_data(request, optical_scene, "ndwi"), client.sar_data(request, radar_scene)
    )
    ndwi, optical_mask, optical_source = optical_data
    vv, vh, radar_mask, radar_source = radar_data
    statistics = joint_statistics(ndwi, optical_mask, vv, vh, radar_mask)
    return {
        "answer": f"Joint optical-water and low-VV signals cover {statistics['joint_water_signal_fraction']:.1%} of jointly valid pixels.",
        "statistics": statistics,
        "optical_scene": optical_scene,
        "radar_scene": radar_scene,
        "optical_provenance": optical_source,
        "radar_provenance": radar_source,
        "grid": {"crs": "EPSG:4326", "bbox": request.bbox, "width": request.width, "height": request.height},
        "acquisition_gap_hours": gap / 3600,
        "thresholds": {"ndwi_above": 0.2, "vv_db_below": -17},
        "limitations": [
            "Both provider grids are validated against the same requested CRS and transform; no subpixel registration accuracy is claimed.",
            "Joint threshold evidence is experimental, not a validated flood classification. Acquisition differences, speckle and surface geometry can affect agreement.",
        ],
    }


@app.post("/api/satellite/sar-image", responses={200: {"content": {"image/png": {}}}})
async def sar_image(request: ImageRequest, client: CDSEClient = Depends(service)):
    """Return a rendered image of a radar scene."""
    scene = client.cached_scene(request.scene_id, request, "sentinel-1-grd")
    if scene is None:
        scenes = await client.search_sar(request)
        scene = (
            next((item for item in scenes if item.id == request.scene_id), None)
            if request.scene_id
            else (scenes[0] if scenes else None)
        )
    if scene is None:
        await no_scene(client, request, "sentinel-1")
    data, provenance = await client.sar_image(request, scene, **({"native": True} if request.native else {}))
    return Response(
        data,
        media_type="image/png",
        headers={"X-SatQuery-Scene-Id": scene.id, "X-SatQuery-Provenance": provenance.model_dump_json()},
    )


def inspect_geotiff(data: bytes, filename: str):
    """Native raster parsing runs in the worker pool, outside the API event loop."""
    try:
        with MemoryFile(data) as memory_file, memory_file.open() as dataset:
            bounds = dataset.bounds
            transform = dataset.transform
            if (
                dataset.width * dataset.height > 100_000_000
                or dataset.width > 20_000
                or dataset.height > 20_000
                or dataset.count > 32
            ):
                raise HTTPException(422, "Raster dimensions or band count exceed safe limits")
            if not all(math.isfinite(v) for v in (*bounds, *transform)) or transform.determinant == 0:
                raise HTTPException(422, "Raster georeferencing is invalid")
            return RasterMetadata(
                filename=filename,
                driver=dataset.driver,
                width=dataset.width,
                height=dataset.height,
                band_count=dataset.count,
                data_types=list(dataset.dtypes),
                crs=str(dataset.crs) if dataset.crs else None,
                bounds=list(bounds),
                has_georeferencing=bool(dataset.crs and not transform.is_identity),
                size_bytes=len(data),
            )
    except RasterioIOError as exc:
        raise HTTPException(422, "TIFF is corrupt or unsupported") from exc


async def read_geotiff(file: UploadFile):
    """Read and validate an uploaded GeoTIFF; return its bytes and metadata."""
    filename = Path(file.filename or "upload.tif").name
    if Path(filename).suffix.lower() not in {".tif", ".tiff"}:
        raise HTTPException(415, "Only .tif and .tiff files are accepted")
    try:
        data = await file.read(MAX_UPLOAD_BYTES + 1)
    finally:
        await file.close()
    if not data or len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "GeoTIFF must be non-empty and no larger than 50 MiB")
    if not data.startswith(TIFF_SIGNATURES):
        raise HTTPException(415, "File content is not a TIFF")
    return data, await run_in_threadpool(inspect_geotiff, data, filename)


@app.post("/api/uploads/geotiff/validate", response_model=RasterMetadata)
async def validate_geotiff(file: UploadFile = File(...)):
    """Check an uploaded GeoTIFF and return its metadata."""
    _, metadata = await read_geotiff(file)
    return metadata


@app.post("/api/uploads/geotiff/analyze", response_model=LandcoverAnalysisResponse)
async def analyze_geotiff(file: UploadFile = File(...)):
    """Classify the land cover of an uploaded GeoTIFF."""
    data, metadata = await read_geotiff(file)
    return await classify_upload(data, metadata)


async def classify_upload(data, metadata, require_georeferencing=True):
    """Run land-cover classification on uploaded raster bytes."""
    if require_georeferencing and not metadata.has_georeferencing:
        raise HTTPException(422, "GeoTIFF analysis requires a CRS and georeferencing.")
    async with landcover_jobs:
        result = await run_in_threadpool(analyze_rgb, data)
    return LandcoverAnalysisResponse(**result, raster=metadata)


@app.post("/api/uploads/geotiff/question")
async def uploaded_scene_question(
    file: UploadFile = File(...),
    question: str = Form(..., min_length=3, max_length=500),
    vqa_profile: Literal["rsvqa_lr", "vrsbench"] = Form("rsvqa_lr"),
):
    """Answer a question about an uploaded image."""
    target = target_class(question)
    if target:
        pass
    elif class_question(question):
        answer_scene(question, [])
    else:
        validate_vqa_question(question, vqa_profile)
    data, metadata = await read_geotiff(file)
    result = await classify_upload(data, metadata, require_georeferencing=False)
    payload = result.model_dump(mode="json")
    payload["question"] = question
    if not metadata.has_georeferencing:
        payload["limitations"].append(
            "This RGB TIFF has no verified geographic grid. Its bounds are pixel coordinates; no geographic location, area or acquisition date is inferred."
        )
    if target:
        payload.update(ground_mask(result.mask_png, payload["classes"], target, None))
    elif class_question(question):
        payload["answer"] = answer_scene(question, payload["classes"])
    else:
        async with landcover_jobs:
            try:
                payload.update(await run_in_threadpool(answer_image, data, question, vqa_profile))
            except Exception as exc:
                payload["vqa_error"] = (
                    exc.detail
                    if isinstance(exc, HTTPException)
                    else "VQA inference failed; class estimates are still available."
                )
    payload["caption"] = (
        f"Experimental RGB model description: {result.answer} Source: {result.raster.filename}. Acquisition date was not supplied or verified."
    )
    if not target and caption_question(question):
        async with landcover_jobs:
            try:
                payload.update(await run_in_threadpool(caption_image, data))
            except Exception as exc:
                payload["caption_error"] = (
                    exc.detail
                    if isinstance(exc, HTTPException)
                    else "Caption inference failed; class estimates are still available."
                )
    return payload


@app.post("/api/uploads/geotiff/change")
async def analyze_uploaded_pair(
    before: UploadFile = File(...), after: UploadFile = File(...), question: str = Form("", max_length=500)
):
    """Compare two uploaded GeoTIFFs and optionally answer a change question."""
    if question.strip():
        validate_change_question(question)
    before_data, before_meta = await read_geotiff(before)
    after_data, after_meta = await read_geotiff(after)
    if not before_meta.has_georeferencing or not after_meta.has_georeferencing:
        raise HTTPException(422, "Both GeoTIFFs require a CRS and georeferencing.")
    async with landcover_jobs:
        result = await run_in_threadpool(analyze_pair, before_data, after_data)
        if question.strip():
            if result["mean_absolute_rgb_difference"] == 0:
                result["change_answer"] = (
                    "No RGB difference was observed in the common sampled pixels. Change Q&A was not used to invent semantic changes; supply distinct dated observations if needed."
                )
                result["change_answer_kind"] = "no_sampled_rgb_difference"
            else:
                try:
                    result.update(
                        await run_in_threadpool(answer_change_pair, before_data, after_data, question)
                    )
                except Exception as exc:
                    result["change_vqa_error"] = (
                        exc.detail
                        if isinstance(exc, HTTPException)
                        else "Change Q&A inference failed; measured differences are still available."
                    )
    return result


@app.post("/api/uploads/geotiff/optical-sar")
async def uploaded_optical_sar(
    optical: UploadFile = File(...), sar: UploadFile = File(...), metadata: str = Form(..., max_length=10000)
):
    """Fuse uploaded optical and radar rasters."""
    try:
        spec = FusionUploadSpec.model_validate(json.loads(metadata))
    except (ValueError, TypeError, ValidationError) as exc:
        raise HTTPException(
            422,
            "Invalid calibration metadata. Supply explicit band identities, units, source sensors, timezone-qualified dates and calibration reference.",
        ) from exc
    optical_data, optical_meta = await read_geotiff(optical)
    sar_data, sar_meta = await read_geotiff(sar)
    if not optical_meta.has_georeferencing or not sar_meta.has_georeferencing:
        raise HTTPException(422, "Both sources require a CRS and georeferencing.")
    async with landcover_jobs:
        result = await run_in_threadpool(analyze_uploaded_fusion, optical_data, sar_data, spec)
    result["rasters"] = {
        "optical": optical_meta.model_dump(mode="json"),
        "sar": sar_meta.model_dump(mode="json"),
    }
    return result


@app.post("/api/analysis/scene-question")
async def analyze_scene_question(request: SpectralAnalysisRequest, client: CDSEClient = Depends(service)):
    # Validate capabilities before making a provider request.
    """Answer a question about a Sentinel-2 scene image."""
    target = target_class(request.question)
    if target:
        pass
    elif class_question(request.question):
        answer_scene(request.question, [])
    else:
        validate_vqa_question(request.question)
    result = await analyze_landcover(request, client)
    payload = result.model_dump(mode="json")
    if target:
        payload.update(ground_mask(result.mask_png, payload["classes"], target, request.bbox))
    elif class_question(request.question):
        payload["answer"] = answer_scene(request.question, payload["classes"])
    else:
        data = base64.b64decode(result.preview_png.split(",", 1)[1])
        async with landcover_jobs:
            try:
                payload.update(await run_in_threadpool(answer_image, data, request.question))
            except Exception as exc:
                payload["vqa_error"] = (
                    exc.detail
                    if isinstance(exc, HTTPException)
                    else "VQA inference failed; class estimates are still available."
                )
    payload["question"] = request.question
    payload["query"] = request.model_dump(mode="json")
    payload["caption"] = (
        f"Sentinel-2 model scene description. {result.answer} Reference observation: {result.scene.datetime.isoformat()}. Contributing acquisitions are listed in provenance."
    )
    if not target and caption_question(request.question):
        data = base64.b64decode(result.preview_png.split(",", 1)[1])
        async with landcover_jobs:
            try:
                payload.update(await run_in_threadpool(caption_image, data))
            except Exception as exc:
                payload["caption_error"] = (
                    exc.detail
                    if isinstance(exc, HTTPException)
                    else "Caption inference failed; class estimates are still available."
                )
    return payload


GROUP_NAMES = ("Other land", "Built-up", "Trees and shrubs", "Water")


def picture_dates(scene, provenance=None) -> str | None:
    """Dates of the pictures our model really looked at: the mosaic's source tiles (same dates as the
    "Satellite image taken" line), falling back to the search scene."""
    sources = getattr(provenance, "sources", None) or []
    dates = sorted({source.datetime.date().isoformat() for source in sources}, reverse=True)
    if dates:
        return " and ".join(dates) if len(dates) <= 2 else ", ".join(dates[:-1]) + " and " + dates[-1]
    return scene.datetime.date().isoformat() if scene and scene.datetime else None


def landcover_reference(reference: dict, codes, labels, clear, scene, provenance=None) -> dict:
    """WorldCover summary plus the measured agreement with our model and a plain note on the difference."""
    agree = worldcover.agreement(codes, labels, clear) if labels is not None and codes is not None else None
    date = picture_dates(scene, provenance) or "the latest clear date"
    note = (
        f"The official map shows {reference['year']}; SatQuery's estimate looks at the Sentinel-2 picture of {date}. "
        "Differences come from real change since then (new buildings, floods, harvests) and from mistakes of "
        "either map."
    )
    if agree is not None:
        note += f" In this area the two agree on {agree:.0%} of the land (same four groups)."
    return {**reference, "model_agreement": agree, "note": note}


def landcover_answer(reference: dict, model_classes: list[dict], scene, provenance=None) -> str:
    top = ", ".join(f"{c['name']} {c['fraction']:.1%}" for c in reference["classes"][:4])
    diffs = []
    for i, name in enumerate(GROUP_NAMES):
        official = reference["group_fractions"][i]
        latest = model_classes[i]["fraction"]
        if abs(latest - official) >= 0.05:
            diffs.append(f"{name.lower()} {official:.0%} → {latest:.0%}")
    date = picture_dates(scene, provenance) or "latest date"
    tail = (
        f" SatQuery's estimate for the {date} picture differs most for: " + "; ".join(diffs) + "."
        if diffs
        else f" SatQuery's estimate for the {date} picture agrees within 5 points for all four groups."
    )
    return f"Official ESA WorldCover {reference['year']}: {top}." + tail


@app.post("/api/analysis/landcover/reference", response_model=WorldCoverReference)
async def landcover_reference_only(request: ImageRequest):
    """The official ESA WorldCover map for the box alone (fast: shown while our model still runs)."""
    reference, _ = await run_in_threadpool(worldcover.reference, tuple(request.bbox), 1920)
    if reference is None:
        raise HTTPException(503, "The official ESA WorldCover map could not be read right now. SatQuery's own estimate still works.")
    return reference


@app.post("/api/analysis/landcover", response_model=LandcoverAnalysisResponse)
async def analyze_landcover(request: ImageRequest, client: CDSEClient = Depends(service)):
    """Classify the land cover of a Sentinel-2 scene."""
    scene = client.cached_scene(request.scene_id, request)
    if scene is None:
        scenes = await client.search(request)
        scene = (
            next((item for item in scenes if item.id == request.scene_id), None)
            if request.scene_id
            else (scenes[0] if scenes else None)
        )
    if scene is None:
        await no_scene(client, request)
    if scene.collection != "sentinel-2-l2a":
        raise HTTPException(422, "Land-cover analysis requires an optical Sentinel-2 scene.")
    rgb_request = ImageRequest(
        **{**request.model_dump(), "width": 1920, "height": 1920, "render": "true_color"}
    )
    cache_key = (scene.id, tuple(round(v, 6) for v in rgb_request.bbox))
    hit = landcover_results.get(cache_key)
    if hit is not None:
        return hit
    box = tuple(rgb_request.bbox)
    # The official ESA WorldCover map is read at the same time as the Sentinel-2 bands (small, fast COG).
    reference_task = asyncio.create_task(run_in_threadpool(worldcover.reference, box, 1920))
    try:
        data, provenance = await client.multispectral_data(rgb_request, scene)
        async with landcover_jobs:
            result = await run_in_threadpool(analyze_multispectral, data, box, True)
    except BaseException:
        reference_task.cancel()
        raise
    reference, codes = await reference_task
    labels, clear = result.pop("_labels", None), result.pop("_clear", None)
    if reference is not None:
        result["reference"] = landcover_reference(reference, codes, labels, clear, scene, provenance)
        result["answer"] = landcover_answer(reference, result["classes"], scene, provenance)
    provenance = provenance.model_copy(
        update={
            "description": "Contributing sources of six-band reflectance and clear-pixel mask. Input source_sha256 matches this provenance; preview and predicted mask have separate hashes."
        }
    )
    response = LandcoverAnalysisResponse(**result, scene=scene, provenance=provenance)
    if len(landcover_results) >= 16:  # each result holds two Full HD PNGs: keep only a few
        landcover_results.pop(next(iter(landcover_results)))
    landcover_results[cache_key] = response
    return response


# ---------------------------------------------------------------- crop type (own model)

crop_jobs = asyncio.Semaphore(2)
crop_type.CACHE_DIR = Path(__file__).resolve().parents[1] / "data" / "crop_type_cache"


class CropTypeRequest(BaseModel):
    lat: float
    lon: float
    season_year: int = Field(ge=2019, le=2100)

    @model_validator(mode="after")
    def inside_india(self):
        """The crop model is trained on Indian fields only: say so plainly (deep QA P20)."""
        if not (6.5 <= self.lat <= 37.5 and 68.0 <= self.lon <= 97.5):
            raise ValueError("Crop type works only for fields in India. Click a field on the map of India.")
        return self


class CropAtlasRequest(BaseModel):
    crop: str = Field(min_length=1, max_length=40, pattern=r"^[a-z_]+$")
    country: str = Field(default="IND", min_length=3, max_length=3, pattern=r"^[A-Za-z]{3}$")


@app.get("/api/crop-atlas/options")
async def crop_atlas_options():
    """Crops and countries for the "where is it grown" dropdowns (offline data, no quota)."""
    return {"crops": crop_atlas.crop_list(), "countries": crop_atlas.country_list(), "sources": crop_atlas.SOURCES}


@app.post("/api/crop-atlas/analyse")
async def crop_atlas_analyse(request: CropAtlasRequest):
    """Where a crop is grown now and where it could grow, by state and district."""
    try:
        return crop_atlas.analyse(request.crop, request.country)
    except crop_atlas.AtlasError as exc:
        raise HTTPException(422, str(exc)) from exc


@app.get("/api/crop-atlas/geo/{iso3}/{level}")
async def crop_atlas_geo(iso3: str, level: Literal["adm1", "adm2"]):
    """Simplified boundaries: a list of {id, g: GeoJSON geometry}."""
    try:
        body = crop_atlas.geometry(iso3.upper(), level)
    except crop_atlas.AtlasError as exc:
        raise HTTPException(404, str(exc)) from exc
    return Response(body, media_type="application/json", headers={"Cache-Control": "private, max-age=86400"})


@app.get("/api/places/regions/{iso3}")
async def place_regions(iso3: str):
    """States / provinces of a country (name + box) for the per-module country maps (offline data)."""
    if not iso3.isalpha() or len(iso3) != 3:
        raise HTTPException(404, "Unknown country code.")
    try:
        return country_regions.regions(iso3)
    except crop_atlas.AtlasError as exc:
        raise HTTPException(404, str(exc)) from exc


@app.get("/api/crop-type/model")
async def crop_type_model():
    """Model card: classes, measured accuracy, typical NDVI curves and caveats."""
    try:
        _, card = crop_type.load_model()
    except crop_type.ModelMissing as exc:
        raise HTTPException(503, str(exc)) from exc
    public = {k: v for k, v in card.items() if k not in {"feature_names", "lightgbm_params"}}
    return {**public, "latest_season": crop_type.latest_complete_season(), "caveats": crop_type.CAVEATS}


@app.post("/api/crop-type/classify")
async def crop_type_classify(request: CropTypeRequest):
    """Predict the rabi-season crop at a point from Earth Search Sentinel-2 (no Copernicus quota)."""

    def run():
        with httpx.Client() as client:
            return crop_type.classify_point(client, request.lon, request.lat, request.season_year)

    try:
        async with crop_jobs:
            return await run_in_threadpool(run)
    except crop_type.ModelMissing as exc:
        raise HTTPException(503, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except (httpx.HTTPError, RasterioIOError) as exc:
        raise HTTPException(
            502, "Could not reach the free Sentinel-2 archive (Earth Search). Try again."
        ) from exc
