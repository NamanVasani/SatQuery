"""My places + alerts: new flooding, night lights drop, e-mail copies, daily limits, the cron hook.

No live satellite or NASA calls: fake radar client and fake night-light pictures.
"""

import asyncio
from datetime import datetime, timedelta, timezone

import numpy as np
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app import accounts, alert_email, main, watch, watch_checks, watch_routes
from app.models import Scene

ORIGIN = "http://127.0.0.1:3000"
BOX = [72.55, 23.0, 72.59, 23.04]
STATE_BOX = [72.0, 22.0, 73.8, 23.8]  # a state-sized sample box (~180 km)


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    monkeypatch.delenv("SATQUERY_WATCH_DAILY_CAP", raising=False)
    with watch.connect() as db:
        db.execute("DELETE FROM watch_meta")
    watch_routes._last_visit_check.clear()
    yield


def user(email="alerts@example.com") -> int:
    return accounts.create_user(email, "correct horse 1")["id"]


def day(offset=0) -> str:
    return (datetime.now(timezone.utc).date() + timedelta(days=offset)).isoformat()


def sar_scene(d: str, sid: str) -> Scene:
    return Scene(id=sid, datetime=f"{d}T01:00:00Z", cloud_cover=0, bbox=[72.0, 22.5, 73.0, 23.5])


class FakeRadar:
    """search_sar + sar_data. `wet` = share of the place that is dark (flooded) in the latest pass."""

    def __init__(self, wet=0.0, pass_id="S1_new"):
        self.wet = wet
        self.pass_id = pass_id
        self.processed = 0

    async def search_sar(self, params):
        if params.date_to >= datetime.now(timezone.utc).date() - timedelta(days=1):
            return [sar_scene(day(-3), self.pass_id)]
        return [sar_scene(params.date_from.isoformat(), "S1_dry")]

    async def sar_data(self, request, scene):
        self.processed += 1
        assert (request.width, request.height) == (watch_checks.FLOOD_GRID, watch_checks.FLOOD_GRID)
        vv = np.full((request.height, request.width), -10.0, dtype="float32")  # land
        if scene.id != "S1_dry":
            vv[: int(round(self.wet * request.height))] = -22.0  # newly dark = water
        mask = np.ones_like(vv, dtype=bool)
        return vv, vv.copy(), mask, None


def run(coro):
    return asyncio.run(coro)


def test_state_sized_box_and_new_questions_can_be_saved():
    uid = user()
    place = watch.add_place(uid, "Gujarat sample", STATE_BOX, ["vegetation", "flood", "night_lights", "bogus"])
    assert place["questions"] == ["vegetation", "flood", "night_lights"]
    with pytest.raises(watch.WatchError, match="too big"):
        watch.add_place(uid, "India", [68, 8, 97, 35], ["flood"])


def test_thresholds():
    assert not watch_checks.flood_alert(None, 0.5)  # under 1% of the place: not a flood
    assert watch_checks.flood_alert(None, 3.0)
    assert not watch_checks.flood_alert(3.0, 3.5)  # same flood as last time: no new alert
    assert watch_checks.flood_alert(3.0, 6.0)
    assert watch_checks.night_drop(10.0, 6.0) == pytest.approx(0.4)
    assert watch_checks.night_drop(10.0, 8.0) is None  # 20% dip: normal variation
    assert watch_checks.night_drop(0.2, 0.0) is None  # dark place: too dim to judge
    assert watch_checks.night_drop(None, 1.0) is None


def test_flood_baseline_then_new_flooding_alert(monkeypatch):
    monkeypatch.setattr(watch_checks, "default_fetch_night", lambda d, b: None)
    uid = user()
    place = watch.add_place(uid, "Surat river", BOX, ["flood"])
    radar = FakeRadar(wet=0.0, pass_id="S1_a")
    first = run(watch.check_place(radar, uid, place))
    assert first["state"] == "ok" and first["processed"] == 2
    kinds = [a["kind"] for a in watch.list_alerts(uid)["alerts"]]
    assert kinds == ["baseline"]
    # Same pass again: nothing is processed.
    again = run(watch.check_place(radar, uid, watch.get_place(uid, place["id"])))
    assert again["processed"] == 0 and radar.processed == 2
    # A new pass with 10% newly dark land -> "New flooding".
    flooded = FakeRadar(wet=0.10, pass_id="S1_b")
    run(watch.check_place(flooded, uid, watch.get_place(uid, place["id"])))
    alerts = watch.list_alerts(uid)["alerts"]
    assert alerts[0]["title"] == "New flooding" and "newly under water" in alerts[0]["message"]
    assert watch.get_place(uid, place["id"])["last_values"]["flood"] == pytest.approx(10.0, abs=0.5)


def test_flood_respects_daily_allowance(monkeypatch):
    monkeypatch.setenv("SATQUERY_WATCH_DAILY_CAP", "1")
    uid = user()
    place = watch.add_place(uid, "River", BOX, ["flood"])
    radar = FakeRadar(wet=0.2)
    result = run(watch.check_place(radar, uid, place))
    assert result["state"] == "capped" and radar.processed == 0
    assert watch.list_alerts(uid)["alerts"] == []


def test_night_lights_drop_alert():
    uid = user()
    place = watch.add_place(uid, "Town", BOX, ["night_lights"])
    bright = lambda d, b: np.full((8, 8), 10.0)  # noqa: E731
    dark = lambda d, b: np.full((8, 8), 4.0)  # noqa: E731
    today = datetime.now(timezone.utc).date()
    first = run(watch_checks.check_night_lights(place, {}, today, bright))
    assert first["value"] == pytest.approx(10.0) and first["alert"] is None
    dropped = run(watch_checks.check_night_lights(place, {"night_lights": 10.0}, today, dark))
    kind, title, message, _ = dropped["alert"]
    assert (kind, title) == ("drop", "Night lights dropped") and "60%" in message
    nothing = run(watch_checks.check_night_lights(place, {}, today, lambda d, b: None))
    assert nothing["state"] == "no_new_scene" and nothing["value"] is None


def test_night_lights_alert_saved_through_check_place(monkeypatch):
    uid = user()
    place = watch.add_place(uid, "Town", BOX, ["night_lights"])
    monkeypatch.setattr(watch_checks, "default_fetch_night", lambda d, b: np.full((8, 8), 12.0))
    run(watch.check_place(None, uid, place))
    monkeypatch.setattr(watch_checks, "default_fetch_night", lambda d, b: np.full((8, 8), 3.0))
    result = run(watch.check_place(None, uid, watch.get_place(uid, place["id"])))
    assert result["processed"] == 0  # NASA pictures are free: no Copernicus allowance used
    titles = [a["title"] for a in watch.list_alerts(uid)["alerts"]]
    assert titles == ["Night lights dropped", "Watching started"]


def test_email_is_off_without_smtp_and_sent_when_configured(monkeypatch):
    s = main.settings
    assert not alert_email.configured()
    sent = []
    monkeypatch.setattr(alert_email, "send", lambda to, alerts, app_url="": sent.append((to, alerts)) or True)
    uid = user("farmer@example.com")
    place = watch.add_place(uid, "Town", BOX, ["night_lights"])
    monkeypatch.setattr(watch_checks, "default_fetch_night", lambda d, b: np.full((8, 8), 12.0))
    run(watch.check_place(None, uid, place))
    monkeypatch.setattr(s, "smtp_host", "smtp.example.com")
    monkeypatch.setattr(s, "smtp_username", "sender@example.com")
    monkeypatch.setattr(s, "smtp_password", SecretStr("app-password"))
    assert alert_email.configured()
    monkeypatch.setattr(watch_checks, "default_fetch_night", lambda d, b: np.full((8, 8), 2.0))
    run(watch.check_place(None, uid, watch.get_place(uid, place["id"])))
    assert len(sent) == 1 and sent[0][0] == "farmer@example.com"
    assert [a["title"] for a in sent[0][1]] == ["Night lights dropped"]  # the baseline is not e-mailed
    message = alert_email.build_message("farmer@example.com", sent[0][1])
    assert message["Subject"].startswith("SatQuery alert: Night lights dropped") and message["From"] == "sender@example.com"
    # The person turns e-mails off: no more e-mails.
    watch.set_email(uid, False)
    assert watch.status_summary(uid)["email"] == {"available": True, "on": False}
    monkeypatch.setattr(watch_checks, "default_fetch_night", lambda d, b: np.full((8, 8), 12.0))
    run(watch.check_place(None, uid, watch.get_place(uid, place["id"])))
    monkeypatch.setattr(watch_checks, "default_fetch_night", lambda d, b: np.full((8, 8), 1.0))
    run(watch.check_place(None, uid, watch.get_place(uid, place["id"])))
    assert len(sent) == 1


def test_send_never_raises_on_smtp_failure(monkeypatch):
    s = main.settings
    monkeypatch.setattr(s, "smtp_host", "127.0.0.1")
    monkeypatch.setattr(s, "smtp_port", 1)
    monkeypatch.setattr(s, "smtp_username", "sender@example.com")
    monkeypatch.setattr(s, "smtp_password", SecretStr("x"))
    alert = {"title": "New flooding", "place_name": "River", "message": "m"}
    assert alert_email.send("me@example.com", [alert]) is False


@pytest.fixture
def signed_in(monkeypatch):
    monkeypatch.setattr(main.settings, "auth_required", True)
    accounts.create_user("route@example.com", "correct horse 1")
    client = TestClient(main.app, base_url="https://testserver", headers={"Origin": ORIGIN})
    response = client.post("/api/auth/login", json={"email": "route@example.com", "password": "correct horse 1"})
    client.headers[accounts.CSRF_HEADER] = response.json()["csrf_token"]
    return client


def test_check_now_counts_toward_daily_analyses(signed_in, monkeypatch):
    monkeypatch.setattr(main.app.state, "watch_client", lambda: FakeRadar())
    monkeypatch.setattr(watch_checks, "default_fetch_night", lambda d, b: None)
    monkeypatch.setattr(main.settings, "user_daily_analyses", 1)
    main.user_daily_counts.clear()
    lights = signed_in.post("/api/watch/places", json={"name": "Lights", "bbox": BOX, "questions": ["night_lights"]})
    flood = signed_in.post("/api/watch/places", json={"name": "Flood", "bbox": BOX, "questions": ["flood"]})
    # Night lights use free NASA pictures: not counted.
    assert signed_in.post(f"/api/watch/places/{lights.json()['id']}/check").status_code == 200
    assert signed_in.post(f"/api/watch/places/{flood.json()['id']}/check").status_code == 200
    blocked = signed_in.post(f"/api/watch/places/{flood.json()['id']}/check")
    assert blocked.status_code == 429 and "tomorrow" in blocked.json()["detail"]
    main.user_daily_counts.clear()


def test_check_now_that_gets_no_turn_costs_nothing(signed_in, monkeypatch):
    from app import heavy_work

    monkeypatch.setattr(heavy_work, "QUEUE", heavy_work.HeavyQueue(slots=1))
    monkeypatch.setattr(main.app.state, "watch_client", lambda: FakeRadar())
    monkeypatch.setattr(main.settings, "user_daily_analyses", 5)
    main.user_daily_counts.clear()
    place = signed_in.post("/api/watch/places", json={"name": "Flood", "bbox": BOX, "questions": ["flood"]}).json()
    uid = signed_in.get("/api/auth/me").json()["user"]["id"]
    tickets = [heavy_work.QUEUE.join(f"user:{uid}") for _ in range(2)]
    assert signed_in.post(f"/api/watch/places/{place['id']}/check").status_code == 429
    assert [used for _, used in main.user_daily_counts.values()] == [0]
    for ticket in tickets:
        heavy_work.QUEUE.leave(ticket)
    done = signed_in.post(f"/api/watch/places/{place['id']}/check").json()
    assert done["checks_left_today"] == watch.MANUAL_CHECKS_PER_DAY - 1
    main.user_daily_counts.clear()


def test_email_choice_route(signed_in):
    assert signed_in.get("/api/watch/places").json()["email"] == {"available": False, "on": True}
    assert signed_in.post("/api/watch/email", json={"on": False}).json()["on"] is False
    assert signed_in.get("/api/watch/places").json()["email"]["on"] is False


def test_run_due_needs_the_secret(monkeypatch):
    monkeypatch.setattr(main.settings, "auth_required", True)
    client = TestClient(main.app, base_url="https://testserver")
    assert client.post("/api/watch/run-due").status_code == 404  # off without WATCH_CRON_SECRET
    monkeypatch.setattr(main.settings, "watch_cron_secret", SecretStr("s3cret-value"))
    monkeypatch.setattr(main.app.state, "watch_client", lambda: FakeRadar())
    assert client.post("/api/watch/run-due", headers={"X-Watch-Secret": "wrong"}).status_code == 404
    ok = client.post("/api/watch/run-due", headers={"X-Watch-Secret": "s3cret-value"})
    assert ok.status_code == 200 and "checked" in ok.json()


def test_no_clear_pixels_tries_older_scene_instead_of_pausing():
    from fastapi import HTTPException as Http

    class EdgeScene:
        """The newest scene has no clear pixels here (422); the one before is fine."""

        def __init__(self):
            self.tried = []

        async def search(self, params):
            return [
                Scene(id="new", datetime=f"{day(-1)}T10:00:00Z", cloud_cover=0, bbox=[72, 22.5, 73, 23.5]),
                Scene(id="old", datetime=f"{day(-4)}T10:00:00Z", cloud_cover=5, bbox=[72, 22.5, 73, 23.5]),
            ]

        async def index_data(self, request, scene, index):
            self.tried.append(scene.id)
            if scene.id == "new":
                raise Http(422, "No clear satellite pixels were found for this area and these dates.")
            values = np.full((request.height, request.width), 0.6, dtype="float32")
            return values, np.ones_like(values, dtype=bool), None

    uid = user()
    place = watch.add_place(uid, "Farm", BOX, ["vegetation"])
    client = EdgeScene()
    result = run(watch.check_place(client, uid, place))
    assert result["state"] == "ok" and client.tried == ["new", "old"]
    assert not watch.pause_state()["paused"]
    assert watch.get_place(uid, place["id"])["last_scene_date"] == day(-4)
