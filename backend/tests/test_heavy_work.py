"""The line for heavy runs: one at a time, honest waiting, and the slot always comes back."""

import asyncio
import threading
import time
from datetime import datetime

import numpy as np
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app import city_report, heavy_work, main
from app.heavy_work import HeavyQueue, KeptAnswers


@pytest.fixture(autouse=True)
def fresh_queue(monkeypatch):
    monkeypatch.setattr(heavy_work, "QUEUE", HeavyQueue(slots=1, max_waiting=3))
    monkeypatch.setattr(heavy_work, "LIGHT", HeavyQueue(slots=1, max_waiting=3))
    monkeypatch.setattr(heavy_work, "CHECK_SECONDS", 0.01)
    monkeypatch.setattr(heavy_work, "_clean_later", lambda: None)


def test_only_one_heavy_run_at_a_time_in_order():
    now, most, order = 0, 0, []

    async def run(name):
        nonlocal now, most
        async with heavy_work.slot():
            now += 1
            most = max(most, now)
            order.append(name)
            await asyncio.sleep(0.03)
            now -= 1

    async def all_runs():
        await asyncio.gather(*(run(i) for i in range(4)))

    asyncio.run(all_runs())
    assert most == 1 and order == [0, 1, 2, 3]
    assert not heavy_work.QUEUE.busy()


def test_slot_comes_back_after_failure_cancel_and_waiting_too_long():
    async def scenario():
        with pytest.raises(RuntimeError):
            async with heavy_work.slot():
                raise RuntimeError("failed run")
        assert not heavy_work.QUEUE.busy()

        started = asyncio.Event()

        async def long_run():
            async with heavy_work.slot():
                started.set()
                await asyncio.sleep(60)

        running = asyncio.create_task(long_run())
        await started.wait()
        waiting = asyncio.create_task(long_run())
        await asyncio.sleep(0.05)
        waiting.cancel()  # cancelled while waiting: leaves the line
        await asyncio.gather(waiting, return_exceptions=True)
        assert len(heavy_work.QUEUE.waiting) == 0
        with pytest.raises(HTTPException) as busy:
            async with heavy_work.slot(wait=0.05):
                pass
        assert busy.value.status_code == 503 and "try again" in busy.value.detail
        running.cancel()  # cancelled while running: gives the slot back
        await asyncio.gather(running, return_exceptions=True)
        assert not heavy_work.QUEUE.busy()
        async with heavy_work.slot(wait=0.5):
            pass

    asyncio.run(scenario())


def test_a_long_line_is_refused_at_once_but_background_work_may_join():
    queue = HeavyQueue(slots=1, max_waiting=1)
    assert queue.try_start(queue.join("a"))
    queue.join("b")
    with pytest.raises(heavy_work.Busy):
        queue.join("c")
    queue.join(background=True)
    assert len(queue.waiting) == 2


@pytest.fixture
def clock(monkeypatch):
    """A clock the test moves by hand."""
    now = [1000.0]
    monkeypatch.setattr(heavy_work, "_now", lambda: now[0])
    return now


def test_time_limits_leave_room_before_a_run_counts_as_stuck():
    # The last step may still wait for a few network time limits of 60 s after the run's own limit.
    assert heavy_work.RUN_SECONDS + 5 * 60 <= heavy_work.STUCK_SECONDS


def test_a_stuck_run_does_not_close_the_server(clock):
    queue = HeavyQueue(slots=1)
    stuck = queue.join("a")
    assert queue.try_start(stuck)
    later = queue.join("b")
    clock[0] += heavy_work.STUCK_SECONDS - 1
    assert not queue.try_start(later)
    clock[0] += 2
    assert queue.try_start(later) and queue.running == [later] and queue.evicted == [stuck]
    queue.leave(stuck)  # it may still end one day: it frees its own place, not the other run's
    assert queue.running == [later] and not queue.evicted
    assert not queue.try_start(queue.join("c"))
    queue.leave(stuck)  # twice is harmless
    assert queue.running == [later]


def test_an_evicted_run_still_counts_for_its_person_and_as_busy(clock):
    queue = HeavyQueue(slots=1, per_owner=2)
    stuck = queue.join("a")
    assert queue.try_start(stuck)
    clock[0] += heavy_work.STUCK_SECONDS + 1
    second = queue.join("a")
    assert queue.evicted == [stuck] and queue.try_start(second)
    with pytest.raises(heavy_work.TooManyOfYours):
        queue.join("a")
    queue.leave(second)
    assert queue.busy()  # its memory is still in use: no idle cleaning yet
    queue.leave(stuck)
    assert not queue.busy()


def test_only_one_evicted_run_may_be_alive(clock, caplog):
    queue = HeavyQueue(slots=1)
    first, second, waiting = queue.join("a"), queue.join("b"), queue.join("c")
    assert queue.try_start(first)
    clock[0] += heavy_work.STUCK_SECONDS + 1
    assert queue.try_start(second)
    clock[0] += heavy_work.STUCK_SECONDS + 1
    for _ in range(3):
        assert not queue.try_start(waiting)
    assert queue.evicted == [first] and queue.running == [second]
    assert (
        sum("no new heavy run starts" in r.message for r in caplog.records) == 1
    )  # said once, not 4x a second
    with pytest.raises(heavy_work.Busy):
        queue.join("d")
    assert any("heavy work refused" in r.message for r in caplog.records)
    queue.leave(first)  # one of them ended after all: the line moves again
    assert queue.try_start(waiting) and queue.evicted == [second]


def test_a_run_stops_at_its_next_step_when_its_time_is_over(clock):
    async def run(seconds):
        async with heavy_work.slot():
            clock[0] += seconds
            heavy_work.check_time()
            return "done"

    assert asyncio.run(run(heavy_work.RUN_SECONDS - 1)) == "done"
    with pytest.raises(heavy_work.TooLong) as stopped:
        asyncio.run(run(heavy_work.RUN_SECONDS + 1))
    assert stopped.value.status_code == 504 and "smaller area" in stopped.value.detail
    assert not heavy_work.QUEUE.busy()
    heavy_work.check_time()  # outside a run there is no limit


def test_the_time_limit_reaches_pool_threads_and_no_half_answer_gets_out(clock):
    from concurrent.futures import ThreadPoolExecutor

    def read():
        try:
            heavy_work.check_time()
        except HTTPException:
            return None  # many readers turn any failure into "this picture is missing"
        return "picture"

    def run(seconds):
        with heavy_work.slot_in_thread():
            clock[0] += seconds
            with ThreadPoolExecutor(1) as pool:
                return pool.submit(heavy_work.carry(read)).result()

    assert run(1) == "picture"
    with pytest.raises(heavy_work.TooLong):
        run(heavy_work.RUN_SECONDS + 1)

    def other_error():
        with heavy_work.slot_in_thread():
            clock[0] += heavy_work.RUN_SECONDS + 1
            read()
            raise RuntimeError("no archive answered")

    with pytest.raises(heavy_work.TooLong):  # the real reason is told
        other_error()


def test_a_provider_download_gets_only_the_time_the_run_has_left(clock):
    from app import providers

    release = threading.Event()

    async def run():
        async with heavy_work.slot():
            clock[0] += heavy_work.RUN_SECONDS - 0.05
            asyncio.get_running_loop().call_later(0.05, lambda: clock.__setitem__(0, clock[0] + 1))
            await providers.run_abortable(release.wait, 5, timeout=480)

    started = time.monotonic()
    threading.Timer(0.3, release.set).start()
    with pytest.raises(heavy_work.TooLong):
        asyncio.run(run())
    assert time.monotonic() - started < 3


def test_a_closed_page_leaves_the_line_behind_the_real_middleware(monkeypatch):
    """The whole app, with a web server's receive(): one request message, then "disconnected" once closed."""
    monkeypatch.setattr(main.settings, "auth_required", False)
    ticket = heavy_work.QUEUE.join()
    assert heavy_work.QUEUE.try_start(ticket)
    body = b'{"west":90.3,"south":23.75,"east":90.4,"north":23.85}'
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/api/analysis/flood-check",
        "raw_path": b"/api/analysis/flood-check",
        "query_string": b"",
        "headers": [
            (b"host", b"localhost"),
            (b"content-type", b"application/json"),
            (b"content-length", str(len(body)).encode()),
        ],
        "client": ("127.0.0.1", 5000),
        "server": ("localhost", 80),
    }

    async def scenario():
        closed, sent = asyncio.Event(), False

        async def receive():
            nonlocal sent
            if not sent:
                sent = True
                return {"type": "http.request", "body": body, "more_body": False}
            await closed.wait()
            return {"type": "http.disconnect"}

        async def send(_message):
            pass

        page = asyncio.create_task(main.app(scope, receive, send))
        for _ in range(200):
            await asyncio.sleep(0.01)
            if heavy_work.QUEUE.waiting:
                break
        await asyncio.sleep(0.1)
        assert len(heavy_work.QUEUE.waiting) == 1  # still open: keeps its place
        closed.set()
        for _ in range(100):
            await asyncio.sleep(0.01)
            if not heavy_work.QUEUE.waiting:
                break
        assert not heavy_work.QUEUE.waiting
        await asyncio.wait_for(page, 5)

    asyncio.run(scenario())
    heavy_work.QUEUE.leave(ticket)


async def _free(queue, seconds=3):
    for _ in range(int(seconds / 0.01)):
        if not queue.busy():
            return True
        await asyncio.sleep(0.01)
    return False


@pytest.mark.parametrize("ends", ["time limit", "cancelled"])
def test_a_given_up_run_keeps_its_place_until_its_thread_ends(ends):
    from app import providers

    release, working = threading.Event(), threading.Event()

    def download():
        working.set()
        release.wait(10)

    async def scenario():
        queue = heavy_work.QUEUE

        async def run():
            async with heavy_work.slot():
                await providers.run_abortable(download, timeout=0.05 if ends == "time limit" else 60)

        task = asyncio.create_task(run())
        while not working.is_set():
            await asyncio.sleep(0.01)
        if ends == "cancelled":
            task.cancel()
        result = (await asyncio.gather(task, return_exceptions=True))[0]
        assert isinstance(result, TimeoutError if ends == "time limit" else asyncio.CancelledError)
        later = queue.join("b")
        assert not queue.try_start(later) and len(queue.running) == 1  # its thread still holds memory
        release.set()
        for _ in range(300):
            if queue.try_start(later):
                break
            await asyncio.sleep(0.01)
        assert queue.running == [later]
        queue.leave(later)

    asyncio.run(scenario())


def test_a_given_up_thread_that_never_ends_is_evicted_and_later_frees_only_itself(clock):
    queue = heavy_work.QUEUE
    release = threading.Event()

    async def scenario():
        async def run():
            async with heavy_work.slot():
                await heavy_work.in_thread(release.wait, 10)

        task = asyncio.create_task(run())
        while not (queue.running and queue.running[0].threads):
            await asyncio.sleep(0.01)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        clock[0] += heavy_work.STUCK_SECONDS + 1
        later = queue.join("b")
        assert queue.try_start(later) and len(queue.evicted) == 1
        release.set()
        for _ in range(300):
            if not queue.evicted:
                break
            await asyncio.sleep(0.01)
        assert not queue.evicted and queue.running == [later]
        queue.leave(later)

    asyncio.run(scenario())


def test_slow_parts_of_a_city_report_keep_its_place():
    """build_report leaves slow parts behind in its thread pool; they count until they end."""
    from concurrent.futures import ThreadPoolExecutor

    release, working = threading.Event(), threading.Event()

    def part():
        working.set()
        release.wait(10)

    with heavy_work.slot_in_thread():
        pool = ThreadPoolExecutor(1)
        pool.submit(heavy_work.carry(part))
        assert working.wait(3)
        pool.shutdown(wait=False, cancel_futures=True)
    assert len(heavy_work.QUEUE.running) == 1
    release.set()
    assert asyncio.run(_free(heavy_work.QUEUE))


def test_a_thread_that_starts_after_its_run_is_over_does_nothing():
    with heavy_work.slot_in_thread():
        late = heavy_work.carry(lambda: pytest.fail("must not run"))
    with pytest.raises(heavy_work.TooLong):
        late()
    assert not heavy_work.QUEUE.busy()


def _landsat(bbox, on_read):
    shape = city_report.grid_shape(bbox)

    class Source:
        def search(self, _bbox, year, **_kwargs):
            return [{"id": f"s{i}", "properties": {"datetime": f"{year}-07-0{i + 1}"}} for i in range(2)]

        def read(self, item, _bbox, _shape):
            on_read(item)
            layer = np.full(shape, 9000, dtype="uint16")
            names = ("blue", "green", "red", "nir", "swir", "swir16", "swir22", "thermal")
            return {**{name: layer for name in names}, "qa": np.full(shape, 21824, dtype="uint16")}

    return Source()


def test_a_cut_off_run_writes_no_cache_file(clock, monkeypatch, tmp_path):
    monkeypatch.setattr(city_report, "CACHE", tmp_path)
    bbox = (2.30, 48.84, 2.34, 48.87)

    def cut_second(item):
        if item["id"] == "s1":
            clock[0] += heavy_work.RUN_SECONDS + 1
            heavy_work.check_time()

    with pytest.raises(heavy_work.TooLong):
        with heavy_work.slot_in_thread():
            city_report.fetch_year(bbox, 2020, _landsat(bbox, cut_second))
    assert not list(tmp_path.iterdir())
    with heavy_work.slot_in_thread():  # the same run without the cut does save
        city_report.fetch_year(bbox, 2020, _landsat(bbox, lambda _item: None))
    assert sorted(p.suffix for p in tmp_path.iterdir()) == [".json", ".npz"]


def test_every_kept_file_is_whole_or_absent(clock, tmp_path):
    def broken(file):
        file.write(b"half")
        raise OSError("disk full")

    with pytest.raises(OSError):
        heavy_work.save_whole(tmp_path / "a.npy", broken)
    with pytest.raises(heavy_work.TooLong):
        with heavy_work.slot_in_thread():
            clock[0] += heavy_work.RUN_SECONDS + 1
            try:
                heavy_work.check_time()
            except HTTPException:
                pass  # a reader that swallows the stop
            heavy_work.save_whole(tmp_path / "b.npy", lambda file: file.write(b"x"))
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("fetch", ["landmap", "reference"])
def test_cut_off_land_maps_are_not_kept(clock, monkeypatch, tmp_path, fetch):
    monkeypatch.setattr(city_report, "CACHE", tmp_path)

    class Source:
        def read(self, *_args):
            clock[0] += heavy_work.RUN_SECONDS + 1
            try:
                heavy_work.check_time()
            except HTTPException:
                pass
            return np.ones((4, 4), dtype="uint8")

    def run():
        if fetch == "landmap":
            return city_report.fetch_landmap((1, 1, 2, 2), 2020, (4, 4), Source())
        return city_report.fetch_reference((1, 1, 2, 2), (4, 4), Source())

    with pytest.raises(heavy_work.TooLong):
        with heavy_work.slot_in_thread():
            run()
    assert not list(tmp_path.iterdir())


def test_nested_run_does_not_wait_for_itself():
    async def scenario():
        async with heavy_work.slot(wait=0.2):
            async with heavy_work.slot(wait=0.2):
                return True

    assert asyncio.run(scenario())


def test_threads_and_async_share_one_line():
    states = []
    ticket = heavy_work.QUEUE.join()
    assert heavy_work.QUEUE.try_start(ticket)

    def worker():
        with heavy_work.slot_in_thread(5, states.append):
            pass

    thread = threading.Thread(target=worker)
    thread.start()
    time.sleep(0.1)
    assert states and states[-1] == 1  # one run ahead
    heavy_work.QUEUE.leave(ticket)
    thread.join(2)
    assert states[-1] is None and not heavy_work.QUEUE.busy()


def test_wrong_request_is_refused_without_waiting():
    def refuse(_request):
        raise HTTPException(422, "wrong")

    @heavy_work.queued(refuse)
    async def endpoint(request):
        return request

    heavy_work.QUEUE.try_start(heavy_work.QUEUE.join())
    with pytest.raises(HTTPException) as refused:
        asyncio.run(endpoint("x"))
    assert refused.value.status_code == 422


def test_page_can_ask_whether_its_run_waits(monkeypatch):
    monkeypatch.setattr(main.settings, "auth_required", False)
    heavy_work._runs.clear()
    ticket = heavy_work.QUEUE.join()
    assert heavy_work.QUEUE.try_start(ticket)

    async def quick(*_args, **_kwargs):
        return {"ok": True}

    monkeypatch.setattr("app.farm_flood_routes.run_flood_check", quick)
    with TestClient(main.app) as client:
        box = {"west": 90.3, "south": 23.7, "east": 90.5, "north": 23.9}
        replies = []
        thread = threading.Thread(
            target=lambda: replies.append(
                client.post(
                    "/api/analysis/flood-check", json=box, headers={heavy_work.RUN_HEADER: "page-run-1"}
                )
            )
        )
        thread.start()
        for _ in range(200):
            state = client.get("/api/runs/page-run-1").json()
            if state["state"] == "waiting":
                break
            time.sleep(0.02)
        assert state["state"] == "waiting" and state["ahead"] == 1 and "1 other check" in state["message"]
        assert client.get("/health").status_code == 200  # light requests never wait
        heavy_work.QUEUE.leave(ticket)
        thread.join(5)
        assert replies[0].json() == {"ok": True}
        assert client.get("/api/runs/page-run-1").json()["state"] == "finished"
        assert client.get("/api/runs/someone-elses").json()["state"] == "unknown"


def test_city_report_job_says_it_waits(monkeypatch):
    monkeypatch.setattr(main.settings, "auth_required", False)
    monkeypatch.setattr(city_report, "build_report", lambda *a, **k: {"city": "Test"})
    city_report._REPORTS.clear()
    ticket = heavy_work.QUEUE.join()
    assert heavy_work.QUEUE.try_start(ticket)
    body = {"bbox": [2.2, 48.8, 2.4, 48.9], "city": "Paris", "year_a": 2018, "year_b": 2024}
    with TestClient(main.app) as client:
        job = client.post("/api/cityreport/start", json=body).json()["job"]
        for _ in range(200):
            state = client.get(f"/api/cityreport/job/{job}").json()
            if state["waiting"]:
                break
            time.sleep(0.02)
        assert state["status"] == "running" and state["waiting"] and state["ahead"] == 1
        heavy_work.QUEUE.leave(ticket)
        for _ in range(200):
            state = client.get(f"/api/cityreport/job/{job}").json()
            if state["status"] == "done":
                break
            time.sleep(0.02)
        assert state["report"] == {"city": "Test"} and not state["waiting"]
    city_report._REPORTS.clear()


def test_kept_answers_are_limited_by_size():
    kept = KeptAnswers(1)
    for i in range(5):
        kept.put(i, {"png": "x" * 400_000})
    assert len(kept) == 2 and kept.get(4) and kept.get(0) is None


def test_idle_clean_empties_picture_memory():
    import numpy as np

    from app import providers

    providers.WINDOWS.put("k", (np.zeros((10, 10)), None))
    assert heavy_work.clean_if_idle()
    assert providers.WINDOWS.size == 0 and not providers.WINDOWS.items
    heavy_work.QUEUE.join()
    assert not heavy_work.clean_if_idle()


def test_one_person_cannot_fill_the_line():
    queue = HeavyQueue(slots=1, max_waiting=10)
    first = queue.join("user:1")
    assert queue.try_start(first)
    queue.join("user:1")
    with pytest.raises(heavy_work.TooManyOfYours) as refused:
        queue.join("user:1")
    assert refused.value.status_code == 429 and "already have a check running" in refused.value.detail
    queue.join("user:2")  # somebody else still gets in
    queue.leave(first)  # and a place given back can be used again
    queue.join("user:1")


def as_user(monkeypatch, who):
    """Every request belongs to the person named in the X-Test-User header."""
    monkeypatch.setattr(
        heavy_work, "owner_of", lambda request: f"user:{request.headers.get('x-test-user', who)}"
    )


BOX = {"west": 90.3, "south": 23.7, "east": 90.5, "north": 23.9}


def test_limit_covers_flood_check_and_night_lights_together(monkeypatch):
    as_user(monkeypatch, "1")
    blocker = heavy_work.QUEUE.join("user:1")
    assert heavy_work.QUEUE.try_start(blocker)
    second = heavy_work.QUEUE.join("user:1")

    async def quick(*_args, **_kwargs):
        return {"ok": True}

    monkeypatch.setattr("app.farm_flood_routes.run_flood_check", quick)
    monkeypatch.setattr("app.nightlights.analyse", lambda *a: {"ok": True})
    from app import nightlights

    nightlights._ANSWERS.clear()
    with TestClient(main.app) as client:
        flood = client.post("/api/analysis/flood-check", json=BOX)
        lights_body = {"bbox": [90.3, 23.7, 90.5, 23.9], "start_year": 2016, "end_year": 2020}
        lights = client.post("/api/nightlights/analyze", json=lights_body)
        assert flood.status_code == lights.status_code == 429
        assert "already have a check running" in lights.json()["detail"]
        heavy_work.QUEUE.leave(second)
        heavy_work.QUEUE.leave(blocker)
        other = client.post("/api/analysis/flood-check", json=BOX, headers={"x-test-user": "2"})
        assert other.json() == {"ok": True}
        assert client.post("/api/nightlights/analyze", json=lights_body).json() == {"ok": True}
    nightlights._ANSWERS.clear()


def city_body(city):
    return {"bbox": [2.2, 48.8, 2.4, 48.9], "city": city, "year_a": 2018, "year_b": 2024}


def wait_done(client, job, who):
    for _ in range(300):
        state = client.get(f"/api/cityreport/job/{job}", headers={"x-test-user": who}).json()
        if state["status"] != "running":
            return state
        time.sleep(0.02)
    raise AssertionError("the job never ended")


def test_city_reports_are_limited_per_person_and_failures_give_places_back(monkeypatch):
    as_user(monkeypatch, "1")
    city_report._JOBS.clear()
    city_report._REPORTS.clear()
    main.user_request_times.clear()

    def broken(*_args, **_kwargs):
        raise RuntimeError("broken report")

    monkeypatch.setattr(city_report, "build_report", broken)
    blocker = heavy_work.QUEUE.join()
    assert heavy_work.QUEUE.try_start(blocker)
    with TestClient(main.app) as client:
        one = {"x-test-user": "1"}
        jobs = [client.post("/api/cityreport/start", json=city_body(c), headers=one) for c in "ab"]
        assert [j.status_code for j in jobs] == [200, 200]
        assert client.post("/api/cityreport/start", json=city_body("c"), headers=one).status_code == 429
        other = client.post("/api/cityreport/start", json=city_body("d"), headers={"x-test-user": "2"})
        assert other.status_code == 200
        heavy_work.QUEUE.leave(blocker)
        for reply, who in ((jobs[0], "1"), (jobs[1], "1"), (other, "2")):
            assert wait_done(client, reply.json()["job"], who)["status"] == "error"
        assert not heavy_work.QUEUE.busy()  # every failed report gave its place back
        monkeypatch.setattr(city_report, "build_report", lambda *a, **k: {"city": "ok"})
        again = client.post("/api/cityreport/start", json=city_body("e"), headers=one)
        assert wait_done(client, again.json()["job"], "1")["report"] == {"city": "ok"}
    city_report._JOBS.clear()
    city_report._REPORTS.clear()


def test_city_reports_cannot_take_every_place_in_the_line():
    assert city_report._POOL._max_workers == city_report.MAX_JOBS < heavy_work.MAX_WAITING


def test_heavy_pages_outside_analysis_are_limited_per_minute_but_progress_is_not(monkeypatch):
    main.user_request_times.clear()
    main.user_daily_counts.clear()
    monkeypatch.setattr(main.settings, "user_daily_analyses", 3)
    with TestClient(main.app) as client:
        wrong = {"bbox": [2.2, 48.8, 2.4, 48.9], "start_year": 2020, "end_year": 2015}
        codes = [
            client.post("/api/nightlights/analyze", json=wrong).status_code
            for _ in range(main.USER_ANALYSIS_PER_MINUTE + 1)
        ]
        assert codes == [422] * main.USER_ANALYSIS_PER_MINUTE + [429]
        assert not main.user_daily_counts  # never counts towards the daily number
        assert all(client.get("/api/runs/some-run-id").status_code == 200 for _ in range(40))
        assert client.get("/api/cityreport/job/nothing").status_code == 404
    main.user_request_times.clear()


def test_reversed_dates_and_a_refused_run_do_not_use_the_daily_limit(monkeypatch):
    as_user(monkeypatch, "1")
    main.user_request_times.clear()
    main.user_daily_counts.clear()
    monkeypatch.setattr(main.settings, "user_daily_analyses", 2)
    reversed_years = {
        **BOX, "before_from": "2024-03-01", "before_to": "2023-03-20",
        "after_from": "2025-03-01", "after_to": "2025-03-20",
    }  # fmt: skip
    with TestClient(main.app) as client:
        for _ in range(3):
            assert client.post("/api/analysis/change", json=reversed_years).status_code == 422
        assert set(used for _, used in main.user_daily_counts.values()) == {0}
        tickets = [heavy_work.QUEUE.join("user:1") for _ in range(2)]
        assert client.post("/api/analysis/flood-check", json=BOX).status_code == 429
        assert set(used for _, used in main.user_daily_counts.values()) == {0}
        for ticket in tickets:
            heavy_work.QUEUE.leave(ticket)

        async def quick(*_args, **_kwargs):
            return {"ok": True}

        monkeypatch.setattr("app.farm_flood_routes.run_flood_check", quick)
        assert client.post("/api/analysis/flood-check", json=BOX).status_code == 200
        assert set(used for _, used in main.user_daily_counts.values()) == {1}
    main.user_request_times.clear()
    main.user_daily_counts.clear()


def test_a_run_that_did_work_is_not_refunded_when_a_later_turn_is_refused(monkeypatch):
    """A question about a land-cover map takes two turns. Refused at the second one, the first was still used."""
    as_user(monkeypatch, "1")
    main.user_request_times.clear()
    main.user_daily_counts.clear()
    monkeypatch.setattr(main.settings, "user_daily_analyses", 5)
    BlockLater = type("Result", (), {"answer": "Mostly fields.", "preview_png": "data:image/png;base64,AAAA"})

    async def first_turn(*_args, **_kwargs):
        async with heavy_work.slot():
            pass
        for _ in range(2):  # both places are taken by the time the second turn is asked for
            heavy_work.QUEUE.join("user:1")
        result = BlockLater()
        result.scene = type("Scene", (), {"datetime": datetime(2026, 11, 20)})
        result.model_dump = lambda **_k: {"classes": []}
        return result

    monkeypatch.setattr(main, "analyze_landcover", first_turn)
    body = {
        **BOX,
        "date_from": "2026-11-01",
        "date_to": "2026-11-30",
        "question": "Are there more buildings than roads?",
    }
    with TestClient(main.app) as client:
        reply = client.post("/api/analysis/scene-question", json=body)
        assert reply.status_code == 200 and "already have a check running" in reply.json()["vqa_error"]
        assert [used for _, used in main.user_daily_counts.values()] == [1]
    main.user_request_times.clear()
    main.user_daily_counts.clear()


def test_work_is_remembered_for_async_and_thread_turns():
    async def turn():
        async with heavy_work.slot():
            pass

    def thread_turn():
        with heavy_work.slot_in_thread():
            pass

    for work in (lambda: asyncio.run(turn()), thread_turn):
        token = heavy_work._current.set({})
        heavy_work.mark_refused()
        assert heavy_work.was_refused()
        work()
        assert not heavy_work.was_refused()
        heavy_work._current.reset(token)


FIELD = {"west": 75.8, "south": 30.9, "east": 75.82, "north": 30.92}
LIGHT_RUNS = {
    "/api/crop-map/area": (FIELD, "app.crop_world.classify_box_cached"),
    "/api/crop-type/classify": (
        {"lat": 30.9, "lon": 75.8, "season_year": 2024},
        "app.crop_type.classify_point",
    ),
    "/api/flood-risk/area": ({"bbox": [90.3, 23.7, 90.5, 23.9]}, "app.flood_risk.analyze_area"),
}


@pytest.mark.parametrize("path", LIGHT_RUNS)
def test_lighter_runs_have_the_same_limits_in_their_own_line(monkeypatch, tmp_path, path):
    as_user(monkeypatch, "1")
    main.user_request_times.clear()
    body, work = LIGHT_RUNS[path]
    monkeypatch.setattr(work, lambda *a, **k: {"ok": True})
    monkeypatch.setattr("app.crop_world.CACHE_DIR", tmp_path)
    assert path in main.STARTS_HEAVY_WORK
    heavy = heavy_work.QUEUE.join()
    assert heavy_work.QUEUE.try_start(heavy)  # a heavy run does not hold these up
    with TestClient(main.app) as client:
        assert client.post(path, json=body).json() == {"ok": True}
        tickets = [heavy_work.LIGHT.join("user:1") for _ in range(2)]
        assert client.post(path, json=body).status_code == 429
        for ticket in tickets:
            heavy_work.LIGHT.leave(ticket)
        assert client.post(path, json=body, headers={"x-test-user": "2"}).json() == {"ok": True}
        assert not heavy_work.LIGHT.busy()
    main.user_request_times.clear()


def test_signed_out_visitors_behind_the_proxy_are_different_people(monkeypatch):
    """Online every request comes from nginx on loopback: with that address all visitors shared one limit."""
    from types import SimpleNamespace

    from app import client_address

    def owner(client, forwarded):
        request = SimpleNamespace(
            state=SimpleNamespace(user=None),
            client=SimpleNamespace(host=client),
            headers={"x-satquery-client": forwarded} if forwarded else {},
        )
        return heavy_work.owner_of(request)

    monkeypatch.setattr(client_address, "get_settings", lambda: SimpleNamespace(hosted=True))
    assert owner("127.0.0.1", "1.2.3.4") == "client:1.2.3.4" != owner("127.0.0.1", "5.6.7.8")
    assert owner("8.8.8.8", "1.2.3.4") == "client:8.8.8.8"  # not from our nginx: the header is not believed
    monkeypatch.setattr(client_address, "get_settings", lambda: SimpleNamespace(hosted=False))
    assert owner("127.0.0.1", "1.2.3.4") == "client:127.0.0.1"


# Every route that writes or asks for something, sorted once by hand. A new route fails this test until
# somebody decides whether it starts satellite or model work and gives it a turn in one of the lines.
IN_A_LINE = {
    "/api/analysis/question", "/api/analysis/change", "/api/analysis/sar", "/api/analysis/optical-sar",
    "/api/analysis/landcover", "/api/analysis/scene-question", "/api/analysis/farm-health",
    "/api/analysis/flood-check", "/api/cityreport/build", "/api/cityreport/start", "/api/cityreport/stream", "/api/cityreport/pdf",
    "/api/nightlights/analyze", "/api/nightlights/country", "/api/crop-map/area", "/api/crop-type/classify",
    "/api/flood-risk/area", "/api/planet/ask", "/api/watch/places/{place_id}/check", "/api/watch/run-due",
    "/api/admin/monsoon/run",
}  # fmt: skip
NO_LINE = {
    # Pictures only: one at a time through providers.picture_slot.
    "/api/satellite/image", "/api/satellite/sar-image",
    # One small finished map, a catalogue search, words, or map data (its own two-at-a-time limit).
    "/api/analysis/landcover/reference", "/api/satellite/search", "/api/analysis/plan", "/api/ask/route",
    "/api/crop-atlas/analyse", "/api/infrastructure/history", "/api/infrastructure/features",
    "/api/planet/jobs/{job_id}/cancel",
    # Accounts, reports and settings.
    "/api/auth/signup", "/api/auth/login", "/api/auth/logout", "/api/reports/pdf", "/api/watch/places",
    "/api/watch/alerts/read", "/api/watch/email",
}  # fmt: skip


def test_every_route_that_starts_work_has_been_looked_at():
    posts = {path for path, methods in main.app.openapi()["paths"].items() if "post" in methods}
    assert posts == IN_A_LINE | NO_LINE
    outside_analysis = {p for p in IN_A_LINE if "/analysis/" not in p}
    own_daily_limits = {
        "/api/planet/ask", "/api/watch/places/{place_id}/check", "/api/watch/run-due", "/api/admin/monsoon/run",
    }  # fmt: skip
    assert outside_analysis - own_daily_limits == main.STARTS_HEAVY_WORK
