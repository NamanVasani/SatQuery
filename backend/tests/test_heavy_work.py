"""The line for heavy runs: one at a time, honest waiting, and the slot always comes back."""

import asyncio
import threading
import time

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app import city_report, heavy_work, main
from app.heavy_work import HeavyQueue, KeptAnswers


@pytest.fixture(autouse=True)
def fresh_queue(monkeypatch):
    monkeypatch.setattr(heavy_work, "QUEUE", HeavyQueue(slots=1, max_waiting=3))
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
    assert queue.try_start(queue.join())
    queue.join()
    with pytest.raises(heavy_work.Busy):
        queue.join()
    queue.join(limited=False)
    assert len(queue.waiting) == 2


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
    heavy_work.QUEUE.finish()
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
        heavy_work.QUEUE.finish()
        thread.join(5)
        assert replies[0].json() == {"ok": True}
        assert client.get("/api/runs/page-run-1").json()["state"] == "finished"
        assert client.get("/api/runs/someone-elses").json()["state"] == "unknown"


def test_city_report_job_says_it_waits(monkeypatch):
    monkeypatch.setattr(main.settings, "auth_required", False)
    monkeypatch.setattr(city_report, "build_report", lambda *a, **k: {"city": "Test"})
    city_report._REPORTS.clear()
    heavy_work.QUEUE.try_start(heavy_work.QUEUE.join())
    body = {"bbox": [2.2, 48.8, 2.4, 48.9], "city": "Paris", "year_a": 2018, "year_b": 2024}
    with TestClient(main.app) as client:
        job = client.post("/api/cityreport/start", json=body).json()["job"]
        for _ in range(200):
            state = client.get(f"/api/cityreport/job/{job}").json()
            if state["waiting"]:
                break
            time.sleep(0.02)
        assert state["status"] == "running" and state["waiting"] and state["ahead"] == 1
        heavy_work.QUEUE.finish()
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
