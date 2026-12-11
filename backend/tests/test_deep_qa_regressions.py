"""Regression tests for the deep QA round (problem IDs refer to the QA problem list)."""

import asyncio

import numpy as np
from fastapi.testclient import TestClient

from app import farm_flood_routes, farm_health, flood_check, main, providers
from app.models import Scene


def test_session_check_is_not_in_the_sign_in_rate_bucket():
    """P01: 40 quick page loads (each calls /api/auth/me) must not lock the person out with 429."""
    main.request_times.clear()
    client = TestClient(main.app)
    codes = {client.get("/api/auth/me").status_code for _ in range(40)}
    main.request_times.clear()
    assert 429 not in codes


def test_every_shared_client_has_backup_providers():
    """P03/P04: the watcher, farm and flood routes must not create a plain CDSEClient (no backups)."""
    for attr in ("cdse",):
        if hasattr(main.app.state, attr):
            delattr(main.app.state, attr)
    try:
        assert isinstance(main._cdse_client(), providers.ProviderClient)
        delattr(main.app.state, "cdse")

        class Req:
            app = main.app

        made = asyncio.run(farm_flood_routes.shared_client(Req(), main.settings))
        assert isinstance(made, providers.ProviderClient)
    finally:
        if hasattr(main.app.state, "cdse"):
            delattr(main.app.state, "cdse")


def test_farm_health_uses_the_provider_layer_not_raw_processing():
    """P05: Farm health called client._process directly, so the backup provider was never used."""
    width, height = farm_health.field_grid([72.80, 19.00, 72.81, 19.01])
    calls = []

    class Fake:
        async def farm_indices(self, request, scene, evalscript):
            calls.append(request.width)
            stack = np.stack([np.full((height, width), 0.5), np.full((height, width), 0.1), np.ones((height, width))])
            return providers._tiff(stack, request.bbox, "float32")

        async def _process(self, *a, **k):
            raise AssertionError("raw Copernicus processing must not be called")

    req = farm_health.FarmHealthRequest(west=72.80, south=19.00, east=72.81, north=19.01)
    scene = Scene(id="s", datetime="2026-11-20T05:00:00Z", cloud_cover=1.0, collection="sentinel-2-l2a", bbox=[72.8, 19.0, 72.81, 19.01])
    ndvi, ndmi, mask = asyncio.run(farm_health.fetch_field(Fake(), req, scene))
    assert calls and mask.all() and abs(float(ndvi.mean()) - 0.5) < 1e-6


def test_flood_dem_skips_copernicus_when_processing_is_refused(monkeypatch):
    """P06: the terrain step posted to Copernicus even while blocked; it must read the backup DEM instead."""
    monkeypatch.setattr(providers, "copernicus_usable", lambda: False)
    monkeypatch.setattr(providers, "dem_heights", lambda bbox, w, h: np.full((h, w), 12.0, dtype="float32"))

    async def refuse(*a, **k):
        raise AssertionError("Copernicus DEM must not be requested")

    monkeypatch.setattr(flood_check, "_copernicus_dem", refuse)
    heights = asyncio.run(flood_check.fetch_dem(providers.ProviderClient(main.settings), [72.8, 19.0, 72.9, 19.1]))
    assert heights is not None and float(heights.mean()) == 12.0


def test_ai_query_points_to_the_right_page():
    """P14: refused questions should say which page can answer them."""
    assert "SAR Radar" in main.page_hint("ships near Mumbai port")
    assert "Flood check" in main.page_hint("Is there flooding in Dhaka this week?")
    assert "English" in main.page_hint("दिल्ली में कितनी हरियाली है?")
    assert main.page_hint("How green is Karachi?") == ""


def test_pdf_keeps_hindi_and_marks_unsupported_scripts():
    """P15: Japanese/Arabic text vanished from the PDF without a trace."""
    import io

    from pypdf import PdfReader

    from app import report_pdf

    report = {
        "module": "Optical Analysis",
        "question": "क्या यहाँ पानी है? 東京 <script>",
        "answer": "हाँ, 5% पानी।",
        "area": "Delhi",
        "created_at": "2026-12-11T00:00:00+00:00",
    }
    text = PdfReader(io.BytesIO(report_pdf.render_pdf(report, []))).pages[0].extract_text()
    assert "□□" in text and "<script>" in text and "पानी" in text


def test_watch_refuses_polar_boxes():
    """P23: a box at 89.5°N was accepted but can never get a Sentinel-2 picture."""
    import pytest

    from app import watch

    with pytest.raises(watch.WatchError):
        watch._clean_box(0.0, 89.5, 0.2, 89.7)
    assert watch._clean_box(72.8, 19.0, 72.82, 19.02)


def test_crop_type_outside_india_says_so():
    """P20: 'The lat is outside the allowed range.' became a plain India-only message."""
    import pytest
    from pydantic import ValidationError

    with pytest.raises(ValidationError, match="only for fields in India"):
        main.CropTypeRequest(lat=51.5, lon=0.1, season_year=2025)


def test_land_cover_answers_use_plain_class_names():
    """P24: answers showed raw model labels such as 'artificial_surface' and 'other_land'."""
    from app import landcover, satellite_model

    for titles in (satellite_model.CLASS_TITLES, landcover.CLASS_TITLES):
        assert all("_" not in name and name[0].isupper() for name in titles.values())
    assert set(satellite_model.CLASS_TITLES) == set(satellite_model.CLASSES)
    assert set(landcover.CLASS_TITLES) == set(landcover.CLASS_NAMES)


def test_missing_land_cover_model_message_is_for_people(monkeypatch, tmp_path):
    """P25: 'Satellite ONNX artifact ... Verify the frozen export.' was shown to users."""
    import pytest
    from fastapi import HTTPException

    from app import satellite_model

    monkeypatch.setattr(satellite_model, "ONNX_PATH", tmp_path / "missing.onnx")
    if hasattr(satellite_model.onnx_model, "cache_clear"):
        satellite_model.onnx_model.cache_clear()
    with pytest.raises(HTTPException) as caught:
        satellite_model.onnx_model()
    assert "ONNX" not in caught.value.detail and "other analyses still work" in caught.value.detail
    if hasattr(satellite_model.onnx_model, "cache_clear"):
        satellite_model.onnx_model.cache_clear()


def test_crop_type_says_no_crop_where_nothing_grows(monkeypatch):
    """P28: a city point (peak NDVI 0.07) was called 'Wheat 56.6%'."""
    import sys

    sys.path.insert(0, str(__import__("pathlib").Path(__file__).parent))
    from test_crop_type import synthetic_obs

    from app import crop_type

    days, obs = synthetic_obs()
    obs = np.array(obs, dtype="float32")
    obs[:, 1] = obs[:, 0] * 1.05  # columns red, nir, swir: NIR ~ red, so NDVI stays near 0 all season
    monkeypatch.setattr(crop_type, "cached", lambda key: None)
    monkeypatch.setattr(crop_type, "store", lambda key, result: None)
    monkeypatch.setattr(crop_type, "fetch_series", lambda *a: (days, obs, []))
    result = crop_type.classify_point(None, 75.853, 30.912, crop_type.latest_complete_season())
    assert result["status"] == "not_vegetated" and "no crop is growing" in result["message"]


def test_crop_type_cached_old_answer_also_gets_the_no_crop_rule(monkeypatch):
    """P28: an answer cached before the fix ('Wheat' at a city point) must not come back."""
    from app import crop_type

    old = {"status": "ok", "prediction": "wheat", "confidence": 0.566, "phenology": {"peak_ndvi": 0.07}}
    monkeypatch.setattr(crop_type, "cached", lambda key: dict(old))
    result = crop_type.classify_point(None, 75.853, 30.912, crop_type.latest_complete_season())
    assert result["status"] == "not_vegetated" and "prediction" not in result and result["cached"]
