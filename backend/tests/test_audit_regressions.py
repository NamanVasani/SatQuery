"""Reproductions for provider-boundary, cloud-mask and local-browser failures."""
import asyncio
import json
import subprocess
from datetime import datetime, timezone
from unittest.mock import patch

import httpx
import numpy as np
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from rasterio.io import MemoryFile

from app import main
from app.cdse import CDSEClient, EVALSCRIPT, INDEX_EVALSCRIPTS, VISUAL_EVALSCRIPTS, SAR_EVALSCRIPT, with_provenance
from app.config import Settings
from app.infrastructure import InfrastructureClient
from app.landcover_metrics import summarize_confusion
from app.models import ImageRequest, InfrastructureHistoryRequest, Scene

PARAMS = ImageRequest(west=1, south=1, east=1.1, north=1.1,
                      date_from="2025-02-01", date_to="2025-02-03", width=256, height=256)
SCENE = Scene(id="scene", datetime=datetime(2025, 2, 2, tzinfo=timezone.utc),
              cloud_cover=5, bbox=PARAMS.bbox)


@pytest.mark.parametrize("script", [EVALSCRIPT, *INDEX_EVALSCRIPTS.values(), *VISUAL_EVALSCRIPTS.values()])
def test_optical_mosaic_excludes_cloud_shadow_snow_and_missing_scl(script):
    program = with_provenance(script) + '''
const assert = require('node:assert/strict');
const clear = {B02:.1, B03:.2, B04:.15, B08:.4, B11:.3, dataMask:1, SCL:4};
const tiles = [{shId:1,date:'2025-02-02',dataPath:'cloud'}, {shId:2,date:'2025-02-02',dataPath:'clear'}];
assert.ok(setup().input.includes('SCL'));
for (const SCL of [0,1,2,3,8,9,10,11,undefined]) {
  assert.deepEqual(evaluatePixel([{...clear,SCL},clear],{tiles}),renderSample(clear));
  assert.deepEqual(evaluatePixel([{...clear,SCL}],{tiles:[tiles[0]]}),Array(setup().output.bands).fill(0));
}
const metadata={}; updateOutputMetadata({}, {}, metadata);
assert.deepEqual(metadata.userData.sources.map(s=>s.id),[2]);
for (const SCL of [4,5,6,7]) {
  assert.deepEqual(evaluatePixel([{...clear,SCL}],{tiles:[tiles[0]]}),renderSample(clear));
}
'''
    subprocess.run(["node", "-e", program], check=True, capture_output=True)


@pytest.mark.parametrize("script", [*INDEX_EVALSCRIPTS.values(), *VISUAL_EVALSCRIPTS.values()])
def test_undefined_index_does_not_count_as_valid_zero(script):
    program = with_provenance(script) + '''
const assert=require('node:assert/strict');
const sample={B02:0,B03:0,B04:0,B08:0,B11:0,SCL:4,dataMask:1};
assert.deepEqual(evaluatePixel([sample],{tiles:[{shId:1,date:'2025-02-02',dataPath:'zero'}]}),Array(setup().output.bands).fill(0));
const metadata={};updateOutputMetadata({}, {}, metadata);
assert.deepEqual(metadata.userData.sources,[]);
'''
    subprocess.run(["node", "-e", program], check=True, capture_output=True)


# The keyless ohsome v1 API was retired on 2026-11-30, so these tests exercise the
# keyed v2 path (columnar "result" payloads) with a fixture key.
KEYED = Settings(ohsome_api_key="fixture")
T = "2020-01-01T00:00:00Z"


@pytest.mark.parametrize("payload", [{}, {"result": {"timestamp": [], "value": []}},
    {"result": {"timestamp": [T], "value": []}},
    {"result": {"timestamp": [T], "value": [-1]}},
    {"result": {"timestamp": [T], "value": ["nan"]}},
    {"result": {"timestamp": [T, T], "value": [1, 1]}}])
def test_incomplete_or_invalid_history_never_becomes_zero_counts(payload):
    real_client = httpx.AsyncClient
    client = InfrastructureClient(KEYED)
    request = InfrastructureHistoryRequest(west=1, south=1, east=1.1, north=1.1, year_from=2020, year_to=2021)
    with patch("app.infrastructure.httpx.AsyncClient", side_effect=lambda **kw: real_client(
            transport=httpx.MockTransport(lambda req: httpx.Response(200, json=payload)), **kw)):
        with pytest.raises(HTTPException) as raised:
            asyncio.run(client.history(request))
    assert raised.value.status_code == 502
    assert not client._cache


def test_complete_history_keeps_measured_zeros_and_caches_only_success():
    calls = []
    def reply(request):
        calls.append(request)
        return httpx.Response(200, json={"result": {
            "timestamp": [f"{year}-01-01T00:00:00Z" for year in (2020, 2021)], "value": [0, 0]}})
    real_client = httpx.AsyncClient
    client = InfrastructureClient(KEYED)
    request = InfrastructureHistoryRequest(west=1, south=1, east=1.1, north=1.1, year_from=2020, year_to=2021)
    with patch("app.infrastructure.httpx.AsyncClient", side_effect=lambda **kw: real_client(
            transport=httpx.MockTransport(reply), **kw)):
        result = asyncio.run(client.history(request))
        assert asyncio.run(client.history(request)) == result
    assert len(calls) == 5 and [r.building_count for r in result.records] == [0, 0]


def test_keyless_history_fails_fast_with_clear_503_after_v1_retirement():
    client = InfrastructureClient(Settings(ohsome_api_key=None))
    request = InfrastructureHistoryRequest(west=1, south=1, east=1.1, north=1.1, year_from=2020, year_to=2021)
    with pytest.raises(HTTPException) as raised:
        asyncio.run(client.history(request))
    assert raised.value.status_code == 503 and "OHSOME_API_KEY" in raised.value.detail


@pytest.mark.parametrize("sar", [False, True])
@pytest.mark.parametrize("payload", [{}, {"features": None}, {"features": [{}]}, ["invalid"]])
def test_malformed_catalogue_response_is_502_not_empty_or_internal_error(payload, sar):
    real_client = httpx.AsyncClient
    with patch("app.cdse.httpx.AsyncClient", side_effect=lambda **kw: real_client(
            transport=httpx.MockTransport(lambda req: httpx.Response(200, json=payload)), **kw)):
        async def run():
            client = CDSEClient(Settings())
            return await (client.search_sar(PARAMS) if sar else client.search(PARAMS))
        with pytest.raises(HTTPException) as raised:
            asyncio.run(run())
    assert raised.value.status_code == 502


@pytest.mark.parametrize("payload", [{}, {"access_token": ""}, {"access_token": "token", "expires_in": "bad"},
                                     {"access_token": "token", "expires_in": -1}])
def test_invalid_oauth_response_does_not_poison_token_cache(payload):
    async def run():
        client = CDSEClient(Settings(cdse_client_id="fixture", cdse_client_secret="fixture"))
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda req: httpx.Response(200, json=payload))) as http:
            with pytest.raises(HTTPException) as raised:
                await client.token(http)
            assert raised.value.status_code == 502 and client._token is None
    asyncio.run(run())


@pytest.mark.parametrize("sar", [False, True])
def test_analysis_raster_must_match_requested_grid(sar, monkeypatch):
    with MemoryFile() as memory:
        with memory.open(driver="GTiff", width=2, height=1, count=3 if sar else 2, dtype="float32") as ds:
            ds.write(np.ones((3 if sar else 2, 1, 2), dtype="float32"))
        data = memory.read()
    async def process(*args): return data, None
    monkeypatch.setattr(CDSEClient, "_process_sar" if sar else "_process", process)
    async def run():
        client = CDSEClient(Settings())
        return await (client.sar_data(PARAMS, SCENE) if sar else client.index_data(PARAMS, SCENE, "ndvi"))
    with pytest.raises(HTTPException) as raised:
        asyncio.run(run())
    assert raised.value.status_code == 502


def test_untrusted_browser_origin_is_rejected_before_upload_processing():
    main.request_times.clear()
    response = TestClient(main.app).post("/api/uploads/geotiff/validate",
        headers={"Origin": "https://untrusted.example"}, files={"file": ("x.tif", b"invalid", "image/tiff")})
    assert response.status_code == 403


@pytest.mark.parametrize("origin", [None, "http://localhost:3000", "http://127.0.0.1:3000", "http://testserver"])
def test_allowed_local_clients_still_reach_upload_validation(origin):
    main.request_times.clear()
    response = TestClient(main.app).post("/api/uploads/geotiff/validate",
        headers={"Origin": origin} if origin else {}, files={"file": ("x.tif", b"invalid", "image/tiff")})
    assert response.status_code == 415


def test_imbalanced_metrics_expose_majority_only_classifier():
    result = summarize_confusion(np.array([[90, 0], [10, 0]]), ["land", "water"])
    assert result["pixel_accuracy"] == result["majority_baseline_accuracy"] == 0.9
    assert result["balanced_accuracy"] == 0.5
    assert result["class_recall"]["water"] == 0
    assert result["class_precision"]["water"] is None
    assert result["mean_iou"] == 0.45
    assert result["macro_f1"] == pytest.approx((180/190)/2)


@pytest.mark.parametrize("matrix", [np.zeros((2, 2)), np.array([[1, -1], [0, 1]]),
    np.array([[np.nan, 0], [0, 1]]), np.array([[0.5, 0], [0, 1]]), np.ones((1, 2))])
def test_invalid_evaluation_counts_are_rejected(matrix):
    with pytest.raises(ValueError):
        summarize_confusion(matrix, ["land", "water"])


def test_radar_needs_no_optical_scene_classification():
    program = with_provenance(SAR_EVALSCRIPT) + '''
const assert=require('node:assert/strict');
const sample={VV:.1,VH:.03,dataMask:1};
assert.deepEqual(evaluatePixel([sample],{tiles:[{shId:1}]}),renderSample(sample));
'''
    subprocess.run(["node", "-e", program], check=True, capture_output=True)


@pytest.mark.parametrize("sar", [False, True])
def test_valid_catalogue_scenes_are_cached_and_empty_results_remain_valid(sar):
    collection = "sentinel-1-grd" if sar else "sentinel-2-l2a"
    client = CDSEClient(Settings())
    feature = {"id": "scene", "collection": collection, "bbox": PARAMS.bbox,
               "properties": {"datetime": "2025-02-02T00:00:00Z", "eo:cloud_cover": 5,"sar:instrument_mode":"IW","sar:polarizations":["VV","VH"]}}
    scenes = client._catalogue_scenes(httpx.Response(200, json={"features": [feature]}), collection)
    assert client.cached_scene("scene", PARAMS, collection) == scenes[0]
    assert client._catalogue_scenes(httpx.Response(200, json={"features": []}), collection) == []
    with pytest.raises(HTTPException):
        client._catalogue_scenes(httpx.Response(200, json={"features": [
            {**feature, "id": "new"}, {**feature, "id": "bad", "bbox": [1, 1, 0, 0]}]}), collection)
    assert set(client._scene_cache) == {"scene"}


def test_valid_oauth_token_is_reused():
    calls = []
    def reply(request):
        calls.append(request)
        return httpx.Response(200, json={"access_token": "fixture-token", "expires_in": 600})
    async def run():
        client = CDSEClient(Settings(cdse_client_id="fixture", cdse_client_secret="fixture"))
        async with httpx.AsyncClient(transport=httpx.MockTransport(reply)) as http:
            assert await client.token(http) == await client.token(http) == "fixture-token"
    asyncio.run(run())
    assert len(calls) == 1


@pytest.mark.parametrize("sar", [False, True])
def test_analysis_grid_excludes_nonbinary_masks_and_nonfinite_values(sar, monkeypatch):
    bands = np.ones((3 if sar else 2, 256, 256), dtype="float32")
    bands[-1, 0, :4] = [0, np.nan, np.inf, 2]
    bands[0, 0, 4] = np.nan
    with MemoryFile() as memory:
        with memory.open(driver="GTiff", width=256, height=256, count=len(bands), dtype="float32", crs="EPSG:4326", transform=__import__("rasterio").transform.from_bounds(*PARAMS.bbox,256,256)) as ds:
            ds.write(bands)
        data = memory.read()
    async def process(*args): return data, None
    monkeypatch.setattr(CDSEClient, "_process_sar" if sar else "_process", process)
    async def run():
        client = CDSEClient(Settings())
        return await (client.sar_data(PARAMS, SCENE) if sar else client.index_data(PARAMS, SCENE, "ndvi"))
    result = asyncio.run(run())
    mask = result[-2]
    assert not mask[0, :5].any() and mask.sum() == 256*256-5
