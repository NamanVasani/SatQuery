"""Worldwide crop map (Farms & crops -> Which crop): features, the live answer and the API checks."""

import base64
import io
from datetime import date

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import crop_world as cw
from app import main
from app.farm_series import MonthPicture

MONTHS = [f"2023-{m:02d}" for m in range(1, 13)]
# Typical maize curve in the US corn belt (median of CDL 2023 fields, Iowa).
MAIZE = [0.2, 0.19, 0.18, 0.2, 0.2, 0.8, 0.89, 0.85, 0.63, 0.22, 0.19, 0.2]


def test_calendar_order_shifts_the_southern_hemisphere():
    north = cw.calendar_order(MONTHS, 42.0)
    south = cw.calendar_order(MONTHS, -13.0)
    assert [MONTHS[i] for i in north][:2] == ["2023-01", "2023-02"]
    assert [MONTHS[i] for i in south][:2] == ["2023-07", "2023-08"]  # July is "January" south of the equator
    window = [f"2022-{m:02d}" for m in range(7, 13)] + [f"2023-{m:02d}" for m in range(1, 7)]
    assert [window[i][5:] for i in cw.calendar_order(window, 10.0)] == [f"{m:02d}" for m in range(1, 13)]


def test_fill_gaps_is_circular():
    row = np.array([[np.nan, 0.2, np.nan, 0.4, 0.4, 0.4, 0.4, 0.4, 0.4, 0.4, 0.4, 0.6]], dtype="float32")
    filled = cw.fill_gaps(row)
    assert np.isfinite(filled).all()
    assert abs(filled[0, 0] - 0.4) < 1e-6  # between December (0.6) and February (0.2)
    assert abs(filled[0, 2] - 0.3) < 1e-6


def test_features_have_the_documented_columns():
    ndvi = np.array([MAIZE, MAIZE], dtype="float32")
    ndmi = ndvi / 3
    priors = cw.priors_at(np.array([-93.6, -93.6]), np.array([42.0, 42.0]))
    rows = cw.features(ndvi, ndmi, MONTHS, np.array([42.0, 42.0]), priors)
    assert rows.shape == (2, len(cw.FEATURE_NAMES))
    named = dict(zip(cw.FEATURE_NAMES, rows[0]))
    assert named["ndvi_max"] == pytest.approx(0.89) and named["seasons"] == 1 and named["green_months"] == 4
    assert named["prior_maize"] > named["prior_rice"]  # Iowa grows maize, not rice


def test_priors_know_the_world_crop_mix():
    mix = dict(zip(cw.PRIOR_GROUPS, cw.priors_at(np.array([-93.6, 80.9, 1.75]), np.array([42.0, 26.8, 48.25])).T))
    assert mix["maize"][0] > 2 and mix["rice"][1] > 2 and mix["wheat_barley"][2] > 3


def fake_pictures(h=30, w=30, curve=MAIZE, cloudy=()):
    pics = []
    for k, month in enumerate(MONTHS):
        if k in cloudy:
            pics.append(MonthPicture(month, None, None, None))
            continue
        ndvi = np.full((h, w), curve[k], dtype="float32")
        pics.append(MonthPicture(month, f"S2-{month}", date(2023, k + 1, 15), 5.0, ndvi, ndvi / 3, np.ones((h, w), bool), "planetary"))
    return pics, w, h, 10.0, "planetary"


IOWA = [-93.65, 42.0, -93.6, 42.04]  # ~4 km: area mode


def test_classify_box_maps_only_farmland_in_full_hd():
    half = lambda bbox, w, h: np.tile(np.arange(w) < w // 2, (h, 1))  # noqa: E731
    result = cw.classify_box(IOWA, date(2023, 12, 31), half, pictures=fake_pictures())
    assert result["area_mode"] and result["farmland_share"] == 0.5
    assert result["classified_share"] == pytest.approx(0.5, abs=0.02)
    image = Image.open(io.BytesIO(base64.b64decode(result["map_png"])))
    assert image.size[0] == 1920 and image.mode == "RGBA"
    assert np.array(image)[:, -40:, 3].max() == 0  # the non-farmland half stays clear
    assert sum(s["share"] for s in result["shares"]) + result["unsure_share"] == pytest.approx(1.0, abs=0.01)
    assert result["shares"][0]["class"] == "maize"  # a corn-belt maize curve in Iowa
    assert result["centre"]["probabilities"][0]["class"] == "maize"
    assert "Jul 2023" in result["season"]


def test_cloudy_year_gives_no_answer_instead_of_a_guess():
    cloudy = tuple(range(9))  # only 3 clear months
    result = cw.classify_box(IOWA, date(2023, 12, 31), lambda *a: None, pictures=fake_pictures(cloudy=cloudy))
    assert result["shares"] == [] and result["centre"] is None and result["classified_share"] == 0


def test_api_checks_box_and_year():
    api = TestClient(main.app)
    main.app.dependency_overrides[main.current_user] = lambda: {"id": 1, "email": "t@example.com", "role": "user"}
    try:
        big = api.post("/api/crop-map/area", json=dict(west=-94.0, south=42.0, east=-93.4, north=42.6))
        assert big.status_code == 422 and "30 km" in big.text
        future = api.post("/api/crop-map/area", json=dict(west=-93.65, south=42.0, east=-93.6, north=42.04, year=2100))
        assert future.status_code == 422 and "finished year" in future.text
        card = api.get("/api/crop-map/model")
        assert card.status_code == 200 and len(card.json()["per_country"]) >= 5
    finally:
        main.app.dependency_overrides.pop(main.current_user, None)
