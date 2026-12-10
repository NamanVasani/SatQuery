"""HTTP routes for "Watch my places" and the in-app alerts (notifications bell)."""

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from . import watch
from .account_routes import current_user

router = APIRouter()


class PlaceIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    bbox: list[float] = Field(min_length=4, max_length=4)
    questions: list[str] = Field(min_length=1, max_length=len(watch.QUESTIONS))


class PlaceUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    questions: list[str] | None = Field(default=None, min_length=1, max_length=len(watch.QUESTIONS))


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
    client = request.app.state.watch_client()
    result = await watch.check_place(client, user["id"], place)
    return {**result, "checks_left_today": left, "place": await _run(watch.get_place, user["id"], place_id)}


@router.get("/api/watch/alerts")
async def alerts(request: Request):
    user = current_user(request)
    return await _run(watch.list_alerts, user["id"])


@router.post("/api/watch/alerts/read")
async def read_alerts(body: ReadIn, request: Request):
    user = current_user(request)
    await _run(watch.mark_read, user["id"], body.ids)
    return await _run(watch.list_alerts, user["id"])
