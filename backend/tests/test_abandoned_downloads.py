"""Bug 0: a timed-out or cancelled satellite download must stop, so it never blocks new areas."""

import asyncio
import threading
import time

import pytest

from app import providers


def _looping_download(stopped: threading.Event):
    def fn(_provider):
        try:
            for _ in range(400):  # would run ~40 s if nobody stopped it
                providers.check_abort()
                time.sleep(0.1)
            return "finished"
        except providers.AbortedRead:
            stopped.set()
            raise

    return fn


def test_timed_out_download_thread_stops():
    stopped = threading.Event()
    with pytest.raises((TimeoutError, asyncio.TimeoutError)):
        asyncio.run(providers.run_abortable(_looping_download(stopped), "planetary", timeout=0.3))
    assert stopped.wait(2), "abandoned download kept running after the timeout"


def test_cancelled_download_thread_stops():
    stopped = threading.Event()

    async def main():
        task = asyncio.create_task(providers.run_abortable(_looping_download(stopped), "x", timeout=60))
        await asyncio.sleep(0.2)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(main())
    assert stopped.wait(2), "cancelled download kept running"


def test_waiting_for_read_slot_gives_up_when_abandoned():
    taken = [providers._READ_SLOTS.acquire(timeout=1) for _ in range(providers.COG_PARALLEL_READS)]
    try:
        stopped = threading.Event()

        def wants_slot(_p):
            try:
                providers._acquire_slot()
            except providers.AbortedRead:
                stopped.set()
                raise
            providers._READ_SLOTS.release()

        with pytest.raises((TimeoutError, asyncio.TimeoutError)):
            asyncio.run(providers.run_abortable(wants_slot, "x", timeout=0.2))
        assert stopped.wait(2)
    finally:
        for ok in taken:
            if ok:
                providers._READ_SLOTS.release()


def test_read_slots_free_after_aborted_reads(monkeypatch):
    monkeypatch.setattr(providers, "_read_source_locked", lambda *a, **k: (_ for _ in ()).throw(providers.AbortedRead()))
    with pytest.raises(providers.AbortedRead):
        providers.read_source("https://x/a.tif", (0, 0, 1, 1), 0.001)
    got = [providers._READ_SLOTS.acquire(timeout=0.1) for _ in range(providers.COG_PARALLEL_READS)]
    assert all(got)
    for _ in got:
        providers._READ_SLOTS.release()


def test_prefetch_uses_its_own_pool():
    assert providers._prefetch_executor is not providers._executor
