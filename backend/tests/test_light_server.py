"""The light server: saved real answers or a plain refusal for every satellite check, never a run."""

import gzip
import json
import re

import pytest
from fastapi.testclient import TestClient

from app import heavy_work, light_server, main, monsoon

BOX = {"west": 3.3, "south": 6.4, "east": 3.4, "north": 6.5}
PASSWORD = "a-long-test-password-1"


@pytest.fixture
def light(monkeypatch):
    monkeypatch.setattr(main.settings, "satquery_light_server", True)
    return TestClient(main.app)


@pytest.fixture
def ready(monkeypatch, tmp_path):
    """One small recorded answer of each kind."""
    (tmp_path / "files").mkdir()
    (tmp_path / "files/flood.json.gz").write_bytes(gzip.compress(b'{"answer": "saved"}'))
    (tmp_path / "files/photo.jpg").write_bytes(b"\xff\xd8\xffphoto")
    flood = light_server.request_key("POST", "/api/analysis/flood-check", "", BOX)
    photo = light_server.request_key("POST", "/api/satellite/image", "", {**BOX, "scene_id": "S2_A"})
    index = {
        "places": [{"id": "x", "page": "/flood", "name": "Lagos"}],
        "answers": {
            flood: {"file": "files/flood.json.gz", "type": "application/json", "gzip": True, "headers": {}, "on": "2026-12-27"},
            photo: {"file": "files/photo.jpg", "type": "image/jpeg", "headers": {"X-SatQuery-Provenance": "{}"}, "on": "2026-12-27"},
        },
    }  # fmt: skip
    monkeypatch.setattr(light_server, "READY_DIR", tmp_path)
    monkeypatch.setattr(light_server, "index", lambda: index)
    return index


def api_routes():
    for path, methods in main.app.openapi()["paths"].items():
        if path.startswith("/api/"):
            for method in methods:
                yield method.upper(), re.sub(r"\{[^}]+\}", "7", path)


HEAVY = sorted(
    (method, path)
    for method, path in api_routes()
    if not any(rule.fullmatch(f"{method} {path}") for rule in light_server.LIVE)
    and path != "/api/satellite/status"
)


def test_the_heavy_list_holds_every_satellite_route():
    paths = {path for _, path in HEAVY}
    assert set(main.STARTS_HEAVY_WORK) <= paths
    assert set(light_server.KEY_FIELDS) <= paths
    assert {
        "/api/planet/ask",
        "/api/watch/places/7/check",
        "/api/watch/run-due",
        "/api/admin/monsoon/run",
    } <= paths
    assert {"/api/crop-type/classify", "/api/analysis/landcover/reference", "/api/watch/places"} <= paths


@pytest.mark.parametrize("method,path", HEAVY)
def test_heavy_routes_are_refused_before_the_route_runs(light, monkeypatch, method, path):
    async def never(*_args, **_kwargs):
        raise AssertionError("the route ran")

    monkeypatch.setattr("starlette.routing.Router.app", never)
    monkeypatch.setattr(light_server, "index", lambda: {"places": [], "answers": {}})
    main.user_daily_counts.clear()
    reply = light.request(method, path, json={**BOX, "bbox": list(BOX.values())} if method != "GET" else None)
    assert reply.status_code == 503
    assert reply.json() == {"detail": light_server.REFUSAL}
    assert not main.user_daily_counts and not any(main.user_request_times.values())  # no quota used


def test_a_recorded_question_gets_its_saved_answer(light, ready):
    reply = light.post("/api/analysis/flood-check", json={**BOX, "country": "NGA", "date_to": None})
    assert reply.status_code == 200 and reply.json() == {"answer": "saved"}
    assert reply.headers["x-satquery-saved"] == "2026-12-27"
    image = light.post(
        "/api/satellite/image", json={**BOX, "scene_id": "S2_A", "width": 1920, "height": 1920}
    )
    assert image.content == b"\xff\xd8\xffphoto" and image.headers["content-type"] == "image/jpeg"
    assert image.headers["x-satquery-provenance"] == "{}"


@pytest.mark.parametrize("change", [{"west": 3.31}, {"date_to": "2026-08-31"}])
def test_another_area_or_date_is_refused(light, ready, change):
    assert light.post("/api/analysis/flood-check", json={**BOX, **change}).status_code == 503


@pytest.mark.parametrize(
    "change", [{"render": "ndvi"}, {"native": True}, {"preview": True}, {"scene_id": "S2_B"}]
)
def test_another_picture_is_refused(light, ready, change):
    assert light.post("/api/satellite/image", json={**BOX, "scene_id": "S2_A", **change}).status_code == 503


@pytest.mark.parametrize("body", [b"", b"not json", b"[]", b"null"])
def test_a_broken_body_is_refused(light, body):
    assert light.post("/api/analysis/flood-check", content=body).status_code == 503


def test_a_huge_body_is_refused(light, monkeypatch):
    monkeypatch.setattr(light_server, "MAX_BODY", 10)
    assert light.post("/api/analysis/flood-check", json=BOX).status_code == 503
    monkeypatch.setattr(light_server, "MAX_REPORT", 10)
    assert light.put("/api/reports/r-12345678", json=BOX).status_code == 413


def test_accounts_and_reports_still_work(light, monkeypatch):
    monkeypatch.setattr(main.settings, "auth_required", True)
    assert light.get("/api/ready").status_code == 401  # saved results need a sign-in, like everything else
    assert light.get("/api/auth/me").json()["light"] is True
    made = light.post("/api/auth/signup", json={"email": "a@example.org", "password": PASSWORD}).json()
    assert made["light"] is True
    light.headers["X-CSRF-Token"] = made["csrf_token"]
    assert light.get("/api/ready").status_code == 200
    report = {"kind": "simple", "module": "Flood check", "question": "q", "area": "a", "answer": "b", "details": [],
              "limitations": [], "credits": [], "charts": [], "images": {}, "data": {}}  # fmt: skip
    assert light.put("/api/reports/r-12345678", json=report).status_code == 200
    assert light.get("/api/reports/r-12345678/pdf").content.startswith(b"%PDF")
    assert light.get("/api/satellite/status").json()["ok"] is True
    assert light.post("/api/analysis/flood-check", json=BOX).json() == {"detail": light_server.REFUSAL}


def test_light_reads_stay_live(light):
    assert light.get("/api/places/regions/BGD").status_code == 200
    assert light.get("/api/nightlights/status").status_code == 200


def test_health_reports_the_light_server(light):
    assert light.get("/health").json()["light"] is True


def test_no_heavy_run_can_start_even_from_inside(light):
    with pytest.raises(main.HTTPException) as refused:
        with heavy_work.slot_in_thread():
            pass
    assert refused.value.status_code == 503 and refused.value.detail == light_server.REFUSAL


@pytest.mark.anyio
async def test_no_background_checks_start(light, monkeypatch):
    monkeypatch.setattr(main.settings, "monsoon_scheduler", True)
    await monsoon.start_scheduler()
    assert monsoon._scheduler is None
    main.app.state.watcher = None
    await main._start_watcher()
    assert main.app.state.watcher is None


@pytest.fixture
def anyio_backend():
    return "asyncio"


# ---------------------------------------------------------------- off (the default): nothing changes


def test_off_by_default_and_silent():
    assert main.Settings(_env_file=None).satquery_light_server is False
    client = TestClient(main.app)
    assert "light" not in client.get("/health").json()
    assert "light" not in client.get("/api/auth/me").json()
    assert client.get("/api/ready").status_code == 404


def test_off_never_looks_at_the_recordings(monkeypatch):
    async def never(_request):
        raise AssertionError("asked for a recording")

    monkeypatch.setattr(light_server, "answer", never)
    assert TestClient(main.app).post("/api/analysis/flood-check", json={}).status_code == 422


# ---------------------------------------------------------------- the recordings in the repository


def test_recordings_are_complete_and_small():
    index = json.loads((light_server.READY_DIR / "index.json").read_text())
    files = {answer["file"] for answer in index["answers"].values()}
    kept = {f"files/{path.name}" for path in (light_server.READY_DIR / "files").iterdir()}
    assert files == kept
    assert (
        sum(path.stat().st_size for path in (light_server.READY_DIR / "files").iterdir()) < 40 * 1024 * 1024
    )
    pages = [place["page"] for place in index["places"]]
    expected = {"/flood", "/flood-risk", "/monsoon", "/radar", "/farm", "/crop-type", "/crop-atlas",
                "/analysis", "/change", "/landcover", "/night-lights", "/city-report"}  # fmt: skip
    assert set(pages) == expected and all(2 <= pages.count(page) <= 3 for page in expected)
    assert len({place["iso3"] for place in index["places"]}) >= 10  # worldwide
    for place in index["places"]:
        assert place["about"] and place["recorded_on"]


def test_recordings_hold_no_secret_and_no_picture_that_reports_refuse():
    from app.accounts import decode_image

    folder = light_server.READY_DIR
    for answer in json.loads((folder / "index.json").read_text())["answers"].values():
        data = (folder / answer["file"]).read_bytes()
        text = gzip.decompress(data).decode() if answer.get("gzip") else ""
        assert not re.search(
            r"client_secret|access_token|sig=|/Users/|/Volumes/", text + json.dumps(answer["headers"])
        )
        for url in re.findall(r'"(data:image/[^"]+)"', text):
            decode_image(url)


def test_report_pictures_are_jpegs_of_the_same_size_in_the_pdf(light):
    import io

    from PIL import Image

    out = io.BytesIO()
    Image.new("RGBA", (1920, 1080), (200, 30, 30, 0)).save(out, "PNG")
    photo = ("Photo", "image/jpeg", b"\xff\xd8\xffphoto")
    (name, kind, data), same = light_server.light_pictures([("Map", "image/png", out.getvalue()), photo])
    picture = Image.open(io.BytesIO(data))
    assert (name, kind, picture.format, picture.size) == ("Map", "image/jpeg", "JPEG", (1920, 1080))
    assert picture.getpixel((5, 5)) == (255, 255, 255) and same == photo
