"""Backup imagery providers: mocked STAC catalogues + tiny local COG fixtures (no network)."""

import asyncio
from datetime import datetime, timezone

import numpy as np
import pytest
import rasterio
from fastapi import HTTPException
from rasterio.io import MemoryFile
from rasterio.transform import from_bounds

from app import providers
from app.models import ImageRequest, Scene

BBOX = (72.54, 23.00, 72.60, 23.05)


def write_cog(path, value, dtype="uint16", nodata=0, bounds=(72.50, 22.96, 72.64, 23.09), size=200):
    data = np.full((size, size), value, dtype=dtype)
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        width=size,
        height=size,
        count=1,
        dtype=dtype,
        nodata=nodata,
        crs="EPSG:4326",
        transform=from_bounds(*bounds, size, size),
        tiled=True,
        blockxsize=64,
        blockysize=64,
    ) as ds:
        ds.write(data, 1)
    return str(path)


def s2_item(tmp_path, name, cloud, scl, values, day="2026-11-27T05:41:59Z"):
    assets = {}
    for band, value in values.items():
        assets[band] = {
            "href": write_cog(tmp_path / f"{name}-{band}.tif", value),
            "raster:bands": [{"scale": 0.0001, "offset": -0.1}],
        }
    assets["SCL"] = {"href": write_cog(tmp_path / f"{name}-SCL.tif", scl, "uint8")}
    return {
        "id": name,
        "collection": "sentinel-2-l2a",
        "bbox": [72.0, 22.5, 73.0, 23.5],
        "properties": {"datetime": day, "eo:cloud_cover": cloud},
        "assets": assets,
    }


def request(**extra):
    return ImageRequest(
        west=BBOX[0],
        south=BBOX[1],
        east=BBOX[2],
        north=BBOX[3],
        date_from="2026-11-01",
        date_to="2026-11-30",
        max_cloud_cover=20,
        width=256,
        height=256,
        **extra,
    )


SCENE = Scene(
    id="anchor",
    datetime=datetime(2026, 11, 27, tzinfo=timezone.utc),
    cloud_cover=5,
    bbox=[72.0, 22.5, 73.0, 23.5],
)


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setattr(providers, "_sign", lambda href, provider, collection: href)
    monkeypatch.setattr(
        providers, "read_settings", lambda: {"order": list(providers.PROVIDERS), "force": None}
    )
    monkeypatch.setattr(providers, "copernicus_quota_recent", lambda: False)
    providers.WINDOWS.items.clear()
    providers.WINDOWS.size = 0


def client():
    return providers.ProviderClient.__new__(providers.ProviderClient)


def test_cloud_pixels_fall_through_to_next_scene(tmp_path, monkeypatch):
    # Least-cloudy scene is all cloud (SCL 9) -> pixels must come from the second scene.
    vals_a = {b: 1500 for b in ("B02", "B03", "B04", "B08", "B11")}
    vals_b = {"B02": 1300, "B03": 1400, "B04": 1200, "B08": 4000, "B11": 2000}
    items = [s2_item(tmp_path, "a", 1, 9, vals_a), s2_item(tmp_path, "b", 4, 4, vals_b)]
    monkeypatch.setattr(providers, "optical_items", lambda *a, **k: items)
    values, mask, sources, start, end = client()._optical_backup(
        providers.PLANETARY, request(), SCENE, ("B04", "B08"), 256, 256
    )
    assert mask.all()
    assert [s["id"] for s in sources] == ["b"]
    # DN 1200 with offset -0.1 -> reflectance 0.02; DN 4000 -> 0.30.
    assert np.allclose(values["B04"], 0.02, atol=1e-6)
    assert np.allclose(values["B08"], 0.30, atol=1e-6)


def test_copernicus_quota_falls_back_and_labels_provider(tmp_path, monkeypatch):
    vals = {"B02": 1300, "B03": 1400, "B04": 1200, "B08": 4000, "B11": 2000}
    items = [s2_item(tmp_path, "b", 4, 4, vals)]
    monkeypatch.setattr(providers, "optical_items", lambda *a, **k: items)

    async def quota(*args, **kwargs):
        raise HTTPException(503, "quota used up")

    monkeypatch.setattr(providers.CDSEClient, "index_data", quota)
    values, mask, provenance = asyncio.run(client().index_data(request(), SCENE, "ndvi"))
    assert provenance.provider == providers.PLANETARY
    assert "Microsoft Planetary Computer" in provenance.attribution
    assert np.allclose(values[mask], (0.30 - 0.02) / 0.32, atol=1e-5)


def test_user_errors_do_not_fall_back(monkeypatch):
    async def bad(*args, **kwargs):
        raise HTTPException(422, "bad request")

    monkeypatch.setattr(providers.CDSEClient, "index_data", bad)
    with pytest.raises(HTTPException) as caught:
        asyncio.run(client().index_data(request(), SCENE, "ndvi"))
    assert caught.value.status_code == 422


def test_all_providers_failing_gives_clear_message(monkeypatch):
    async def down(*args, **kwargs):
        raise HTTPException(502, "down")

    def offline_stac(*args, **kwargs):
        raise OSError("network")

    monkeypatch.setattr(providers.CDSEClient, "band_data", down)
    monkeypatch.setattr(providers, "optical_items", offline_stac)
    with pytest.raises(HTTPException) as caught:
        asyncio.run(client().band_data(request(), SCENE))
    assert caught.value.status_code == 503 and "were all tried" in caught.value.detail


def test_forced_provider_skips_copernicus(tmp_path, monkeypatch):
    vals = {"B02": 1300, "B03": 1400, "B04": 1200, "B08": 4000, "B11": 2000}
    items = [s2_item(tmp_path, "b", 4, 4, vals)]
    monkeypatch.setattr(providers, "optical_items", lambda *a, **k: items)
    monkeypatch.setattr(
        providers, "read_settings", lambda: {"order": list(providers.PROVIDERS), "force": "earth-search"}
    )
    monkeypatch.setitem(providers.S2_ASSETS, providers.EARTH_SEARCH, providers.S2_ASSETS[providers.PLANETARY])

    async def never(*args, **kwargs):
        raise AssertionError("Copernicus must not be called")

    monkeypatch.setattr(providers.CDSEClient, "band_data", never)
    bands, mask, provenance = asyncio.run(client().band_data(request(), SCENE))
    assert provenance.provider == providers.EARTH_SEARCH and mask.all()


def test_sar_rtc_converted_to_db(tmp_path, monkeypatch):
    item = {
        "id": "s1",
        "collection": "sentinel-1-rtc",
        "bbox": [72.0, 22.5, 73.0, 23.5],
        "properties": {"datetime": "2026-11-26T01:01:22Z"},
        "assets": {
            "vv": {"href": write_cog(tmp_path / "vv.tif", 0.1, "float32", -32768)},
            "vh": {"href": write_cog(tmp_path / "vh.tif", 0.01, "float32", -32768)},
        },
    }
    monkeypatch.setattr(providers, "sar_items", lambda *a, **k: [item])

    async def quota(*args, **kwargs):
        raise HTTPException(503, "quota")

    monkeypatch.setattr(providers.CDSEClient, "sar_data", quota)
    vv, vh, mask, provenance = asyncio.run(client().sar_data(request(), SCENE))
    assert mask.all() and np.allclose(vv, -10, atol=1e-4) and np.allclose(vh, -20, atol=1e-4)
    assert provenance.collection == "sentinel-1-grd" and provenance.provider == providers.PLANETARY


def test_native_picture_size_and_png(tmp_path, monkeypatch):
    vals = {"B02": 1300, "B03": 1400, "B04": 1200, "B08": 4000, "B11": 2000}
    items = [s2_item(tmp_path, "b", 4, 4, vals)]
    monkeypatch.setattr(providers, "optical_items", lambda *a, **k: items)
    width, height = providers.native_size(BBOX)
    assert 550 < width < 650 and 520 < height < 580  # ~10 m pixels for a 6 x 5.5 km box
    data, provenance = asyncio.run(client().image(request(native=True), SCENE, native=True))
    with MemoryFile(data) as memory, memory.open() as image:
        assert (image.width, image.height) == (width, height)
    assert provenance.provider == providers.PLANETARY
    assert providers.native_size((0, 0, 3, 3))[0] == providers.NATIVE_MAX_SIDE


def test_highlight_matches_evalscript_threshold():
    bands = {
        "B02": np.array([[0.05, 0.05]]),
        "B03": np.array([[0.06, 0.06]]),
        "B04": np.array([[0.04, 0.2]]),
        "B08": np.array([[0.4, 0.21]]),
        "B11": np.array([[0.2, 0.2]]),
    }
    rgba = providers.highlight_rgba("ndvi", bands, np.ones((1, 2), bool))
    assert rgba[0, 0, 1] > 0.75  # NDVI 0.82 -> green highlight
    assert rgba[0, 1, 1] < 0.5  # NDVI 0.02 -> natural colour


def test_settings_validation(monkeypatch):
    with pytest.raises(HTTPException):
        providers.save_settings(["copernicus", "copernicus", "planetary"], None)
    with pytest.raises(HTTPException):
        providers.save_settings(list(providers.PROVIDERS), "nasa")


def test_status_says_backup_keeps_analyses_working(monkeypatch):
    from fastapi.testclient import TestClient

    from app import key_store, main

    class SignInOK:
        async def token(self, http):
            return "token"

    main.app.dependency_overrides[main.service] = lambda: SignInOK()
    main._satellite_status.clear()
    try:
        key_store.record_processing(False, "quota")
        body = TestClient(main.app).get("/api/satellite/status").json()
    finally:
        main.app.dependency_overrides.pop(main.service, None)
        main._satellite_status.clear()
    assert body["state"] == "quota" and body["backup_active"] is True
    assert "Analyses still work" in body["message"] and "Microsoft Planetary Computer" in body["message"]


def test_negative_reflectance_is_clamped(tmp_path, monkeypatch):
    # DN below the 1000 offset -> negative reflectance; must be 0 (as Sentinel Hub), not blow up NDVI.
    vals = {"B02": 900, "B03": 950, "B04": 990, "B08": 1010, "B11": 1000}
    items = [s2_item(tmp_path, "dark", 1, 4, vals)]
    monkeypatch.setattr(providers, "optical_items", lambda *a, **k: items)
    values, mask, *_ = client()._optical_backup(providers.PLANETARY, request(), SCENE, ("B04", "B08"), 64, 64)
    assert values["B04"].min() == 0 and abs(values["B08"].max() - 0.001) < 1e-6


def test_earth_search_offset_not_applied_twice():
    asset = {"raster:bands": [{"scale": 0.0001, "offset": -0.1}]}
    assert providers._band_scaling(asset, {"earthsearch:boa_offset_applied": True}) == (0.0001, 0.0)
    assert providers._band_scaling(asset, {}) == (0.0001, -0.1)
    assert providers._band_scaling({}, {"s2:processing_baseline": "05.11"}) == (0.0001, -0.1)


def _item(name, cloud, when, bbox_poly):
    w, s, e, n = bbox_poly
    return {
        "id": name,
        "geometry": {"type": "Polygon", "coordinates": [[[w, s], [e, s], [e, n], [w, n], [w, s]]]},
        "properties": {"eo:cloud_cover": cloud, "datetime": when},
    }


def test_backup_ranking_prefers_full_cover_then_newest():
    """Deep QA P08: no partial-tile seams and no stale pictures when clearer-or-equal newer scenes exist."""
    box = (67.0, 24.8, 67.1, 24.9)
    partial = _item("partial", 0.0, "2026-09-01T05:00:00Z", (66.5, 24.0, 67.05, 25.5))
    old_full = _item("old", 0.0, "2026-09-10T05:00:00Z", (66.5, 24.0, 67.5, 25.5))
    new_full = _item("new", 0.0, "2026-12-01T05:00:00Z", (66.5, 24.0, 67.5, 25.5))
    cloudy_full = _item("cloudy", 35.0, "2026-12-05T05:00:00Z", (66.5, 24.0, 67.5, 25.5))
    slightly_cloudy_newer = _item("newer3", 3.0, "2026-12-03T05:00:00Z", (66.5, 24.0, 67.5, 25.5))
    ranked = providers.rank_optical_items([partial, cloudy_full, old_full, new_full, slightly_cloudy_newer], box)
    assert [i["id"] for i in ranked] == ["newer3", "new", "old", "partial", "cloudy"]
    assert providers.covers_box(new_full, box) and not providers.covers_box(partial, box)


def test_new_optical_questions_have_highlight_pictures():
    """Deep QA P10: leaf moisture, open water and bare soil answers showed no highlight map."""
    from app import cdse
    from app.models import ImageRequest

    shape = (4, 4)
    bands = {b: np.full(shape, 0.1, dtype="float32") for b in ("B02", "B03", "B04", "B08", "B11")}
    bands["B03"][0, 0], bands["B11"][0, 0], bands["B08"][0, 0] = 0.3, 0.02, 0.05  # open water pixel
    bands["B11"][1, 1], bands["B04"][1, 1], bands["B08"][1, 1] = 0.4, 0.3, 0.2  # bare soil pixel
    bands["B08"][2, 2], bands["B04"][2, 2], bands["B11"][2, 2] = 0.4, 0.05, 0.5  # dry plant pixel
    mask = np.ones(shape, dtype=bool)
    for render, pixel in (("mndwi", (0, 0)), ("bsi", (1, 1)), ("ndmi", (2, 2))):
        assert render in cdse.VISUAL_EVALSCRIPTS and render in providers.PICTURE_BANDS
        ImageRequest(west=0, south=0, east=0.1, north=0.1, date_from="2026-01-01", date_to="2026-01-31", render=render)
        rgba = providers.highlight_rgba(render, bands, mask)
        _, _, low, high = providers.EXTRA_HIGHLIGHTS[render]
        assert rgba.shape == (*shape, 4)
        colour = rgba[pixel][:3]
        assert all(min(a, b) - 1e-6 <= c <= max(a, b) + 1e-6 for c, a, b in zip(colour, low, high)), render
        assert not np.allclose(rgba[3, 3][:3], rgba[pixel][:3]), render  # plain pixel stays natural


def test_configured_quota_block_shows_on_status_not_working(monkeypatch):
    """Deep QA P11: with SATELLITE_QUOTA_BLOCKED_UNTIL set, Admin showed green 'Working' although processing is refused."""
    from fastapi.testclient import TestClient

    from app import main

    class SignInOK:
        async def token(self, http):
            return "token"

    monkeypatch.setattr(main.settings, "satellite_quota_blocked_until", "2999-01-01")
    main.app.dependency_overrides[main.service] = lambda: SignInOK()
    main._satellite_status.clear()
    try:
        body = TestClient(main.app).get("/api/satellite/status").json()
    finally:
        main.app.dependency_overrides.pop(main.service, None)
        main._satellite_status.clear()
    assert body["ok"] is False and body["state"] == "quota"
    assert "1 January 2999" in body["message"] and body["backup_active"] is True


# ----------------------------------------------------------------- slow / failing network reads
def _io_error(message="Read failed. See previous exception for details."):
    """A rasterio read error with a CPL cause, like a GDAL HTTP timeout produces."""
    from rasterio.errors import RasterioIOError

    try:
        try:
            raise OSError("CPLE_HttpResponseError: Operation timed out after 60000 milliseconds")
        except OSError as cause:
            raise RasterioIOError(message) from cause
    except RasterioIOError as exc:
        return exc


def test_gdal_error_text_shows_the_real_reason():
    text = providers.gdal_error_text(_io_error())
    assert "Read failed" in text and "timed out after 60000" in text


def test_transient_read_is_retried_with_coarser_overview(monkeypatch, caplog):
    calls, sleeps = [], []

    def flaky(href, bbox, res, coarser=1):
        calls.append(coarser)
        if len(calls) < 3:
            raise _io_error()
        return "pixels"

    monkeypatch.setattr(providers, "_read_source_once", flaky)
    monkeypatch.setattr(providers, "_sleep", sleeps.append)
    with caplog.at_level("WARNING", logger="satquery.providers"):
        assert providers.read_source("https://x/B04.tif?sig=secret", BBOX, 0.0001) == "pixels"
    assert calls == [1, 2, 4]  # each timeout reads a 2x coarser overview
    assert sleeps == [providers.READ_BACKOFF_SECONDS, providers.READ_BACKOFF_SECONDS * 2]
    assert "timed out after 60000" in caplog.text and "secret" not in caplog.text


def test_persistent_read_failure_becomes_slow_error(monkeypatch):
    monkeypatch.setattr(providers, "_read_source_once", lambda *a, **k: (_ for _ in ()).throw(_io_error()))
    monkeypatch.setattr(providers, "_sleep", lambda s: None)
    with pytest.raises(providers.SlowReadError):
        providers.read_source("https://x/B04.tif", BBOX, 0.0001)


def test_missing_asset_is_not_retried(monkeypatch):
    calls = []

    def missing(*args, **kwargs):
        calls.append(1)
        raise _io_error("HTTP response code: 404 Not Found")

    monkeypatch.setattr(providers, "_read_source_once", missing)
    monkeypatch.setattr(providers, "_sleep", lambda s: None)
    with pytest.raises(Exception):
        providers.read_source("https://x/B04.tif", BBOX, 0.0001)
    assert calls == [1]


def test_large_windows_read_a_coarser_overview():
    # 10 m source, 10 m target, but a 20 000 px window -> capped at MAX_READ_SIDE.
    level = providers._overview_level(10.0, 10.0, 20_000)
    assert 20_000 / level <= providers.MAX_READ_SIDE and level > 1
    assert providers._overview_level(10.0, 10.0, 500) == 1
    assert providers._overview_level(10.0, 40.0, 500) == 4


def test_parallel_reads_are_capped(monkeypatch):
    import threading
    import time as _time

    active, peak, lock = [0], [0], threading.Lock()

    class FakeEnv:
        def __init__(self, **kw):
            pass

        def __enter__(self):
            with lock:
                active[0] += 1
                peak[0] = max(peak[0], active[0])
            _time.sleep(0.05)
            raise ValueError("stop")  # not transient: ends the read quickly

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(rasterio, "Env", FakeEnv)

    def worker():
        try:
            providers._read_source_once("https://x/a.tif", BBOX, 0.0001)
        except ValueError:
            with lock:
                active[0] -= 1

    threads = [threading.Thread(target=worker) for _ in range(12)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert peak[0] <= providers.COG_PARALLEL_READS


def test_slow_reads_give_friendly_message(monkeypatch):
    async def down(*args, **kwargs):
        raise HTTPException(503, "quota")

    def slow(*args, **kwargs):
        raise providers.SlowReadError(providers.SLOW_SERVER)

    monkeypatch.setattr(providers.CDSEClient, "band_data", down)
    monkeypatch.setattr(providers.ProviderClient, "_optical_backup", slow)
    with pytest.raises(HTTPException) as caught:
        asyncio.run(client().band_data(request(), SCENE))
    assert caught.value.status_code == 503
    assert "slow right now" in caught.value.detail and "smaller area" in caught.value.detail


def test_logged_errors_hide_url_tokens():
    exc = OSError("/vsicurl/https://x.blob/B04.tif?st=2026&sig=SECRETTOKEN failed")
    text = providers.gdal_error_text(exc)
    assert "SECRETTOKEN" not in text and "B04.tif?…" in text


def test_overview_tolerance_reads_20m_layer_for_17m_pixels_only_inside_the_block():
    """Ask the Earth full detail: 17 m output pixels read the 20 m overview (4x fewer bytes)."""
    assert providers._overview_level(10.0, 17.0, 3300) == 1
    with providers.overview_tolerance(1.25):
        assert providers._overview_level(10.0, 17.0, 3300) == 2
        assert providers._request_key("h", (0, 0, 1, 1), 0.1, 1)[-1] == 1.25
    assert providers._overview_level(10.0, 17.0, 3300) == 1
    assert len(providers._request_key("h", (0, 0, 1, 1), 0.1, 1)) == 5
