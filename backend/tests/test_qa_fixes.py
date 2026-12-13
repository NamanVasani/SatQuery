"""Regression tests for the 2026-12-09 QA report fixes (realistic Sentinel pixel values)."""

import asyncio

import httpx
import numpy as np
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app import cdse, geocode, main, report_pdf
from app.models import SearchParams
from app.optical_questions import measure_bands
from app.sar_questions import apply_dry_land_check, dry_land_check, sar_fractions, sar_measure, sar_target
from app.scene_reasons import check_dates, no_scene_reason

BANDS = ("B02", "B03", "B04", "B08", "B11")
#                 B02   B03   B04   B08   B11   (surface reflectance)
SAND = (0.12, 0.17, 0.22, 0.27, 0.35)  # Mojave / Thar dry sand: NDBI 0.13, BSI 0.19, red/blue 1.8
CITY = (0.10, 0.11, 0.13, 0.17, 0.21)  # concrete and asphalt: NDBI 0.11, red/blue 1.3
FOREST = (0.03, 0.06, 0.03, 0.45, 0.18)
WATER = (0.08, 0.10, 0.06, 0.03, 0.01)


def tile(pixels: list[tuple], repeat: int = 100) -> tuple[dict, np.ndarray]:
    stack = np.tile(np.array(pixels, dtype="float32").T[:, None, :], (1, 1, repeat))
    return {band: stack[i] for i, band in enumerate(BANDS)}, np.ones(stack.shape[1:], dtype=bool)


# --- 1. key health check and plain messages ---------------------------------------------------


def test_rejected_key_gives_plain_message():
    settings = main.settings.model_copy(update={"cdse_client_id": "id"})
    from pydantic import SecretStr

    settings.cdse_client_secret = SecretStr("bad")
    client = cdse.CDSEClient(settings)
    transport = httpx.MockTransport(lambda request: httpx.Response(401, json={"error": "invalid_client"}))

    async def run():
        async with httpx.AsyncClient(transport=transport) as http:
            await client.token(http)

    with pytest.raises(HTTPException) as raised:
        asyncio.run(run())
    assert raised.value.detail == cdse.AUTH_REJECTED and "CDSE" not in raised.value.detail


def test_status_endpoint_reports_rejected_key():
    class Rejecting:
        async def token(self, http):
            raise HTTPException(502, cdse.AUTH_REJECTED)

    main.app.dependency_overrides[main.service] = lambda: Rejecting()
    try:
        body = TestClient(main.app).get("/api/satellite/status").json()
    finally:
        main.app.dependency_overrides.pop(main.service)
    assert body["ok"] is False and body["state"] == "rejected" and body["message"].startswith(cdse.AUTH_REJECTED)


# --- 2. radar: dry sand is not a flood --------------------------------------------------------


def test_dry_sand_dark_radar_is_removed_by_optical_check():
    # Dry desert sand: VV about -19 dB, VH about -27 dB (as dark as calm water).
    vv = np.array([-19.0] * 9 + [-20.0])
    vh = np.array([-27.0] * 9 + [-27.0])
    sand, water = SAND, WATER
    mndwi = np.array([(sand[1] - sand[4]) / (sand[1] + sand[4])] * 9 + [(water[1] - water[4]) / (water[1] + water[4])])
    bsi = np.array([((sand[4] + sand[2]) - (sand[3] + sand[0])) / (sum(sand[i] for i in (4, 2, 3, 0)))] * 9 + [-0.5])
    fractions = sar_fractions(vv, vh)
    assert fractions["surface_water"] == pytest.approx(1.0)  # radar alone says 100% "flood"
    check = dry_land_check(vv, vh, mndwi, bsi)
    _, answer, _ = sar_measure("surface_water", vv, vh)
    answer, share = apply_dry_land_check("surface_water", answer, fractions, check)
    assert share == pytest.approx(0.1) and "dry sand" in answer and "10.0%" in answer


def test_large_dark_share_without_optical_gets_caveat():
    vv, vh = np.full(10, -19.0), np.full(10, -27.0)
    fractions = sar_fractions(vv, vh)
    _, answer, _ = sar_measure("surface_water", vv, vh)
    answer, share = apply_dry_land_check("surface_water", answer, fractions, None)
    assert share == 1.0 and "dry sand" in answer and "Caution" in answer


def test_sar_default_question_is_accepted():
    from app.models import SarAnalysisRequest

    default = SarAnalysisRequest.model_fields["question"].default
    assert sar_target(default) == "surface_water"


# --- 3. optical: desert is not built-up -------------------------------------------------------


def test_desert_is_not_built_up_but_city_is():
    bands, mask = tile([SAND])
    stats, answer = measure_bands("built_up", bands, mask)
    assert stats.target_fraction == 0 and stats.secondary_fraction == 1 and "bare sand or soil" in answer
    bands, mask = city_block()
    stats, answer = measure_bands("built_up", bands, mask)
    assert stats.target_fraction > 0.9 and stats.secondary_fraction == 0 and "Note" not in answer


SHADOW = (0.04, 0.045, 0.05, 0.07, 0.08)  # lane or building shadow between roofs


def city_block(size: int = 60) -> tuple[dict, np.ndarray]:
    """Roofs and shadows alternating every 2 pixels (20 m), like a dense old city at 10 m."""
    rows, cols = np.indices((size, size))
    roof = ((rows // 2 + cols // 2) % 2 == 0)
    out = {}
    for i, band in enumerate(BANDS):
        out[band] = np.where(roof, CITY[i], SHADOW[i]).astype("float32")
    return out, np.ones((size, size), dtype=bool)


# --- 4. PDF unicode -----------------------------------------------------------------------------


def test_pdf_keeps_hindi_and_symbols():
    pdf = report_pdf.render_pdf(
        {"module": "Optical", "question": "वनस्पति ✓ → 25 °C", "answer": "São Paulo – ok", "created_at": "2026-12-09T00:00:00Z"},
        [],
    )
    assert pdf.startswith(b"%PDF") and b"NotoSansDevanagari" in pdf and b"DejaVuSans" in pdf
    import io
    from pypdf import PdfReader

    text = PdfReader(io.BytesIO(pdf)).pages[0].extract_text()
    assert "✓" in text and "São Paulo" in text and "?????" not in text


# --- 5. place search ---------------------------------------------------------------------------


def test_coordinates_make_a_small_box():
    place = geocode.parse_coordinates("23.03, 72.58")
    assert place["bbox"] == [72.53, 22.98, 72.63, 23.08]
    with pytest.raises(HTTPException):
        geocode.parse_coordinates("95, 10")
    assert geocode.parse_coordinates("Rotterdam") is None


def test_nominatim_is_called_politely_and_cached(monkeypatch):
    geocode._cache.clear()
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json=[{"lat": "51.92", "lon": "4.48", "display_name": "Rotterdam, Netherlands",
                                          "boundingbox": ["51.84", "52.0", "3.94", "4.6"], "addresstype": "city"}])

    transport = httpx.MockTransport(handler)
    first = asyncio.run(geocode.search_place("Rotterdam", transport))
    again = asyncio.run(geocode.search_place("  rotterdam ", transport))
    assert first == again and len(seen) == 1
    assert seen[0].headers["User-Agent"] == "SatQuery/1.0"
    west, south, east, north = first[0]["bbox"]
    assert east - west <= 2 and north - south <= 2


def test_huge_lake_box_is_trimmed_to_two_degrees():
    places = geocode._parse([{"lat": "-1", "lon": "33", "display_name": "Lake Victoria", "boundingbox": ["-3", "0.5", "31.5", "34.9"]}])
    west, south, east, north = places[0]["bbox"]
    assert places[0]["trimmed"] and east - west == pytest.approx(2) and north - south == pytest.approx(2)


# --- 6. specific "no picture" reasons ----------------------------------------------------------


def params(**kw):
    base = {"west": 0, "south": 0, "east": 0.2, "north": 0.2, "date_from": "2025-01-01", "date_to": "2025-02-01"}
    return SearchParams(**{**base, **kw})


def test_future_and_pre_launch_dates_are_explained():
    with pytest.raises(HTTPException) as raised:
        check_dates(params(date_from="2099-01-01", date_to="2099-02-01"))
    assert "future" in raised.value.detail
    with pytest.raises(HTTPException) as raised:
        check_dates(params(date_from="2010-01-01", date_to="2010-03-01"))
    assert "2015" in raised.value.detail
    check_dates(params(date_from="2015-01-01", date_to="2015-03-01"), "sentinel-1")  # radar existed


def test_ocean_polar_and_cloud_reasons():
    assert "open sea" in no_scene_reason(params(west=-30, east=-29.8), False)  # one open-sea message everywhere
    assert "polar night" in no_scene_reason(params(south=78, north=78.2, date_from="2025-12-01", date_to="2025-12-31"), False)
    assert "cloud" in no_scene_reason(params(), True)


def test_api_explains_future_dates_before_calling_copernicus():
    response = TestClient(main.app).post(
        "/api/analysis/question",
        json={"west": 72.5, "south": 22.9, "east": 72.7, "north": 23.1, "date_from": "2099-01-01",
              "date_to": "2099-02-01", "question": "Picked card", "question_id": "vegetation"},
    )
    assert response.status_code == 422 and "future" in response.json()["detail"]


# --- 7. per-user rate limit --------------------------------------------------------------------


def test_analysis_rate_limit_per_user():
    client = TestClient(main.app)
    body = {"west": 72.5, "south": 22.9, "east": 72.7, "north": 23.1, "date_from": "2099-01-01",
            "date_to": "2099-02-01", "question": "Picked card", "question_id": "vegetation"}
    codes = [client.post("/api/analysis/question", json=body).status_code for _ in range(main.USER_ANALYSIS_PER_MINUTE + 1)]
    assert codes[:-1] == [422] * main.USER_ANALYSIS_PER_MINUTE and codes[-1] == 429


# --- 8. leaf moisture minimum and friendly validation -----------------------------------------


def test_leaf_moisture_needs_real_vegetation():
    bands, mask = tile([CITY] * 99 + [FOREST], 1)  # one tree pixel in a city
    with pytest.raises(HTTPException) as raised:
        measure_bands("leaf_moisture", bands, mask)
    assert "too few" in raised.value.detail


def test_validation_messages_are_plain():
    response = TestClient(main.app).post(
        "/api/analysis/question",
        json={"west": 70, "south": 20, "east": 75, "north": 21, "date_from": "2025-01-01", "date_to": "2025-02-01",
              "question": "Picked card", "question_id": "vegetation"},
    )
    detail = response.json()["detail"]
    assert response.status_code == 422 and "220 km" in detail[0]["msg"] and "input" not in detail[0]


# --- live re-test fixes (2026-12-11) ----------------------------------------------------------------
PLOUGHED = (0.09, 0.12, 0.14, 0.20, 0.27)  # Punjab harvested field: NDBI 0.15, BSI 0.17, NDVI 0.18, red/blue 1.56
SNOW = (0.45, 0.48, 0.47, 0.42, 0.05)  # snow/ice: MNDWI 0.81, bright everywhere
DARK_ROOF = (0.05, 0.06, 0.06, 0.18, 0.04)  # dark roof / shadow with MNDWI above 0 but NIR-bright


def test_smooth_ploughed_farmland_is_not_built_up():
    stats, answer = measure_bands("built_up", *tile([PLOUGHED]))
    assert stats.target_fraction == 0


def test_open_water_ignores_snow_and_nir_bright_dark_roofs():
    stats, answer = measure_bands("open_water", *tile([WATER, SNOW, DARK_ROOF, FOREST]))
    assert stats.target_fraction == 0.25
    assert stats.secondary_fraction == 0.5 and "not counted" in answer
