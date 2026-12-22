"""Full HD archive pictures are limited (one at a time on live) (live out-of-memory, 22 Dec)."""

import threading
import time


from app import providers


def test_full_pictures_are_limited_by_the_slots(monkeypatch):
    monkeypatch.setattr(providers, "_picture_slots", threading.BoundedSemaphore(2))
    running, peak, lock = [0], [0], threading.Lock()

    def picture():
        with providers.picture_slot():
            with lock:
                running[0] += 1
                peak[0] = max(peak[0], running[0])
            time.sleep(0.05)
            with lock:
                running[0] -= 1

    threads = [threading.Thread(target=picture) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert peak[0] == 2


def test_previews_never_wait_and_a_full_queue_says_slow(monkeypatch):
    monkeypatch.setattr(providers, "_picture_slots", threading.BoundedSemaphore(1))
    monkeypatch.setattr(providers, "PICTURE_SLOT_WAIT_SECONDS", 0.01)
    with providers.picture_slot():
        with providers.picture_slot(preview=True):
            pass  # a 512 px preview runs even when every slot is busy
        failed = []

        def other_thread():
            try:
                with providers.picture_slot():
                    pass
            except providers.SlowReadError:
                failed.append(True)

        t = threading.Thread(target=other_thread)
        t.start()
        t.join()
        assert failed == [True]
    with providers.picture_slot():  # the slot was given back
        pass


def test_memory_cache_is_small():
    assert providers.WINDOWS.limit <= 256 * 1024 * 1024


def test_live_builds_one_full_picture_at_a_time():
    assert providers.PICTURE_SLOTS == 1


def test_slot_is_reentrant_and_analysis_reads_share_it(monkeypatch):
    monkeypatch.setattr(providers, "_picture_slots", threading.BoundedSemaphore(1))
    monkeypatch.setattr(providers, "PICTURE_SLOT_WAIT_SECONDS", 0.01)
    with providers.picture_slot():
        with providers.picture_slot():  # nested build in the same thread: no deadlock
            pass
        other = []

        def analysis_read():
            try:
                with providers.picture_slot():
                    other.append("ran")
            except providers.SlowReadError:
                other.append("waited")

        t = threading.Thread(target=analysis_read)
        t.start()
        t.join()
        assert other == ["waited"]  # another thread's full-size read waits for the slot
    with providers.picture_slot():
        pass
