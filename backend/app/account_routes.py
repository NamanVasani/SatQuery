"""HTTP routes for sign-up/sign-in, saved reports (per user) and the admin page."""

import re
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, field_validator
from starlette.concurrency import run_in_threadpool

from . import accounts, audit, captcha, light_server
from .client_address import client_address as _client_address
from .config import get_settings
from .report_pdf import render_pdf

router = APIRouter()
REPORT_ID = re.compile(r"[A-Za-z0-9_-]{8,64}\Z")
IMAGE_NAME = re.compile(r"[A-Za-z0-9 _().,:'-]{1,60}\Z")
MAX_REPORT_BYTES = 120 * 1024 * 1024  # several Full HD pictures, base64 in JSON


class Credentials(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=accounts.MAX_PASSWORD)
    # Cloudflare Turnstile token (only checked when the CAPTCHA is switched on).
    captcha: str = Field(default="", max_length=2048)
    # "Keep me signed in". Missing (older pages) = yes, as before.
    remember: bool = True

    def __repr__(self) -> str:  # never show the password in logs or tracebacks
        return f"Credentials(email={self.email!r}, password=***)"

    __str__ = __repr__


class ChartBar(BaseModel):
    label: str = Field(max_length=60)
    value: float


class Chart(BaseModel):
    title: str = Field(max_length=120)
    unit: str = Field(default="", max_length=20)
    bars: list[ChartBar] = Field(max_length=12)


class ReportIn(BaseModel):
    """A finished analysis as the browser saves it."""

    kind: Literal["workspace", "simple"] = "simple"
    module: str = Field(min_length=1, max_length=80)
    question: str = Field(min_length=1, max_length=500)
    area: str = Field(max_length=300)
    answer: str = Field(min_length=1, max_length=4000)
    details: list[str] = Field(default_factory=list, max_length=12)
    limitations: list[str] = Field(default_factory=list, max_length=16)
    credits: list[str] = Field(default_factory=list, max_length=8)
    charts: list[Chart] = Field(default_factory=list, max_length=8)
    images: dict[str, str] = Field(default_factory=dict, max_length=12)
    # Full result so "Open" can show it again exactly (workspace reports only).
    data: dict[str, Any] = Field(default_factory=dict)

    @field_validator("details", "limitations", "credits")
    @classmethod
    def short_lines(cls, lines: list[str]) -> list[str]:
        if any(len(line) > 1000 for line in lines):
            raise ValueError("Report text lines must be at most 1000 characters")
        return lines

    @field_validator("images")
    @classmethod
    def image_names(cls, images: dict[str, str]) -> dict[str, str]:
        if any(not IMAGE_NAME.match(name) for name in images):
            raise ValueError("Image names may use letters, numbers and simple punctuation only")
        return images


def current_user(request: Request) -> dict:
    """The signed-in user (set by the auth middleware in main.py)."""
    user = getattr(request.state, "user", None)
    if not user:
        raise HTTPException(401, "Please sign in.")
    return user


def _secure_cookie(settings) -> bool:
    """Send the session cookie over HTTPS only when online (or when asked to)."""
    return settings.cookie_secure or settings.cookie_samesite == "none" or settings.hosted


def _session_response(payload: dict, token: str, remember: bool = True) -> JSONResponse:
    settings = get_settings()
    response = JSONResponse(payload)
    response.set_cookie(
        accounts.SESSION_COOKIE,
        token,
        # No max_age = a cookie the browser drops when it closes.
        max_age=accounts.SESSION_DAYS * 86400 if remember else None,
        httponly=True,
        secure=_secure_cookie(settings),
        samesite=settings.cookie_samesite,
        path="/",
    )
    return response


def _account_error(exc: accounts.AccountError) -> HTTPException:
    headers = {"Retry-After": str(accounts.LOGIN_WINDOW_SECONDS)} if exc.status == 429 else None
    return HTTPException(exc.status, str(exc), headers=headers)


def _no_accounts_in_demo() -> None:
    if get_settings().satquery_demo:
        raise HTTPException(403, "Accounts are turned off in the demo. Everyone uses the demo guest.")


@router.get("/api/auth/captcha")
async def captcha_config():
    """Public: the Turnstile site key when the CAPTCHA is on (null when off)."""
    return {"site_key": captcha.site_key()}


@router.post("/api/auth/signup")
async def signup(body: Credentials, request: Request):
    """Create an account and sign in."""
    _no_accounts_in_demo()
    await captcha.require(body.captcha, _client_address(request))
    try:
        user = await run_in_threadpool(accounts.create_user, body.email, body.password)
    except accounts.AccountError as exc:
        raise _account_error(exc) from exc
    token, csrf = await run_in_threadpool(accounts.create_session, user["id"], body.remember)
    return _session_response(
        {"user": user, "csrf_token": csrf, "demo": False, **light_server.flag()}, token, body.remember
    )


@router.post("/api/auth/login")
async def login(body: Credentials, request: Request):
    """Sign in with email and password (rate-limited)."""
    _no_accounts_in_demo()
    client = _client_address(request)
    await captcha.require(body.captcha, client)
    try:
        user = await run_in_threadpool(accounts.authenticate, body.email, body.password, client)
    except accounts.AccountError as exc:
        raise _account_error(exc) from exc
    token, csrf = await run_in_threadpool(accounts.create_session, user["id"], body.remember)
    return _session_response(
        {"user": user, "csrf_token": csrf, "demo": False, **light_server.flag()}, token, body.remember
    )


@router.post("/api/auth/logout")
async def logout(request: Request):
    """Sign out and clear the session cookie."""
    await run_in_threadpool(accounts.end_session, request.cookies.get(accounts.SESSION_COOKIE))
    response = JSONResponse({"ok": True})
    settings = get_settings()
    response.delete_cookie(
        accounts.SESSION_COOKIE,
        path="/",
        httponly=True,
        secure=_secure_cookie(settings),
        samesite=settings.cookie_samesite,
    )
    return response


@router.get("/api/auth/me")
async def me(request: Request):
    """Who is signed in ({"user": null} when nobody, so signed-out pages log no error). Demo mode: the demo guest."""
    settings = get_settings()
    if settings.satquery_demo or not settings.auth_required:
        return {
            "user": {"id": 0, "email": "demo guest", "is_admin": False},
            "csrf_token": "",
            "demo": settings.satquery_demo,
        }
    user = getattr(request.state, "user", None)
    if not user:
        return {"user": None, "csrf_token": "", "demo": False, **light_server.flag()}
    return {"user": user, "csrf_token": request.state.csrf, "demo": False, **light_server.flag()}


def _check_id(report_id: str) -> None:
    if not REPORT_ID.match(report_id):
        raise HTTPException(404, "Report not found")


@router.get("/api/reports")
async def reports(request: Request):
    """List the signed-in user's reports."""
    user = current_user(request)
    return await run_in_threadpool(accounts.list_reports, user["id"])


@router.put("/api/reports/{report_id}")
async def put_report(report_id: str, body: ReportIn, request: Request):
    """Save (or update) one of the signed-in user's reports."""
    user = current_user(request)
    _check_id(report_id)
    try:
        return await run_in_threadpool(accounts.save_report, user["id"], report_id, body.model_dump())
    except accounts.AccountError as exc:
        raise _account_error(exc) from exc


@router.get("/api/reports/{report_id}")
async def get_report(report_id: str, request: Request):
    """Open one of the signed-in user's reports (with its images)."""
    user = current_user(request)
    _check_id(report_id)
    try:
        report = await run_in_threadpool(accounts.get_report, user["id"], report_id)
    except accounts.AccountError as exc:
        raise _account_error(exc) from exc
    if not report:
        raise HTTPException(404, "Report not found")
    report.pop("_image_bytes", None)
    return report


@router.get("/api/reports/{report_id}/images/{name}")
async def report_image(report_id: str, name: str, request: Request):
    """One saved image (used for thumbnails)."""
    user = current_user(request)
    _check_id(report_id)
    image = await run_in_threadpool(accounts.get_report_image, user["id"], report_id, name)
    if not image:
        raise HTTPException(404, "Image not found")
    return Response(image[1], media_type=image[0], headers={"Cache-Control": "private, max-age=3600"})


def _pdf_name(report: dict) -> str:
    module = re.sub(r"[^a-z0-9]+", "-", str(report.get("module", "report")).lower()).strip("-")
    return f"satquery-{module or 'report'}-{str(report.get('created_at', ''))[:10]}.pdf"


def _pdf_response(report: dict, images: list[tuple[str, str, bytes]]) -> Response:
    try:  # pictures saved before the size check existed, too
        accounts.check_report_pixels(data for _, _, data in images)
    except accounts.AccountError as exc:
        raise _account_error(exc) from exc
    book = (
        light_server.small_pdf(render_pdf, report, images)
        if light_server.on()
        else render_pdf(report, images)
    )
    return Response(
        book,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{_pdf_name(report)}"'},
    )


@router.get("/api/reports/{report_id}/pdf")
async def report_pdf(report_id: str, request: Request):
    """Download one of the signed-in user's reports as a readable PDF."""
    user = current_user(request)
    _check_id(report_id)
    try:
        report = await run_in_threadpool(accounts.get_report, user["id"], report_id, False)
    except accounts.AccountError as exc:
        raise _account_error(exc) from exc
    if not report:
        raise HTTPException(404, "Report not found")
    images = report.pop("_image_bytes")
    return await run_in_threadpool(_pdf_response, report, images)


@router.post("/api/reports/pdf")
async def pdf_from_body(body: ReportIn, request: Request):
    """Make a PDF from a report sent by the browser (demo mode keeps reports in the tab only)."""
    if not get_settings().satquery_demo:
        current_user(request)
    report = body.model_dump()
    pictures = report.pop("images")
    try:
        images = await run_in_threadpool(
            lambda: [(name, *accounts.decode_image(url)) for name, url in pictures.items()]
        )
    except accounts.AccountError as exc:
        raise _account_error(exc) from exc
    report["created_at"] = request.headers.get("X-Report-Date", "")[:40]
    return await run_in_threadpool(_pdf_response, report, images)


@router.delete("/api/reports/{report_id}")
async def remove_report(report_id: str, request: Request):
    """Delete one of the signed-in user's reports."""
    user = current_user(request)
    _check_id(report_id)
    if not await run_in_threadpool(accounts.delete_report, user["id"], report_id):
        raise HTTPException(404, "Report not found")
    return {"ok": True}


def _admin(request: Request) -> dict:
    user = current_user(request)
    if not user["is_admin"]:
        audit.admin_refused(request)
        raise HTTPException(403, "Only the admin can open this page.")
    return user


@router.get("/api/admin/users")
async def admin_users(request: Request):
    """Admin: every user and how many reports they saved."""
    _admin(request)
    return await run_in_threadpool(accounts.list_users)


@router.delete("/api/admin/users/{user_id}")
async def admin_delete_user(user_id: int, request: Request):
    """Admin: delete a user and all their reports (not yourself)."""
    admin = _admin(request)
    if user_id == admin["id"]:
        raise HTTPException(400, "You cannot delete your own admin account.")
    if not await run_in_threadpool(accounts.delete_user, user_id):
        raise HTTPException(404, "User not found")
    audit.admin_action(request, "delete-user", target_user=user_id)
    return {"ok": True}
