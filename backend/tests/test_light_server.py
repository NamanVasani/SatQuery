"""The light server: a few measured checks run live, one at a time; saved real answers or a plain refusal for the rest."""

import asyncio
import base64
import gzip
import io
import json
import re
import struct
import time
import zlib

import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import accounts, heavy_work, light_server, main, monsoon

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
    and not light_server.may_run(method, path)
)
REFUSED = {"detail": light_server.REFUSAL, "code": "ready_only"}


def test_the_heavy_list_holds_every_satellite_route():
    paths = {path for _, path in HEAVY}
    live = set(light_server.LIVE_CHECKS)
    assert live == {"/api/flood-risk/area", "/api/nightlights/analyze"}  # only what was measured
    assert set(main.STARTS_HEAVY_WORK) - live <= paths
    assert set(light_server.KEY_FIELDS) - live <= paths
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
    assert reply.json() == REFUSED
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
    assert light.post("/api/analysis/flood-check", json=BOX).json() == REFUSED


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


# ---------------------------------------------------------------- live checks


AREA = {"bbox": [36.7, -1.4, 36.9, -1.2]}


@pytest.fixture
def risk(signed_in, monkeypatch):
    """Flood risk without its downloads: the checks that ran."""
    from app import flood_risk

    ran = []
    monkeypatch.setattr(flood_risk, "analyze_area", lambda bbox: ran.append(bbox) or {"title": "live"})
    monkeypatch.setattr(flood_risk, "_ANSWERS", heavy_work.KeptAnswers(1))
    monkeypatch.setattr(light_server, "index", lambda: {"places": [], "answers": {}})
    monkeypatch.setattr(main.settings, "user_daily_analyses", 30)
    main.user_daily_counts.clear()
    main.user_request_times.clear()
    signed_in.ran = ran
    return signed_in


def test_a_measured_check_runs_live_for_any_place_and_counts_for_the_day(risk, monkeypatch):
    assert risk.get("/api/auth/me").json()["live"] == ["/flood-risk", "/night-lights"]
    assert risk.post("/api/flood-risk/area", json=AREA).json() == {"title": "live"}
    assert risk.ran == [AREA["bbox"]]
    assert [used for _, used in main.user_daily_counts.values()] == [1]
    monkeypatch.setattr(main.settings, "user_daily_analyses", 1)
    assert risk.post("/api/flood-risk/area", json=AREA).status_code == 429


def test_a_saved_answer_wins_over_a_live_run(risk, monkeypatch, tmp_path):
    (tmp_path / "a.json").write_text('{"title": "saved"}')
    key = light_server.request_key("POST", "/api/flood-risk/area", "", AREA)
    monkeypatch.setattr(light_server, "READY_DIR", tmp_path)
    monkeypatch.setattr(
        light_server,
        "index",
        lambda: {"places": [], "answers": {key: {"file": "a.json", "type": "application/json", "on": "x"}}},
    )
    assert risk.post("/api/flood-risk/area", json=AREA).json() == {"title": "saved"}
    assert not risk.ran and not main.user_daily_counts


def test_live_checks_and_pdfs_never_run_together(risk, monkeypatch):
    """Two people's checks and a PDF at the same time: at most one works at any moment."""
    from app import flood_risk

    working, most = [], []

    def work(*_args):
        working.append(1)
        most.append(len(working))
        time.sleep(0.2)
        working.pop()
        return {"title": "live"}

    monkeypatch.setattr(flood_risk, "analyze_area", work)
    monkeypatch.setattr("app.account_routes.render_pdf", lambda *a: work() and b"%PDF-1")
    risk.put("/api/reports/report-0001", json=REPORT)
    other = TestClient(main.app, base_url="https://testserver")
    made = other.post("/api/auth/signup", json={"email": "two@example.org", "password": PASSWORD})
    other.headers["X-CSRF-Token"] = made.json()["csrf_token"]

    async def check():
        def client(person):
            return httpx.AsyncClient(
                transport=httpx.ASGITransport(main.app),
                base_url="https://testserver",
                headers=person.headers,
                cookies=person.cookies,
            )

        async with client(risk) as one, client(other) as two:
            box = {"bbox": [10.0, 10.0, 10.2, 10.2]}
            return await asyncio.gather(
                one.post("/api/flood-risk/area", json=AREA),
                two.post("/api/flood-risk/area", json=box),
                one.get("/api/reports/report-0001/pdf"),
            )

    assert [reply.status_code for reply in asyncio.run(check())] == [200, 200, 200]
    assert most == [1, 1, 1] and not heavy_work.QUEUE.busy() and not heavy_work.LIGHT.busy()


def test_a_long_line_says_busy_and_gives_the_count_back(risk, monkeypatch):
    monkeypatch.setattr(light_server, "WAIT_SECONDS", 0.3)
    somebody = heavy_work.QUEUE.join("somebody else")
    assert heavy_work.QUEUE.try_start(somebody)
    try:
        reply = risk.post("/api/flood-risk/area", json=AREA)
        assert reply.status_code == 503 and "busy with other people" in reply.json()["detail"]
        assert int(reply.headers["Retry-After"]) > 0 and not risk.ran
        assert [used for _, used in main.user_daily_counts.values()] == [0]
    finally:
        heavy_work.QUEUE.leave(somebody)


def test_a_stuck_run_never_lets_a_second_one_start(risk, monkeypatch):
    stuck = heavy_work.QUEUE.join("somebody else")
    assert heavy_work.QUEUE.try_start(stuck)
    stuck.started -= heavy_work.STUCK_SECONDS + 1
    try:
        assert risk.post("/api/flood-risk/area", json=AREA).status_code == 503
        assert not risk.ran and heavy_work.QUEUE.running == [stuck]
    finally:
        heavy_work.QUEUE.leave(stuck)


def test_a_live_run_has_the_short_time_limit_and_leaves_nothing_in_memory(risk, monkeypatch):
    from app import flood_risk

    seen = []

    def work(_bbox):
        seen.append(heavy_work.time_left(10_000))
        return {"title": "live"}

    monkeypatch.setattr(flood_risk, "analyze_area", work)
    flood_risk.load_model()
    assert risk.post("/api/flood-risk/area", json=AREA).status_code == 200
    assert light_server.RUN_SECONDS - 5 < seen[0] <= light_server.RUN_SECONDS
    assert flood_risk.load_model.cache_info().currsize == 0
    assert light_server.WAIT_SECONDS + light_server.RUN_SECONDS < 300  # nginx ends a silent request then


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
    folder = light_server.READY_DIR
    for answer in json.loads((folder / "index.json").read_text())["answers"].values():
        data = (folder / answer["file"]).read_bytes()
        text = gzip.decompress(data).decode() if answer.get("gzip") else ""
        assert not re.search(
            r"client_secret|access_token|sig=|/Users/|/Volumes/", text + json.dumps(answer["headers"])
        )
        for url in re.findall(r'"(data:image/[^"]+)"', text):
            accounts.decode_image(url)


def test_report_pictures_are_jpegs_of_the_same_size_in_the_pdf(light):
    out = io.BytesIO()
    Image.new("RGBA", (1920, 1080), (200, 30, 30, 0)).save(out, "PNG")
    photo = ("Photo", "image/jpeg", b"\xff\xd8\xffphoto")
    (name, kind, data), same = light_server.light_pictures([("Map", "image/png", out.getvalue()), photo])
    picture = Image.open(io.BytesIO(data))
    assert (name, kind, picture.format, picture.size) == ("Map", "image/jpeg", "JPEG", (1920, 1080))
    assert picture.getpixel((5, 5)) == (255, 255, 255) and same == photo


# ---- report pictures and PDFs on a small public server


def huge_png(side: int = 30_000) -> str:
    """A few hundred bytes that claim to be a picture of side x side pixels."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    head = struct.pack(">IIBBBBB", side, side, 8, 6, 0, 0, 0)
    data = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", head)
        + chunk(b"IDAT", zlib.compress(b"\0" * 1000))
        + chunk(b"IEND", b"")
    )
    assert len(data) < 1000
    return "data:image/png;base64," + base64.b64encode(data).decode()


def plain_png(width: int, height: int) -> str:
    out = io.BytesIO()
    Image.new("L", (width, height)).save(out, "PNG")
    return "data:image/png;base64," + base64.b64encode(out.getvalue()).decode()


REPORT = {"module": "Floods", "question": "Is it flooded?", "area": "Lagos", "answer": "No"}


@pytest.fixture
def signed_in(monkeypatch, tmp_path):
    """Signed in on the light server, with a small slot wait and its own database."""
    monkeypatch.setattr(main.settings, "satquery_light_server", True)
    monkeypatch.setattr(main.settings, "satquery_demo", False)
    monkeypatch.setattr(main.settings, "auth_required", True)
    monkeypatch.setattr(main.settings, "satquery_db_path", str(tmp_path / "app.db"))
    monkeypatch.setattr(light_server, "PDF_SLOT", light_server.PdfSlot())
    main.request_times.clear()
    client = TestClient(main.app, base_url="https://testserver")
    made = client.post("/api/auth/signup", json={"email": "pdf@example.org", "password": PASSWORD})
    assert made.status_code in (200, 201), made.text
    client.headers["X-CSRF-Token"] = made.json()["csrf_token"]
    return client


@pytest.mark.parametrize("side", [4001, 30_000])
def test_a_picture_claiming_a_huge_size_is_refused_everywhere(signed_in, side):
    body = {**REPORT, "images": {"Map": huge_png(side)}}
    for reply in (
        signed_in.put("/api/reports/report-huge", json=body),
        signed_in.post("/api/reports/pdf", json=body),
    ):
        assert reply.status_code == 422 and reply.json()["detail"] == "A report picture is too large."
    # One that was stored before the check existed.
    assert (
        signed_in.put(
            "/api/reports/report-old1", json={**REPORT, "images": {"Map": plain_png(9, 9)}}
        ).status_code
        == 200
    )
    with accounts.connect() as db:
        db.execute("UPDATE report_images SET data = ?", (base64.b64decode(huge_png(side).split(",")[1]),))
    reply = signed_in.get("/api/reports/report-old1/pdf")
    assert reply.status_code == 422 and reply.json()["detail"] == "A report picture is too large."
    assert not light_server.PDF_SLOT.people and not light_server.PDF_SLOT.free.locked()


def test_real_picture_sizes_pass_and_the_whole_report_is_counted(signed_in):
    tall = plain_png(1920, 3840)
    assert accounts.decode_image(tall)[0] == "image/png"
    six = {f"Map {i}": tall for i in range(6)}
    assert signed_in.put("/api/reports/report-many", json={**REPORT, "images": six}).status_code == 200
    # Pictures added by a later save count together with the ones already kept.
    reply = signed_in.put("/api/reports/report-many", json={**REPORT, "images": {"One more": tall}})
    assert reply.status_code == 422 and "together" in reply.json()["detail"]
    reply = signed_in.post("/api/reports/pdf", json={**REPORT, "images": {**six, "One more": tall}})
    assert reply.status_code == 422 and "together" in reply.json()["detail"]


def test_a_busy_pdf_slot_answers_503_and_blocks_nobody_else(signed_in, monkeypatch):
    signed_in.put("/api/reports/report-0001", json=REPORT)
    monkeypatch.setattr(light_server.PdfSlot, "WAIT_SECONDS", 0.2)
    slot, loaded = light_server.PDF_SLOT, []
    monkeypatch.setattr(accounts, "get_report", lambda *a: loaded.append(a))

    async def check():
        transport = httpx.ASGITransport(main.app)
        async with httpx.AsyncClient(
            transport=transport,
            base_url="https://testserver",
            headers=signed_in.headers,
            cookies=signed_in.cookies,
        ) as client:
            await slot.free.acquire()  # somebody else's PDF is being made
            waiting = asyncio.create_task(client.get("/api/reports/report-0001/pdf"))
            await asyncio.sleep(0.05)
            began = time.monotonic()
            again = await client.get("/api/reports/report-0001/pdf")  # the same person, a second PDF
            health = await client.get("/health")
            mine = await client.get("/api/reports")
            assert time.monotonic() - began < 0.15 and not waiting.done()  # answered while the PDF waits
            assert health.status_code == mine.status_code == 200
            late = await waiting
            slot.people.update({"a", "b", "c", "d"})  # the queue is full
            full = await client.get("/api/reports/report-0001/pdf")
            for reply in (again, late, full):
                assert reply.status_code == 503 and int(reply.headers["Retry-After"]) > 0
                assert "PDF" in reply.json()["detail"]
            assert not loaded  # no picture was read while waiting

    asyncio.run(check())


def test_the_pdf_slot_is_free_again_after_a_failure_or_a_cancel(signed_in, monkeypatch):
    signed_in.put("/api/reports/report-0001", json=REPORT)

    def broken(*_args):
        raise RuntimeError("no PDF")

    with monkeypatch.context() as patch:
        patch.setattr("app.account_routes.render_pdf", broken)
        with pytest.raises(RuntimeError):
            signed_in.get("/api/reports/report-0001/pdf")
    assert signed_in.get("/api/reports/report-0001/pdf").content.startswith(b"%PDF")

    async def cancelled():
        slot = light_server.PdfSlot()
        task = asyncio.create_task(slot.run(1, lambda: asyncio.sleep(60)))
        await asyncio.sleep(0.01)
        waiting = asyncio.create_task(slot.run(2, lambda: asyncio.sleep(60)))
        await asyncio.sleep(0.01)
        for one in (waiting, task):
            one.cancel()
        await asyncio.gather(task, waiting, return_exceptions=True)
        assert not slot.people and not slot.free.locked()

    asyncio.run(cancelled())


def test_the_full_version_has_no_pdf_slot(signed_in, monkeypatch):
    signed_in.put("/api/reports/report-0001", json=REPORT)
    monkeypatch.setattr(main.settings, "satquery_light_server", False)
    monkeypatch.setattr(light_server, "PDF_SLOT", None)
    monkeypatch.setattr(light_server, "small_pdf", None)
    assert signed_in.get("/api/reports/report-0001/pdf").content.startswith(b"%PDF")


def test_parallel_saves_cannot_pass_the_report_limit_together(signed_in):
    from concurrent.futures import ThreadPoolExecutor

    user = signed_in.get("/api/auth/me").json()["user"]["id"]
    tall = plain_png(1920, 3840)

    def save(i: int) -> bool:
        try:
            accounts.save_report(user, "report-race", {**REPORT, "images": {f"Map {i}": tall}})
            return True
        except accounts.AccountError:
            return False

    with ThreadPoolExecutor(8) as pool:
        saved = sum(pool.map(save, range(8)))
    with accounts.connect() as db:
        kept = db.execute("SELECT COUNT(*) FROM report_images WHERE report_id = 'report-race'").fetchone()[0]
    assert saved == kept == 6


@pytest.mark.parametrize(
    "kind", ["png parts", "png headers", "jpeg parts", "jpeg headers", "jpeg labels", "cut"]
)
def test_odd_picture_files_are_refused_from_their_labels(kind):
    png = base64.b64decode(plain_png(9, 9).split(",")[1])
    out = io.BytesIO()
    Image.new("RGB", (9, 9)).save(out, "JPEG")
    jpeg = out.getvalue()
    assert accounts.image_pixels(png) == accounts.image_pixels(jpeg) == 81
    note = struct.pack(">I", 0) + b"tEXt" + struct.pack(">I", zlib.crc32(b"tEXt"))
    frame = b"\xff\xc0\x00\x11\x08" + struct.pack(">HH", 60000, 60000) + b"\x03" + bytes(9)
    data = {
        "png parts": png[:33] + note * 100_000 + png[33:],
        "png headers": png[:33] + png[8:33] + png[33:],
        "jpeg parts": jpeg[:2] + b"\xff\xfe\x00\x02" * 100_000 + jpeg[2:],
        "jpeg headers": jpeg.replace(b"\xff\xda", frame + b"\xff\xda", 1),
        "jpeg labels": jpeg[:2] + b"\xff\xd0\x00\x04" + jpeg[2:],
        "cut": jpeg[:30],
    }[kind]
    with pytest.raises(accounts.AccountError):
        accounts.image_pixels(data)


def test_a_too_heavy_saved_report_is_not_loaded_on_the_light_server(signed_in, monkeypatch):
    signed_in.put("/api/reports/report-big1", json={**REPORT, "images": {"Map": plain_png(900, 900)}})
    monkeypatch.setattr(light_server, "MAX_REPORT", 100)
    for path in ("/api/reports/report-big1", "/api/reports/report-big1/pdf"):
        assert signed_in.get(path).status_code == 422


@pytest.mark.anyio
async def test_pdf_slot_tells_visitors_apart_behind_the_proxy(monkeypatch):
    seen = []

    async def run(person, make):
        seen.append(person)

    monkeypatch.setattr(main.settings, "satquery_light_server", True)
    monkeypatch.setattr(heavy_work, "client_address", lambda request: request.address)
    monkeypatch.setattr(light_server.PDF_SLOT, "run", run)
    from types import SimpleNamespace as Fake

    for address in ("a", "b"):
        await light_server.run_route(
            Fake(method="POST", url=Fake(path="/api/reports/pdf"), state=Fake(user=None), address=address),
            None,
        )
    assert seen == ["client:a", "client:b"]
