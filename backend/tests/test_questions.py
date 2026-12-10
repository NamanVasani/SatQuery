"""Routing and calculation tests for every optical and radar question."""

import numpy as np
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app import main
from app.assistant import supported_request
from app.optical_questions import QUESTIONS, measure_bands, optical_question_id
from app.sar_questions import LABELS, sar_fractions, sar_measure, sar_target
from datetime import datetime, timezone

from app.models import ProcessingProvenance, Scene

# Own fakes: importing tests.test_api a second time would replace its overrides.
base = {"west": 72.5, "south": 22.9, "east": 72.7, "north": 23.1, "date_from": "2025-01-01", "date_to": "2025-03-01"}


def provenance(scene):
    return ProcessingProvenance(collection=scene.collection, time_from=scene.datetime, time_to=scene.datetime,
                                mosaicking_order="fixture", sources=[], raster_sha256="a" * 64)


class FakeCDSE:
    def cached_scene(self, scene_id, *args):
        return None

    async def search(self, params):
        return [Scene(id="S2_TEST", datetime=datetime(2025, 2, 2, tzinfo=timezone.utc), cloud_cover=3.4, bbox=params.bbox)]

    async def search_sar(self, params):
        return [Scene(id="S1_TEST", datetime=datetime(2025, 2, 3, tzinfo=timezone.utc), cloud_cover=0,
                      bbox=params.bbox, collection="sentinel-1-grd")]

    async def index_data(self, request, scene, index):
        return np.array([[0.4, 0.2], [0.5, -0.1]], dtype="float32"), np.ones((2, 2), dtype=bool), provenance(scene)

    async def sar_data(self, request, scene):
        vv = np.array([[-20, -7], [-12, -5]], dtype="float32")
        return vv, vv - 6, np.ones((2, 2), dtype=bool), provenance(scene)

# One pixel per land type; values are typical Sentinel-2 surface reflectances.
PIXELS = {
    #             B02   B03   B04   B08   B11
    "forest": (0.03, 0.06, 0.03, 0.45, 0.18),  # NDVI 0.875, NDMI 0.43
    "dry_scrub": (0.06, 0.08, 0.09, 0.20, 0.30),  # NDVI 0.38, NDMI -0.2
    "water": (0.08, 0.10, 0.06, 0.03, 0.01),  # NDWI 0.54, MNDWI 0.82
    "soil": (0.10, 0.14, 0.20, 0.25, 0.38),  # NDVI 0.11, BSI 0.18
    "roof": (0.15, 0.16, 0.17, 0.22, 0.26),  # NDBI 0.08, BSI 0.06
}


def bands(names, repeat=1):
    # repeat tiles the pixels so leaf moisture has enough vegetated pixels (MIN_VEGETATION_PIXELS).
    stack = np.tile(np.array([PIXELS[name] for name in names], dtype="float32").T[:, None, :], (1, 1, repeat))
    return {band: stack[i] for i, band in enumerate(("B02", "B03", "B04", "B08", "B11"))}


ALL = list(PIXELS)


@pytest.mark.parametrize(
    "question_id,share",
    [
        ("dense_vegetation", 0.2),  # forest only
        ("leaf_moisture", 0.5),  # of forest + dry scrub, dry scrub is low-moisture
        ("open_water", 0.2),
        ("bare_soil", 0.2),  # soil only; roof BSI 0.06 stays below 0.1
    ],
)
def test_measure_bands_on_synthetic_pixels(question_id, share):
    stats, answer = measure_bands(question_id, bands(ALL, 100), np.ones((1, 500), dtype=bool))
    assert stats.target_fraction == pytest.approx(share)
    assert stats.index == QUESTIONS[question_id].index
    assert f"{share * 100:.1f}%" in answer


def test_dense_vegetation_reports_sparse_share_and_leaf_moisture_its_region():
    dense, _ = measure_bands("dense_vegetation", bands(ALL), np.ones((1, 5), dtype=bool))
    assert dense.secondary_fraction == pytest.approx(0.2)  # dry scrub NDVI 0.38
    moisture, answer = measure_bands("leaf_moisture", bands(ALL, 100), np.ones((1, 500), dtype=bool))
    assert moisture.region_fraction == pytest.approx(0.4) and moisture.target_direction == "below"
    assert "40.0%" in answer and "50.0%" in answer


def test_bare_soil_excludes_dry_vegetation_with_high_bsi():
    # Leaf-off dry forest can have BSI above 0.1; the NDVI below 0.2 rule keeps it out.
    leafy = {"B02": np.array([[0.05]]), "B03": np.array([[0.07]]), "B04": np.array([[0.10]]),
             "B08": np.array([[0.22]]), "B11": np.array([[0.36]])}
    stats, _ = measure_bands("bare_soil", leafy, np.ones((1, 1), dtype=bool))
    assert stats.mean > 0.1 and stats.target_fraction == 0


def test_masked_pixels_are_ignored_and_no_vegetation_refuses_leaf_moisture():
    mask = np.array([[False, False, True, True, True]])
    stats, _ = measure_bands("open_water", bands(ALL), mask)
    assert stats.target_fraction == pytest.approx(1 / 3, abs=1e-4) and stats.valid_pixels == 3
    with pytest.raises(HTTPException) as raised:
        measure_bands("leaf_moisture", bands(["water", "soil", "roof"]), np.ones((1, 3), dtype=bool))
    assert raised.value.status_code == 422


@pytest.mark.parametrize(
    "question,index,question_id,expected",
    [
        ("anything", None, "bare_soil", "bare_soil"),
        ("How much of this area is covered by vegetation?", "ndvi", "dense_vegetation", "dense_vegetation"),
        ("How dense is the forest canopy?", "ndvi", None, "dense_vegetation"),
        ("Is the vegetation short of moisture?", "ndvi", None, "leaf_moisture"),
        ("Signs of drought in crops?", None, None, "leaf_moisture"),
        ("How much bare soil is there?", None, None, "bare_soil"),
        ("How much open water is there?", "ndwi", None, "open_water"),
        ("How much water is in this area?", None, None, "surface_water"),
        ("Where is vegetation concentrated?", None, None, "vegetation"),
        ("How dense is the city?", "ndbi", None, "built_up"),
        ("Measure tree canopy", "ndvi", None, "vegetation"),
    ],
)
def test_optical_routing(question, index, question_id, expected):
    assert optical_question_id(question, question_id, index) == expected


@pytest.mark.parametrize(
    "question,index",
    [
        ("How much snow is there?", None),
        ("Show burned area", "ndvi"),
        ("What is the cloud cover?", None),
        ("How healthy is the vegetation?", "ndvi"),
        ("How much soil moisture?", None),
        ("How many trees?", "ndvi"),
        ("Is there bare soil and open water?", None),
        ("What is the weather tomorrow?", None),
    ],
)
def test_optical_refuses_unsupported(question, index):
    with pytest.raises(HTTPException) as raised:
        optical_question_id(question, None, index)
    assert raised.value.status_code == 422


@pytest.mark.parametrize(
    "question,index,question_id,expected",
    [
        ("x x x", None, "vegetation", "vegetation"),
        ("Is there flood water?", None, None, "surface_water"),
        ("How much calm open water is there?", None, None, "open_water"),
        ("How much vegetation does radar see?", None, None, "vegetation"),
        ("Where are crops or forest?", None, None, "vegetation"),
        ("Where are the buildings?", None, None, "rough_surface"),
        ("anything", "ndvi", None, "vegetation"),
    ],
)
def test_sar_routing(question, index, question_id, expected):
    assert sar_target(question, index, question_id) == expected


def test_sar_fractions_on_synthetic_backscatter():
    #            water  calm  crop   forest  roof
    vv = np.array([-18.0, -20.0, -11.0, -8.5, -1.0])
    vh = np.array([-22.0, -27.0, -17.0, -13.0, -9.0])
    fractions = sar_fractions(vv, vh)
    assert fractions["surface_water"] == pytest.approx(0.4)
    assert fractions["open_water"] == pytest.approx(0.2)
    assert fractions["vegetation"] == pytest.approx(0.4)  # crop + forest; the roof has VV above -6
    assert fractions["rough_surface"] == pytest.approx(0.2)
    _, answer, _ = sar_measure("vegetation", vv, vh)
    assert "40.0%" in answer and "Caution" in answer  # 20% very bright pixels


def test_sar_vegetation_without_bright_buildings_has_no_caution():
    _, answer, _ = sar_measure("vegetation", np.array([-11.0, -9.0]), np.array([-16.0, -14.0]))
    assert "100.0%" in answer and "Caution" not in answer


class BandCDSE(FakeCDSE):
    async def band_data(self, request, scene):
        data = bands(ALL, 100)
        return data, np.ones((1, 500), dtype=bool), provenance(scene)


@pytest.fixture
def band_client():
    saved = dict(main.app.dependency_overrides)
    main.app.dependency_overrides[main.service] = lambda: BandCDSE()
    yield TestClient(main.app)
    main.app.dependency_overrides.clear()
    main.app.dependency_overrides.update(saved)


@pytest.mark.parametrize("question_id", list(QUESTIONS))
def test_every_optical_question_answers_through_the_api(band_client, question_id):
    response = band_client.post(
        "/api/analysis/question",
        json={**base, "width": 256, "height": 256, "question": "Picked card", "question_id": question_id},
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["question_id"] == question_id and payload["statistics"]["index"] == QUESTIONS[question_id].index
    assert payload["statistics"]["target_label"] == QUESTIONS[question_id].target_label
    assert len(payload["limitations"]) == 2


@pytest.mark.parametrize("question_id", list(LABELS))
def test_every_radar_question_answers_through_the_api(band_client, question_id):
    response = band_client.post(
        "/api/analysis/sar",
        json={**base, "width": 256, "height": 256, "question": "Picked card", "question_id": question_id},
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["question_id"] == question_id and payload["statistics"]["target_label"] == LABELS[question_id]
    assert 0 <= payload["statistics"]["target_fraction"] <= 1


def test_api_rejects_unknown_question_id(band_client):
    for path in ("/api/analysis/question", "/api/analysis/sar"):
        response = band_client.post(path, json={**base, "question": "Picked card", "question_id": "snow"})
        assert response.status_code == 422


@pytest.mark.parametrize(
    "path,body,status",
    [
        ("/api/analysis/question", {"question": "Picked card", "question_id": "vegetation"}, 200),
        ("/api/analysis/question", {"question": "How much bare soil is there?"}, 422),
        ("/api/analysis/question", {"question": "Picked card", "question_id": "leaf_moisture"}, 422),
        ("/api/analysis/sar", {"question": "Picked card", "question_id": "rough_surface"}, 200),
        ("/api/analysis/sar", {"question": "Picked card", "question_id": "vegetation"}, 422),
    ],
)
def test_demo_answers_recorded_questions_and_refuses_the_rest(monkeypatch, path, body, status):
    monkeypatch.setattr(main.settings, "satquery_demo", True)
    response = TestClient(main.app).post(path, json=body)
    assert response.status_code == status, response.text
    if status == 422:
        assert "not in the recorded demo sample" in response.json()["detail"]
    else:
        assert response.json()["question_id"] == body["question_id"]


def test_ai_query_accepts_single_date_bare_soil_but_not_its_change():
    assert supported_request("How much bare soil is in this area?")[0] == "current"
    assert supported_request("Is the vegetation short of moisture?")[0] == "current"
    with pytest.raises(HTTPException):
        supported_request("How did bare soil change between 2019 and 2024?")
