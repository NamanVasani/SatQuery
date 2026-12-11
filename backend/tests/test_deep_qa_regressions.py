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
