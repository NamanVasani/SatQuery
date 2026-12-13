"""Fixes for the wrong answers in the 2026-12-11 worldwide live re-test (realistic recorded-style values)."""
from datetime import datetime, timezone

import httpx
import numpy as np
import pytest
from fastapi import HTTPException

from app import cdse, key_store, main
from app.sar_questions import apply_dry_land_check, sar_measure, vegetation_check


def test_sahara_rock_is_not_radar_vegetation_after_optical_check():
    # Sahara: rough rock VH -15 dB, VV -9 dB gives a "vegetation-like" radar signal; NDVI 0.05 says no plants.
    vv = np.full(1000, -9.0); vh = np.full(1000, -15.0); ndvi = np.full(1000, 0.05)
    vv[:100], vh[:100], ndvi[:100] = -10.0, -14.0, 0.6  # a real oasis patch
    intent, answer, fractions = sar_measure("vegetation", vv, vh)
    assert fractions["vegetation"] == 1.0
    answer, share = apply_dry_land_check("vegetation", answer, fractions, vegetation_check(vv, vh, ndvi))
    assert share == pytest.approx(0.1) and "no plants" in answer


def test_radar_vegetation_without_optical_says_not_cross_checked():
    vv = np.full(100, -9.0); vh = np.full(100, -15.0)
    _, answer, fractions = sar_measure("vegetation", vv, vh)
    answer, _ = apply_dry_land_check("vegetation", answer, fractions, None)
    assert "Not cross-checked" in answer


@pytest.mark.parametrize("dark_share,phrase", [(0.298, "not checked against an optical picture"), (0.40, "mountain shadow")])
def test_desert_or_mountain_flood_without_optical_check_is_flagged(dark_share, phrase):
    # Gobi 29.8% / Alps 27.3%: the optical check could not run (timeout), the answer used to say nothing.
    n = 1000; vv = np.full(n, -12.0); vv[: int(n * dark_share)] = -19.0; vh = vv - 7
    _, answer, fractions = sar_measure("surface_water", vv, vh)
    answer, _ = apply_dry_land_check("surface_water", answer, fractions, None)
    assert phrase in answer


def response(status):
    return httpx.Response(status, request=httpx.Request("POST", "https://sh.example/process"))


def test_processing_403_is_quota_in_plain_english_and_status_reports_it():
    with pytest.raises(HTTPException) as raised:
        cdse.processing_outcome(response(403))
    assert raised.value.status_code == 503 and "allowance" in raised.value.detail and "renews on" in raised.value.detail
    assert "Sentinel Hub" not in raised.value.detail and "403" not in raised.value.detail
    assert key_store.quota_blocked(key_store.read_status())
    cdse.processing_outcome(response(200))  # quota renewed / new key: cleared on the next success
    assert not key_store.quota_blocked(key_store.read_status())
    assert key_store.read_status()["processing_calls"] == 2


def test_other_processing_errors_are_friendly():
    for status, words in ((429, "busy"), (500, "error 500")):
        with pytest.raises(HTTPException) as raised:
            cdse.processing_outcome(response(status))
        assert words in raised.value.detail and "Sentinel Hub" not in raised.value.detail


def test_quota_reset_is_first_of_next_month():
    assert cdse.quota_reset_date(datetime(2026, 12, 11, tzinfo=timezone.utc)) == "1 January 2027"
    assert cdse.quota_reset_date(datetime(2026, 3, 31, tzinfo=timezone.utc)) == "1 April 2026"


def test_status_says_quota_used_up_even_though_sign_in_works():
    from fastapi.testclient import TestClient

    class SignInOK:
        async def token(self, http):
            return "token"

    main.app.dependency_overrides[main.service] = lambda: SignInOK()
    try:
        key_store.record_processing(False, "quota")
        body = TestClient(main.app).get("/api/satellite/status").json()
        assert body["ok"] is False and body["state"] == "quota" and "renews on" in body["message"]
        assert body["processing_refused"] == 1
    finally:
        main.app.dependency_overrides.pop(main.service, None)


def test_turbid_lake_ndwi_answer_points_to_open_water():
    # Lake Victoria: NDWI about 0.07 everywhere, so 0% above 0.2 but 100% above 0.
    from fastapi.testclient import TestClient
    from app.models import ProcessingProvenance, Scene

    class Lake:
        def cached_scene(self, *a):
            return None

        async def search(self, params):
            return [Scene(id="S2", datetime=datetime(2026, 7, 2, tzinfo=timezone.utc), cloud_cover=3, bbox=params.bbox)]

        async def index_data(self, request, scene, index):
            prov = ProcessingProvenance(collection="sentinel-2-l2a", time_from=scene.datetime, time_to=scene.datetime,
                                        mosaicking_order="fixture", sources=[], raster_sha256="a" * 64)
            return np.full((8, 8), 0.07, "float32"), np.ones((8, 8), bool), prov

    main.app.dependency_overrides[main.service] = lambda: Lake()
    try:
        r = TestClient(main.app).post("/api/analysis/question", json={
            "west": 32.9, "south": -1.1, "east": 32.95, "north": -1.05, "date_from": "2026-06-01", "date_to": "2026-09-01",
            "question": "water", "question_id": "surface_water"})
        assert r.status_code == 200, r.text
        assert "0.0%" in r.json()["answer"] and "open water" in r.json()["answer"]
    finally:
        main.app.dependency_overrides.pop(main.service, None)
