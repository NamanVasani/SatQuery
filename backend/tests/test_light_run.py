"""Heavy checks in their own copy (light_run), and what an outside visitor could try with them."""

import asyncio
import os
import threading
import time
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from fastapi import HTTPException
from starlette.requests import Request

from app import accounts, heavy_work, light_run, light_server, main, models

BOX = {"west": 3.3, "south": 6.4, "east": 3.4, "north": 6.5}
WHEN = {"date_from": "2026-01-01", "date_to": "2026-02-01"}


# ---------------------------------------------------------------- 1. a fork and the database connection


class Pool:
    closed = 0

    def close(self):
        self.closed += 1


def test_the_starter_is_forked_only_after_the_database_connections_are_closed(monkeypatch):
    pool, seen = Pool(), []
    monkeypatch.setattr(accounts, "_pool", pool)
    monkeypatch.setattr(light_run.sys, "platform", "linux")
    monkeypatch.setattr(light_run.sys, "modules", {k: v for k, v in light_run.sys.modules.items() if k != "pytest"})
    monkeypatch.setattr(light_run, "_starter", None)
    monkeypatch.setattr(light_run.gc, "freeze", lambda: None)
    monkeypatch.setattr(light_run.os, "fork", lambda: seen.append((accounts._pool, pool.closed)) or 4242)
    assert light_run.start()
    assert seen == [(None, 1)]


@pytest.mark.skipif(not hasattr(os, "fork"), reason="needs fork")
def test_a_forked_copy_lets_go_of_the_connection_without_closing_it(monkeypatch):
    pool = Pool()
    monkeypatch.setattr(accounts, "_pool", pool)
    accounts._pool_lock.acquire()  # another thread was opening the pool at that very moment
    read, write = os.pipe()
    try:
        pid = os.fork()
        if pid == 0:
            free = accounts._pool_lock.acquire(timeout=1)
            kept = any(item is pool for item in accounts._not_ours)  # so Python never deletes (= closes) it
            os.write(write, f"{accounts._pool is None} {pool.closed} {free} {kept}".encode())
            os._exit(0)
        os.waitpid(pid, 0)
        assert os.read(read, 100) == b"True 0 True True"
        assert accounts._pool is pool  # the API keeps its own
    finally:
        accounts._pool_lock.release()
        os.close(read)
        os.close(write)


def test_the_copy_cannot_open_the_database(monkeypatch):
    from app import city_report, country_check, crop_world, flood_features, key_store, landcover_s2, nightlights, providers

    for owner, name in (
        (accounts, "connect"), (key_store, "_read"), (key_store, "_write"), (key_store, "_cache"),
        (providers, "_READ_SLOTS"), (providers, "SCL_LOOKAHEAD"), (providers, "prefetch_picture_bands"),
        (providers, "LEAN"), (providers, "ANALYSIS_OVERVIEW_TOLERANCE"), (crop_world, "PREDICT_THREADS"),
        (crop_world, "MAX_SIDE_PX"), (landcover_s2, "PREDICT_THREADS"), (landcover_s2, "PREDICT_ROWS"),
        (country_check, "check"), (country_check, "check_not_open_sea"), (flood_features, "monthly_rain"),
        (flood_features, "rain_grid"), (nightlights, "PERIOD_WORKERS"), (nightlights, "COUNTRY_DAYS_AT_ONCE"),
        (nightlights, "COUNTRY_LONG_SIDE"), (city_report, "PARTS_AT_ONCE"), (city_report, "BANDS_AT_ONCE"),
        (city_report, "SHARP_AT_ONCE"), (city_report, "SCENES_AT_ONCE"), (city_report, "PART_WAIT"),
        (city_report, "SCORE_WAIT"), (city_report, "FULL_HD"), (city_report, "_REPORTS"), (providers.WINDOWS, "limit"),
    ):  # fmt: skip
        monkeypatch.setattr(owner, name, {} if name == "_cache" else getattr(owner, name))
    light_server.tune_copy({providers.SETTINGS_NAME: '{"force": "planetary"}'})
    with pytest.raises(RuntimeError), accounts.connect():
        pass
    assert providers.read_settings()["force"] == "planetary"
    assert key_store.stored_credentials() is None
    key_store.record_processing(True)  # writes nothing, breaks nothing


# ---------------------------------------------------------------- 2. the list of runs


def ask(owner: str, path: str = "/api/analysis/sar", run: str = "run-00000001", method: str = "POST") -> Request:
    return Request(
        {
            "type": "http", "method": method, "path": path, "query_string": b"", "client": ("127.0.0.1", 1),
            "headers": [(heavy_work.RUN_HEADER.lower().encode(), run.encode())],
            "state": {"user": {"id": owner}},
        }
    )  # fmt: skip


def begin(request) -> dict:
    token = heavy_work.begin_request(request)
    record = heavy_work._current.get()
    heavy_work._current.reset(token)
    return record


@pytest.fixture
def runs(monkeypatch):
    kept = heavy_work.OrderedDict()
    monkeypatch.setattr(heavy_work, "_runs", kept)
    return kept


@pytest.mark.parametrize("state", ["waiting", "running"])
def test_nobody_can_push_out_the_waiting_run_of_somebody_else(runs, monkeypatch, state):
    monkeypatch.setattr(heavy_work, "RUNS_KEPT", 30)
    mine = begin(ask("me"))
    mine["state"] = state
    for person in range(10):
        for n in range(100):
            other = begin(ask(f"other{person}", run=f"flood-{n:04d}"))
            if n % 2:
                other["state"] = "finished"
    assert runs[("user:me", "run-00000001")] is mine
    assert len(runs) <= 30


def test_a_person_only_displaces_their_own_finished_runs(runs):
    first = begin(ask("me", run="mine-0000"))
    first["state"] = "finished"
    for n in range(500):
        begin(ask("other", run=f"flood-{n:04d}"))["state"] = "finished"
    assert ("user:me", "mine-0000") in runs
    assert sum(key[0] == "user:other" for key in runs) == heavy_work.RUNS_PER_OWNER


def test_a_run_id_in_use_is_not_taken_over(runs):
    mine = begin(ask("me"))
    begin(ask("me"))
    assert runs[("user:me", "run-00000001")] is mine


@pytest.mark.parametrize(
    ("method", "path"),
    [("GET", "/api/analysis/sar"), ("POST", "/api/reports"), ("POST", "/api/ask/route"), ("POST", "/api/satellite/search"),
     ("POST", "/api/auth/login"), ("POST", "/api/analysis/sar/x")],
)  # fmt: skip
def test_only_checks_that_can_wait_are_listed(runs, method, path):
    begin(ask("me", path=path, method=method))
    assert not runs


def test_every_check_of_the_light_server_can_be_listed():
    for path in (*light_server.LIVE_CHECKS, *light_server.EXTRAS):
        assert heavy_work.can_wait(ask("me", path=path)), path


# ---------------------------------------------------------------- 3. the size of maps and pictures

SPELLINGS = [
    {},
    {"width": 1920, "height": 1920},
    {"width": "1920", "height": "1920"},
    {"width": 1920.0, "height": 1920.0},
    {"width": 1920, "height": 1920, "native": True},
    {"width": 1920, "height": 1920, "native": "yes", "preview": "no"},
    {"width": 1920, "height": 1920, "preview": "false"},
    {"width": 1920, "height": 1920, "preview": 0},
    {"preview": True, "width": 512, "height": 512},
    {"preview": "yes", "width": "512", "height": 256},
]


@pytest.mark.parametrize("spelling", SPELLINGS)
def test_no_spelling_of_a_request_gets_a_larger_map(monkeypatch, spelling):
    monkeypatch.setattr(models, "MAX_SIDE", light_server.SIZE)
    asked = models.ImageRequest.model_validate({**BOX, **WHEN, **spelling})
    side = 512 if asked.preview else light_server.SIZE
    assert asked.width <= side and asked.height <= side and asked.native is False


@pytest.mark.parametrize("path", ["/api/satellite/image", "/api/satellite/sar-image"])
def test_a_doubled_key_cannot_hide_a_large_size(monkeypatch, path):
    """The route itself, with raw text: the last "preview" and "width" win in JSON, and are still limited."""
    seen = []

    class Client:
        def cached_scene(self, _id, request, *_):
            seen.append(request)
            raise main.HTTPException(404, "enough")

    monkeypatch.setattr(models, "MAX_SIDE", light_server.SIZE)
    monkeypatch.setattr(main.settings, "auth_required", False)
    monkeypatch.setitem(main.app.dependency_overrides, main.service, lambda: Client())
    text = (
        '{"west":3.3,"south":6.4,"east":3.4,"north":6.5,"date_from":"2026-01-01","date_to":"2026-02-01",'
        '"preview":true,"width":512,"height":512,"preview":"no","width":"1920","height":1920.0,"native":"on"}'
    )
    TestClient(main.app).post(path, content=text, headers={"Content-Type": "application/json"})
    assert [(r.width, r.height, r.native) for r in seen] == [(light_server.SIZE, light_server.SIZE, False)]


def test_the_change_check_is_limited_too_and_the_full_version_is_not(monkeypatch):
    years = {"before_from": "2018-01-01", "before_to": "2018-12-31", "after_from": "2025-01-01", "after_to": "2025-12-31"}
    assert models.MAX_SIDE is None
    assert models.ChangeRequest(**BOX, **years).width == 1920
    full = models.ImageRequest(**BOX, **WHEN, native=True)
    assert (full.width, full.native) == (1920, True)
    monkeypatch.setattr(models, "MAX_SIDE", light_server.SIZE)
    assert models.ChangeRequest(**BOX, **years, width="1920").width == light_server.SIZE


# ---------------------------------------------------------------- the page collects its answer later


@pytest.fixture
def later(monkeypatch, runs):
    monkeypatch.setattr(main.settings, "satquery_light_server", True)
    monkeypatch.setattr(main.settings, "auth_required", False)
    main.user_request_times.clear()
    main.request_times.clear()
    main.user_daily_counts.clear()
    go = threading.Event()

    async def run(request):
        while not go.is_set():
            if await heavy_work.visitor_gone():
                raise main.HTTPException(499, "gone")
            await asyncio.sleep(0.01)
        return main.JSONResponse({"answer": "live"}, headers={"X-SatQuery-Scene-Id": "S1"})

    monkeypatch.setattr(light_run, "ready", lambda: True)
    monkeypatch.setattr(light_run, "run", run)
    with TestClient(main.app) as client:
        yield SimpleNamespace(client=client, go=go)
    go.set()


HEAD = {heavy_work.RUN_HEADER: "page-run-1", light_run.POLL_HEADER: "1"}


def wait_for(client, state):
    for _ in range(300):
        if client.get("/api/runs/page-run-1").json()["state"] == state:
            return True
        time.sleep(0.01)
    return False


def test_a_long_check_answers_at_once_and_is_collected_later(later):
    started = later.client.post("/api/analysis/flood-check", json=BOX, headers=HEAD)
    assert (started.status_code, started.json()) == (202, {"run": "page-run-1"})
    assert later.client.get("/api/runs/page-run-1/result").status_code == 409
    later.go.set()
    assert wait_for(later.client, "finished")
    answer = later.client.get("/api/runs/page-run-1/result")
    assert answer.json() == {"answer": "live"} and answer.headers["X-SatQuery-Scene-Id"] == "S1"
    assert later.client.get("/api/runs/some-other-run/result").status_code == 404


def test_stop_ends_the_check_and_frees_the_place(later):
    later.client.post("/api/analysis/flood-check", json=BOX, headers=HEAD)
    assert later.client.delete("/api/runs/page-run-1").status_code == 200
    assert wait_for(later.client, "finished")
    assert not heavy_work.QUEUE.busy()


# ---------------------------------------------------------------- limits no heavy route may miss

HEAVY_ROUTES = sorted({*light_server.KEY_FIELDS, *light_server.LIVE_CHECKS, *light_server.EXTRAS})


@pytest.fixture
def small_server(monkeypatch):
    from fastapi.testclient import TestClient

    async def never(*_args, **_kwargs):
        raise AssertionError("the route ran")

    monkeypatch.setattr(main.settings, "satquery_light_server", True)
    monkeypatch.setattr("starlette.routing.Router.app", never)
    monkeypatch.setattr(light_server, "index", lambda: {"places": [], "answers": {}})
    return TestClient(main.app)


@pytest.mark.parametrize("path", HEAVY_ROUTES)
def test_no_heavy_route_reads_a_long_body(small_server, path):
    """Too long, a length that is no number, or no length at all: refused before the body is read."""
    assert small_server.post(path, content=b"x", headers={"content-length": str(light_server.MAX_BODY + 1)}).status_code == 413
    assert small_server.post(path, content=b"x", headers={"content-length": "x"}).status_code == 411
    assert small_server.post(path, content=iter([b"{}"])).status_code == 411  # sent in pieces


def test_every_route_that_may_run_exists_and_has_a_size_limit(small_server):
    """The limit is on all routes, so a new one is covered; the lists hold no misspelled route."""
    known = set(main.app.openapi()["paths"])
    for path in HEAVY_ROUTES:
        assert path in known, path
    for path in ("/api/satellite/search", "/api/ask/route", "/api/auth/login", "/api/something/new"):
        assert small_server.post(path, content=iter([b"{}"])).status_code == 411


@pytest.mark.parametrize("path", sorted({*light_server.LIVE_CHECKS, *light_server.EXTRAS}))
def test_every_route_that_starts_heavy_work_is_counted(monkeypatch, path):
    monkeypatch.setattr(main.settings, "satquery_light_server", True)
    monkeypatch.setattr(main.settings, "user_daily_analyses", 1)
    monkeypatch.setattr(main, "user_daily_counts", {})
    monkeypatch.setattr(main, "user_request_times", main.defaultdict(main.deque))
    alone = path in light_server.EXTRAS and "/analysis/" not in path
    allowed = light_server.EXTRAS_PER_CHECK if alone else 1
    asked = lambda: main.user_rate_limit(ask("me", path), "1.2.3.4")  # noqa: E731
    assert [asked() for _ in range(allowed)] == [None] * allowed
    refused = asked()
    assert refused.status_code == 429 and b"today" in refused.body
    assert main.user_rate_limit(ask("other", path), "1.2.3.4") is None  # each person has their own number
    # Per minute too, also when there is no daily number.
    monkeypatch.setattr(main.settings, "user_daily_analyses", 0)
    most = light_server.EXTRAS_PER_MINUTE if alone else main.USER_ANALYSIS_PER_MINUTE
    assert [asked() for _ in range(most + 1)][-1].status_code == 429


@pytest.mark.parametrize("path", sorted({*light_server.LIVE_CHECKS, *light_server.EXTRAS}))
def test_every_route_that_starts_heavy_work_waits_in_the_line(path):
    assert heavy_work.can_wait(ask("me", path))


def test_a_city_pdf_never_starts_a_report(monkeypatch):
    from app import city_report

    monkeypatch.setattr(main.settings, "satquery_light_server", True)
    monkeypatch.setattr(city_report, "_build", lambda *_: pytest.fail("a new report was started"))
    monkeypatch.setattr(city_report, "render_pdf", lambda report: b"%PDF " + report["city"].encode())
    wanted = city_report.CityReportRequest(bbox=[36.7, -1.4, 36.9, -1.2], city="Nairobi", year_a=2018, year_b=2023)
    with pytest.raises(HTTPException) as refused:
        asyncio.run(city_report.city_report_pdf(wanted))
    assert refused.value.status_code == 409
    monkeypatch.setattr(city_report, "_REPORTS", heavy_work.KeptAnswers(1))
    city_report._REPORTS.put(city_report._key(wanted, 2018, 2023), {"city": "Nairobi"})
    assert asyncio.run(city_report.city_report_pdf(wanted)).body == b"%PDF Nairobi"
