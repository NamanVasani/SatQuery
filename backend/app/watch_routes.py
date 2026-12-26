"""HTTP routes for "My places" and the in-app alerts (notifications bell).

When checks run:
* an hourly loop inside the API checks places not checked for about a day;
* opening the app (the bell asks for alerts) also starts a check of this person's due places
  in the background, at most every 10 minutes per person;
* "Check now" on a place;
* optional: POST /api/watch/run-due with the X-Watch-Secret header (WATCH_CRON_SECRET), for a
  free Google Cloud Scheduler job, because Cloud Run may put the app to sleep between visits.
"""

import asyncio
import hmac
import time

from fastapi import APIRouter, Header, HTTPException, Request
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from . import heavy_work, watch
from .config import get_settings
from .account_routes import current_user

router = APIRouter()


class PlaceIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    bbox: list[float] = Field(min_length=4, max_length=4)
    questions: list[str] = Field(min_length=1, max_length=len(watch.ALL_QUESTION_IDS))


class PlaceUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    questions: list[str] | None = Field(default=None, min_length=1, max_length=len(watch.ALL_QUESTION_IDS))


class EmailIn(BaseModel):
    on: bool


VISIT_CHECK_SECONDS = 600
_last_visit_check: dict[int, float] = {}
_background: set[asyncio.Task] = set()


def _start_due_checks(request: Request, user_id: int) -> None:
    """Check this person's due places in the background (at most every 10 minutes per person)."""
    if get_settings().satquery_demo:
        return
    now = time.monotonic()
    if now - _last_visit_check.get(user_id, -VISIT_CHECK_SECONDS) < VISIT_CHECK_SECONDS:
        return
    _last_visit_check[user_id] = now
    factory = getattr(request.app.state, "watch_client", None)
    if factory is None:
        return
    task = asyncio.create_task(watch.run_due_for_user(factory(), user_id))
    _background.add(task)
    task.add_done_callback(_background.discard)


def _take_daily_analysis(request: Request, user: dict) -> None:
    """A "Check now" that may use Copernicus counts as one analysis of USER_DAILY_ANALYSES."""
    from . import main  # the same per-person counter the analysis pages use

    daily = get_settings().user_daily_analyses
    if daily <= 0 or user.get("is_admin"):
        return
    key = f"user:{user['id']}"
    today = time.strftime("%Y-%m-%d", time.gmtime())
    day, used = main.user_daily_counts.get(key, (today, 0))
    if day != today:
        used = 0
    if used >= daily:
        raise HTTPException(
            429,
            f"You have used today's {daily} satellite analyses on this free server. Automatic daily checks of "
            "your places continue; “Check now” works again tomorrow.",
        )
    main.user_daily_counts[key] = (today, used + 1)
    request.state.daily_key = key  # given back by the middleware when the check never got its turn


class ReadIn(BaseModel):
    ids: list[int] | None = Field(default=None, max_length=200)


def _error(exc: watch.WatchError) -> HTTPException:
    return HTTPException(exc.status, str(exc))


async def _run(fn, *args):
    try:
        return await run_in_threadpool(fn, *args)
    except watch.WatchError as exc:
        raise _error(exc) from exc


@router.get("/api/watch/places")
async def places(request: Request):
    user = current_user(request)
    summary = await _run(watch.status_summary, user["id"])
    _start_due_checks(request, user["id"])
    return {**summary, "places": await _run(watch.list_places, user["id"])}


@router.post("/api/watch/places")
async def add_place(body: PlaceIn, request: Request):
    user = current_user(request)
    return await _run(watch.add_place, user["id"], body.name, body.bbox, body.questions)


@router.put("/api/watch/places/{place_id}")
async def update_place(place_id: int, body: PlaceUpdate, request: Request):
    user = current_user(request)
    place = await _run(watch.update_place, user["id"], place_id, body.name, body.questions)
    if place is None:
        raise HTTPException(404, "Place not found")
    return place


@router.delete("/api/watch/places/{place_id}")
async def delete_place(place_id: int, request: Request):
    user = current_user(request)
    if not await _run(watch.delete_place, user["id"], place_id):
        raise HTTPException(404, "Place not found")
    return {"deleted": place_id}


@router.post("/api/watch/places/{place_id}/check")
async def check_now(place_id: int, request: Request):
    """Check one place now (still processes only when a new clear image exists)."""
    user = current_user(request)
    place = await _run(watch.get_place, user["id"], place_id)
    if place is None:
        raise HTTPException(404, "Place not found")
    left = await _run(watch.take_manual_check, user["id"])
    if any(q in watch.QUESTIONS or q == "flood" for q in place["questions"]):
        _take_daily_analysis(request, user)
    client = request.app.state.watch_client()
    try:
        result = await watch.check_place(client, user["id"], place, asked=True)
    except HTTPException:
        if heavy_work.was_refused():
            await _run(watch.return_manual_check, user["id"])
        raise
    return {**result, "checks_left_today": left, "place": await _run(watch.get_place, user["id"], place_id)}


@router.get("/api/watch/alerts")
async def alerts(request: Request):
    user = current_user(request)
    _start_due_checks(request, user["id"])
    return await _run(watch.list_alerts, user["id"])


@router.post("/api/watch/alerts/read")
async def read_alerts(body: ReadIn, request: Request):
    user = current_user(request)
    await _run(watch.mark_read, user["id"], body.ids)
    return await _run(watch.list_alerts, user["id"])


@router.post("/api/watch/email")
async def email_choice(body: EmailIn, request: Request):
    user = current_user(request)
    await _run(watch.set_email, user["id"], body.on)
    return {"available": watch.alert_email.configured(), "on": body.on}


@router.post("/api/watch/run-due")
async def run_due(request: Request, x_watch_secret: str = Header(default="")):
    """For a scheduler (e.g. Google Cloud Scheduler): run every due place check. Off without WATCH_CRON_SECRET."""
    secret = get_settings().watch_cron_secret
    expected = secret.get_secret_value() if secret else ""
    if not expected or not hmac.compare_digest(x_watch_secret.encode(), expected.encode()):
        raise HTTPException(404, "Not found")
    return await watch.run_due_checks(request.app.state.watch_client())
