import pytest
from fastapi.testclient import TestClient

from app import main
from app.main import pick_scene, rate_limit_group, upload_too_large
from app.rate_limit import SlidingWindowLimiter


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def test_limit_is_enforced_inside_the_window_and_resets_after_it():
    clock = Clock()
    limiter = SlidingWindowLimiter(window_seconds=60, clock=clock)
    assert [limiter.allow("a", 3) for _ in range(4)] == [True, True, True, False]
    clock.now += 61
    assert limiter.allow("a", 3)


def test_idle_clients_expire_so_memory_does_not_grow():
    clock = Clock()
    limiter = SlidingWindowLimiter(window_seconds=60, clock=clock)
    for i in range(500):
        limiter.allow(f"10.0.0.{i}", 5)
    assert len(limiter) == 500
    clock.now += 61
    limiter.allow("fresh", 5)
    assert len(limiter) == 1


def test_key_count_is_capped_with_lru_eviction():
    limiter = SlidingWindowLimiter(window_seconds=60, max_keys=3, clock=Clock())
    for key in ("a", "b", "c"):
        limiter.allow(key, 5)
    limiter.allow("a", 5)  # touch "a" so "b" becomes least recently used
    limiter.allow("d", 5)
    assert len(limiter) == 3
    assert set(limiter._buckets) == {"a", "c", "d"}


def test_rejects_invalid_configuration():
    with pytest.raises(ValueError):
        SlidingWindowLimiter(window_seconds=0)
    with pytest.raises(ValueError):
        SlidingWindowLimiter(max_keys=0)


@pytest.mark.parametrize("path,group", [
    ("/api/uploads/geotiff/analyze", "upload"),
    ("/api/satellite/image", "image"),
    ("/api/satellite/sar-image", "image"),
    ("/api/analysis/plan", "planner"),
    ("/api/analysis/question", "analysis"),
    ("/api/satellite/search", "search"),
])
def test_rate_limit_groups(path, group):
    assert rate_limit_group(path) == group


@pytest.mark.parametrize("length,too_large", [
    (None, False), ("100", False), ("abc", True), (str(main.MAX_UPLOAD_BYTES + 2 * 1024 * 1024), True),
])
def test_upload_size_header_check(length, too_large):
    assert upload_too_large(length) is too_large


def test_pick_scene_prefers_requested_id_then_first():
    class S:
        def __init__(self, id):
            self.id = id
    scenes = [S("x"), S("y")]
    assert pick_scene(scenes, "y").id == "y"
    assert pick_scene(scenes, None).id == "x"
    assert pick_scene(scenes, "missing") is None
    assert pick_scene([], None) is None


def test_middleware_returns_429_when_limit_is_hit(monkeypatch):
    main.request_times.clear()
    monkeypatch.setitem(main.RATE_LIMITS_PER_MINUTE, "search", 2)
    client = TestClient(main.app)
    codes = [client.get("/api/does-not-exist").status_code for _ in range(3)]
    main.request_times.clear()
    assert codes[:2] == [404, 404] and codes[2] == 429
