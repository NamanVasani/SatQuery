"""Watch my places: storage, quota-saving checks, alerts, pause on 403, routes and the PDF Before/After order.

No live Copernicus calls: a recorded-style fake client returns catalogue scenes and index rasters.
"""

import asyncio
from datetime import datetime, timedelta, timezone

import numpy as np
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app import accounts, main, watch
from app.models import Scene
from app.report_pdf import before_after_first

ORIGIN = "http://127.0.0.1:3000"
BOX = [72.55, 23.0, 72.59, 23.04]  # about 4 km, like "Use my location"


@pytest.fixture(autouse=True)
def clean_meta(monkeypatch):
    monkeypatch.delenv("SATQUERY_WATCH_DAILY_CAP", raising=False)
    with watch.connect() as db:
        db.execute("DELETE FROM watch_meta")
    yield


def user(email="watcher@example.com") -> int:
    return accounts.create_user(email, "correct horse 1")["id"]


def scene(day: str, scene_id: str | None = None, cloud: float = 5.0) -> Scene:
    return Scene(
        id=scene_id or f"S2_{day}",
        datetime=f"{day}T10:30:00Z",
        cloud_cover=cloud,
        bbox=[72.0, 22.5, 73.0, 23.5],
    )


class FakeCDSE:
    """Catalogue search + index rasters. `share` = fraction of pixels above each index's threshold."""

    def __init__(self, scenes=(), share=None, valid=1.0, fail=None):
        self.scenes = list(scenes)
        self.share = share or {"ndwi": 0.10, "ndvi": 0.40, "ndbi": 0.20}
        self.valid = valid
        self.fail = fail
        self.searches = 0
        self.processed = 0

    async def search(self, params):
        self.searches += 1
        return [s for s in self.scenes if params.date_from <= s.datetime.date() <= params.date_to]

    async def index_data(self, request, scene, index):
        assert (request.width, request.height) == (watch.GRID, watch.GRID)
        assert request.scene_id == scene.id
        if self.fail:
            raise self.fail
        self.processed += 1
        values = np.full((request.height, request.width), -1.0, dtype="float32")
        rows = int(round(self.share[index] * request.height))
        values[:rows] = 1.0
        mask = np.zeros_like(values, dtype=bool)
        mask[:, : int(round(self.valid * request.width))] = True
        if self.valid < 1:
            values[:rows] = 1.0
        return values, mask, None


def today(offset=0) -> str:
    return (datetime.now(timezone.utc).date() + timedelta(days=offset)).isoformat()


def run(coro):
    return asyncio.run(coro)


def test_places_crud_limits_and_isolation():
    a, b = user("a@example.com"), user("b@example.com")
    place = watch.add_place(a, "  Home   farm ", BOX, ["water", "vegetation", "nope", "water"])
    assert place["name"] == "Home farm" and place["questions"] == ["water", "vegetation"]
    assert place["state"] == "waiting"
    with pytest.raises(watch.WatchError, match="too big"):
        watch.add_place(a, "Too big", [70, 20, 73, 23], ["water"])
    with pytest.raises(watch.WatchError, match="at least one"):
        watch.add_place(a, "Nothing", BOX, ["unknown"])
    for i in range(watch.MAX_PLACES - 1):
        watch.add_place(a, f"P{i}", BOX, ["water"])
    with pytest.raises(watch.WatchError, match="up to 5") as err:
        watch.add_place(a, "Sixth", BOX, ["water"])
    assert err.value.status == 409
    # Another user cannot see, change or delete them.
    assert watch.list_places(b) == []
    assert watch.update_place(b, place["id"], "x", None) is None
    assert not watch.delete_place(b, place["id"])
    changed = watch.update_place(a, place["id"], "Farm", ["built_up"])
    assert changed["name"] == "Farm" and changed["questions"] == ["built_up"]
    assert watch.delete_place(a, place["id"])
    assert len(watch.list_places(a)) == watch.MAX_PLACES - 1


def test_no_new_clear_scene_spends_no_processing():
    uid = user()
    place = watch.add_place(uid, "Lake", BOX, ["water"])
    client = FakeCDSE(scenes=[scene(today(-2), cloud=80)])  # only a cloudy one
    result = run(watch.check_place(client, uid, place))
    assert result["state"] == "no_new_scene" and result["processed"] == 0
    assert client.searches == 1 and client.processed == 0
    assert watch.spent_today() == 0
    assert "Nothing was processed" in watch.get_place(uid, place["id"])["message"]


def test_baseline_then_meaningful_change_creates_alerts():
    uid = user()
    place = watch.add_place(uid, "Lake", BOX, ["water", "vegetation", "built_up"])
    client = FakeCDSE(scenes=[scene(today(-10))])
    first = run(watch.check_place(client, uid, place))
    assert first["state"] == "ok" and first["processed"] == 3
    alerts = watch.list_alerts(uid)
    assert alerts["unread"] == 1 and alerts["alerts"][0]["kind"] == "baseline"
    stored = watch.get_place(uid, place["id"])
    assert stored["last_values"] == {"water": 10.16, "vegetation": 39.84, "built_up": 19.92}
    assert stored["last_scene_date"] == today(-10)

    # Same scene again: nothing new, nothing processed.
    again = run(watch.check_place(client, uid, stored))
    assert again["state"] == "no_new_scene" and client.processed == 3

    # New image: water +10 points (alert), vegetation -1 (below threshold), built-up +5 (alert).
    client.scenes.append(scene(today(-3)))
    client.share = {"ndwi": 0.20, "ndvi": 0.39, "ndbi": 0.25}
    second = run(watch.check_place(client, uid, watch.get_place(uid, place["id"])))
    assert second["state"] == "ok"
    titles = [a["title"] for a in watch.list_alerts(uid)["alerts"]]
    assert "More surface water" in titles and "New built-up surface" in titles
    assert "Vegetation dropped" not in titles
    assert watch.spent_today() == 6
    watch.mark_read(uid, None)
    assert watch.list_alerts(uid)["unread"] == 0


def test_vegetation_drop_alerts_but_rise_does_not():
    q = watch.QUESTIONS["vegetation"]
    assert watch.compare(q, 40, 30) == ("drop", "Vegetation dropped")
    assert watch.compare(q, 30, 40) is None
    assert watch.compare(watch.QUESTIONS["water"], 10, 6) == ("drop", "Less surface water")
    assert watch.compare(watch.QUESTIONS["built_up"], 10, 11) is None


def test_cloudy_pixels_skip_scene_without_baseline():
    uid = user()
    place = watch.add_place(uid, "Field", BOX, ["vegetation"])
    client = FakeCDSE(scenes=[scene(today(-1))], valid=0.3)
    result = run(watch.check_place(client, uid, place))
    assert result["state"] == "too_cloudy"
    stored = watch.get_place(uid, place["id"])
    assert stored["last_scene_date"] == today(-1) and stored["last_values"] == {}


def test_daily_cap_stops_processing(monkeypatch):
    monkeypatch.setenv("SATQUERY_WATCH_DAILY_CAP", "2")
    uid = user()
    place = watch.add_place(uid, "Town", BOX, ["water", "vegetation", "built_up"])
    client = FakeCDSE(scenes=[scene(today(-1))])
    result = run(watch.check_place(client, uid, place))
    assert result["state"] == "capped" and client.processed == 0


def test_quota_403_pauses_all_watching():
    uid = user()
    first = watch.add_place(uid, "One", BOX, ["water"])
    second = watch.add_place(uid, "Two", BOX, ["water"])
    client = FakeCDSE(
        scenes=[scene(today(-1))], fail=HTTPException(502, "Sentinel Hub image processing failed (403)")
    )
    summary = run(watch.run_due_checks(client))
    assert summary["checked"] == 1  # stopped after the first refusal
    assert watch.pause_state()["paused"]
    assert watch.get_place(uid, first["id"])["state"] == "paused"
    assert watch.get_place(uid, second["id"])["state"] == "waiting"
    # While paused, nothing is searched or processed.
    client.fail = None
    searches = client.searches
    assert run(watch.run_due_checks(client))["skipped"] == "paused"
    assert client.searches == searches and client.processed == 0


def test_broken_key_skips_scheduled_run_and_not_due_places_wait():
    uid = user()
    place = watch.add_place(uid, "One", BOX, ["water"])
    client = FakeCDSE(scenes=[scene(today(-1))])

    async def broken():
        return False

    assert run(watch.run_due_checks(client, broken))["skipped"] == "satellite key not working"
    assert client.searches == 0
    run(watch.run_due_checks(client))
    assert client.processed == 1
    assert not watch.is_due(watch.get_place(uid, place["id"]))
    assert run(watch.run_due_checks(client))["checked"] == 0


@pytest.fixture
def signed_in(monkeypatch):
    monkeypatch.setattr(main.settings, "auth_required", True)
    client = TestClient(main.app, base_url="https://testserver", headers={"Origin": ORIGIN})
    response = client.post("/api/auth/signup", json={"email": "route@example.com", "password": "correct horse 1"})
    client.headers[accounts.CSRF_HEADER] = response.json()["csrf_token"]
    return client


def test_routes_and_manual_check_allowance(signed_in, monkeypatch):
    fake = FakeCDSE()
    monkeypatch.setattr(main.app.state, "watch_client", lambda: fake)
    listing = signed_in.get("/api/watch/places").json()
    assert listing["places"] == [] and listing["max_places"] == 5
    assert [q["id"] for q in listing["questions"]] == ["flood", "night_lights", "water", "vegetation", "built_up"]
    created = signed_in.post("/api/watch/places", json={"name": "Home", "bbox": BOX, "questions": ["water"]})
    assert created.status_code == 200, created.text
    pid = created.json()["id"]
    too_big = signed_in.post("/api/watch/places", json={"name": "X", "bbox": [70, 20, 73, 23], "questions": ["water"]})
    assert too_big.status_code == 422
    for left in (2, 1, 0):
        checked = signed_in.post(f"/api/watch/places/{pid}/check")
        assert checked.status_code == 200 and checked.json()["checks_left_today"] == left
        assert checked.json()["processed"] == 0
    assert signed_in.post(f"/api/watch/places/{pid}/check").status_code == 429
    assert signed_in.put(f"/api/watch/places/{pid}", json={"questions": ["vegetation"]}).json()["questions"] == [
        "vegetation"
    ]
    assert signed_in.get("/api/watch/alerts").json() == {"unread": 0, "alerts": []}
    assert signed_in.post("/api/watch/alerts/read", json={}).status_code == 200
    assert signed_in.delete(f"/api/watch/places/{pid}").status_code == 200
    assert signed_in.delete(f"/api/watch/places/{pid}").status_code == 404


def test_watch_routes_need_sign_in(monkeypatch):
    monkeypatch.setattr(main.settings, "auth_required", True)
    client = TestClient(main.app, base_url="https://testserver")
    assert client.get("/api/watch/places").status_code == 401
    assert client.get("/api/watch/alerts").status_code == 401


def test_pdf_puts_before_and_after_first():
    images = [("NDVI highlight 2017", "", b""), ("After (2025-03-01)", "", b""), ("Before (2017-02-11)", "", b"")]
    assert [name for name, _, _ in before_after_first(images)] == [
        "Before (2017-02-11)",
        "After (2025-03-01)",
        "NDVI highlight 2017",
    ]
