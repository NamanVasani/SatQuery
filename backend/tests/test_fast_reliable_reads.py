"""Speed + reliability of the backup imagery path (13 Dec 2026).

- the first pass stops once at most MAIN_STOP_FRACTION of the box is empty (no chasing specks),
- downloaded windows are kept on disk, so a repeat after a restart needs no download,
- catalogue/token calls retry passing network errors, and a dead provider switches to the next.
"""

import asyncio

import httpx
import numpy as np
import pytest
from fastapi import HTTPException

from app import providers
from tests.test_providers import BBOX, SCENE, client, offline, request, s2_item  # noqa: F401

VALS = {"B02": 1300, "B03": 1400, "B04": 1200, "B08": 4000, "B11": 2000}


def test_mosaic_stops_when_box_is_nearly_full(tmp_path, monkeypatch):
    items = [s2_item(tmp_path, f"s{i}", i, 4, VALS) for i in range(4)]
    monkeypatch.setattr(providers, "optical_items", lambda *a, **k: items)
    _, mask, sources, *_ = client()._optical_backup(providers.PLANETARY, request(), SCENE, ("B04", "B08"), 128, 128)
    assert mask.all() and [s["id"] for s in sources] == ["s0"]  # one scene, the other three never read


def test_disk_cache_serves_a_repeat_without_opening_the_file(tmp_path, monkeypatch):
    item = s2_item(tmp_path, "a", 1, 4, VALS)
    href = item["assets"]["B04"]["href"]
    first = providers.read_window(href, BBOX, 64, 64)
    providers._disk_writer.submit(lambda: None).result()  # wait for the background write
    providers.WINDOWS.items.clear()  # like a restart: memory cache gone
    providers.WINDOWS.size = 0
    monkeypatch.setattr(providers, "_acquire_slot", lambda: pytest.fail("repeat must not download"))
    again = providers.read_window(href, BBOX, 64, 64)
    assert np.array_equal(first, again, equal_nan=True)


def test_damaged_disk_file_is_read_again(tmp_path):
    item = s2_item(tmp_path, "a", 1, 4, VALS)
    href = item["assets"]["B04"]["href"]
    providers.read_window(href, BBOX, 64, 64)
    providers._disk_writer.submit(lambda: None).result()
    assert list(providers.DISK_WINDOWS.folder.glob("*.npz"))
    for f in providers.DISK_WINDOWS.folder.glob("*.npz"):
        f.write_bytes(b"broken")
    providers.WINDOWS.items.clear()
    assert np.isfinite(providers.read_window(href, BBOX, 64, 64)).all()


def _status(code):
    return httpx.HTTPStatusError("x", request=httpx.Request("POST", "https://x"), response=httpx.Response(code))


def test_catalogue_search_retries_passing_errors(monkeypatch):
    replies = [httpx.ConnectError("reset"), _status(503)]
    sleeps = []

    def post(url, json, timeout):
        if replies:
            raise replies.pop(0)
        return httpx.Response(200, json={"features": [{"id": "ok"}]}, request=httpx.Request("POST", url))

    monkeypatch.setattr(providers.httpx, "post", post)
    monkeypatch.setattr(providers, "_sleep", sleeps.append)
    assert providers._stac_search("https://stac", {}) == [{"id": "ok"}]
    assert len(sleeps) == 2


def test_catalogue_bad_request_is_not_retried(monkeypatch):
    calls = []

    def post(url, json, timeout):
        calls.append(1)
        raise _status(400)

    monkeypatch.setattr(providers.httpx, "post", post)
    monkeypatch.setattr(providers, "_sleep", lambda s: None)
    with pytest.raises(httpx.HTTPStatusError):
        providers._stac_search("https://stac", {})
    assert calls == [1]


def test_broken_provider_switches_to_the_next(tmp_path, monkeypatch):
    items = [s2_item(tmp_path, "b", 4, 4, VALS)]

    def catalogue(provider, *a, **k):
        if provider == providers.PLANETARY:
            raise httpx.ConnectError("Planetary Computer down")
        return items

    async def quota(*a, **k):
        raise HTTPException(503, "quota used up")

    monkeypatch.setattr(providers, "optical_items", catalogue)
    monkeypatch.setattr(providers.CDSEClient, "index_data", quota)
    monkeypatch.setitem(providers.S2_ASSETS, providers.EARTH_SEARCH, providers.S2_ASSETS[providers.PLANETARY])
    _, mask, provenance = asyncio.run(client().index_data(request(), SCENE, "ndvi"))
    assert provenance.provider == providers.EARTH_SEARCH and mask.all()


def test_every_provider_failing_gives_plain_message(monkeypatch):
    async def quota(*a, **k):
        raise HTTPException(503, "quota used up")

    monkeypatch.setattr(providers, "optical_items", lambda *a, **k: (_ for _ in ()).throw(httpx.ConnectError("down")))
    monkeypatch.setattr(providers.CDSEClient, "index_data", quota)
    with pytest.raises(HTTPException) as caught:
        asyncio.run(client().index_data(request(), SCENE, "ndvi"))
    assert caught.value.status_code == 503 and "try again" in caught.value.detail.lower()


def test_backup_uses_the_selected_scene_date_first(tmp_path, monkeypatch):
    # A clearer scene 5 days later must not replace the scene the user selected (Surat bug).
    later = s2_item(tmp_path, "later-clear", 0, 4, VALS, day="2026-12-12T05:41:59Z")
    chosen = s2_item(tmp_path, "chosen", 8, 4, VALS, day="2026-12-07T05:41:59Z")
    monkeypatch.setattr(providers, "optical_items", lambda *a, **k: [later, chosen])
    scene = SCENE.model_copy(update={"datetime": SCENE.datetime.replace(month=12, day=7)})
    req = request().model_copy(update={"date_from": scene.datetime.date().replace(day=1), "date_to": scene.datetime.date().replace(day=13)})
    _, mask, sources, *_ = client()._optical_backup(providers.PLANETARY, req, scene, ("B04", "B08"), 128, 128)
    assert mask.all() and [s["id"] for s in sources] == ["chosen"]


def test_disk_cache_keeps_values_and_no_data_exactly(tmp_path):
    from affine import Affine
    from rasterio.crs import CRS

    data = np.array([[1200.0, np.nan], [0.0, 4000.0]], dtype="float32")
    value = (data, Affine(10, 0, 0, 0, -10, 0), CRS.from_epsg(32643))
    providers.DISK_WINDOWS._write(("k",), value)
    got, transform, crs = providers.DISK_WINDOWS.get(("k",))
    assert np.array_equal(got, data, equal_nan=True) and got.dtype == np.float32
    assert transform == value[1] and crs == value[2]
    radar = (np.array([[0.031, np.nan]], dtype="float32"), value[1], value[2])  # not whole numbers: kept as is
    providers.DISK_WINDOWS._write(("r",), radar)
    assert np.array_equal(providers.DISK_WINDOWS.get(("r",))[0], radar[0], equal_nan=True)
