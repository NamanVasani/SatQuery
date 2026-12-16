"""Worldwide flood-risk API (backend/models/flood_global) - offline: the global map reads are faked."""

import json
from datetime import date

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app import flood_features as F
from app import flood_risk
from app.flood_risk_levels import LEVELS, level_index
from app.main import app

client = TestClient(app)


def fake_inputs(low: bool):
    """A 20 x 20 cell area: low, flat, wet floodplain (low=True) or high dry hills."""
    def build(bbox):
        shape = (20, 20)
        v = {
            "slope_deg": 0.3 if low else 12.0,
            "relief_5km_m": 1.0 if low else 120.0,
            "relief_15km_m": 3.0 if low else 400.0,
            "below_mean_15km_m": -2.0 if low else 150.0,
            "hand_mean_m": 0.8 if low else 90.0,
            "hand_low_share": 1.0 if low else 0.0,
            "drainage_distance_km": 0.2 if low else 8.0,
            "wet_season_rain_mm": 900.0 if low else 150.0,
            "annual_rain_mm": 1500.0 if low else 300.0,
            "cropland_share": 0.7 if low else 0.1,
            "built_share": 0.02,
            "tree_share": 0.1 if low else 0.3,
            "wetland_share": 0.05 if low else 0.0,
        }
        X = np.stack([np.full(shape, v[f], "float32") for f in F.FEATURES])
        land = np.ones(shape, bool)
        land[0, 0] = False  # one sea cell
        return {"X": X, "land": land, "transform": np.array([0.01, 0, bbox[0], 0, -0.01, bbox[3]]), "features": F.FEATURES}

    return build


@pytest.fixture(autouse=True)
def no_cache():
    flood_risk._cached.cache_clear()
    yield
    flood_risk._cached.cache_clear()


def test_floodplain_is_riskier_than_hills_anywhere(monkeypatch):
    monkeypatch.setattr(F, "build", fake_inputs(True))
    plain = client.post("/api/flood-risk/area", json={"bbox": [-91.0, 33.0, -90.8, 33.2]}).json()  # USA
    flood_risk._cached.cache_clear()
    monkeypatch.setattr(F, "build", fake_inputs(False))
    hills = client.post("/api/flood-risk/area", json={"bbox": [7.0, 47.0, 7.2, 47.2]}).json()  # Switzerland
    assert plain["mean_probability"] > hills["mean_probability"]
    assert plain["level"] in {"high", "very_high"} and hills["level"] in {"very_low", "low"}
    assert abs(sum(lv["share"] for lv in plain["levels"]) - 1) < 1e-3
    assert [lv["id"] for lv in plain["levels"]] == [lv["id"] for lv in LEVELS]
    assert plain["cells"] == 399 and plain["meaning"] and "%" in plain["headline"]
    assert 1 <= len(plain["reasons"]) <= 5
    assert not plain["overlay_png"].startswith("data:")  # raw base64, like the radar flood map


def test_bad_boxes_are_refused():
    assert client.post("/api/flood-risk/area", json={"bbox": [94.5, 26.8, 94.0, 27.2]}).status_code == 422
    assert client.post("/api/flood-risk/area", json={"bbox": [88.0, 22.0, 90.0, 23.0]}).status_code == 422  # too big
    assert client.post("/api/flood-risk/area", json={"bbox": [1, 2, 3]}).status_code == 422
    assert client.post("/api/flood-risk/area", json={"bbox": [0, 80, 1, 81]}).status_code == 422  # polar


def test_map_read_failure_is_a_plain_503(monkeypatch):
    def broken(bbox):
        raise OSError("network down")

    monkeypatch.setattr(F, "build", broken)
    r = client.post("/api/flood-risk/area", json={"bbox": [10.0, 10.0, 10.2, 10.2]})
    assert r.status_code == 503 and "try again" in r.json()["detail"]


def test_levels_are_ordered_and_cut_where_documented():
    assert [lv["from"] for lv in LEVELS] == [0.0, 0.1, 0.2, 0.5, 0.8]
    assert level_index([0.0, 0.09, 0.1, 0.49, 0.5, 0.79, 0.8, 1.0]).tolist() == [0, 0, 1, 2, 3, 3, 4, 4]


def test_odd_box_edges_are_snapped_to_whole_cells():
    # A box drawn by a click (e.g. 85.65098 .. 86.14902) once failed with a reshape error.
    assert F.snap([85.65098, 25.37391, 86.14902, 25.82609]) == (85.65, 25.37, 86.15, 25.83)
    assert F.snap([-0.5, -0.25, 0.5, 0.25]) == (-0.5, -0.25, 0.5, 0.25)


def test_model_has_honest_held_out_scores_on_several_continents():
    m = json.loads((flood_risk.MODEL_DIR / "metrics.json").read_text())
    assert m["features"] == F.FEATURES and set(F.FEATURES) <= set(flood_risk.FEATURE_TEXT)
    test = m["held_out_test"]
    assert len(test) >= 4 and not set(test) & set(m["train_regions"])
    assert 0.5 < m["held_out_test_pooled"]["roc_auc"] <= 1


def test_rainy_season_uses_each_places_own_climate():
    bihar = client.get("/api/flood-risk/season", params={"lon": 85.9, "lat": 26.1}).json()
    assert set(bihar["wet_months"]) == {7, 8, 9} and bihar["seasonal"]
    bolivia = client.get("/api/flood-risk/season", params={"lon": -65.0, "lat": -14.0}).json()
    assert set(bolivia["wet_months"]) & {12, 1, 2, 3}
    sahara = client.get("/api/flood-risk/season", params={"lon": 25.0, "lat": 24.0}).json()
    assert not sahara["seasonal"]
    assert client.get("/api/flood-risk/season", params={"lon": -30.0, "lat": 0.0}).status_code == 404  # Atlantic
    assert client.get("/api/flood-risk/season", params={"lon": 200, "lat": 0}).status_code == 422


def test_dry_season_reference_follows_local_climate():
    from app.flood_check import dry_season_window

    assert dry_season_window(date(2026, 8, 20), 26.1, 85.9) == (date(2026, 1, 1), date(2026, 3, 31))  # Bihar
    assert dry_season_window(date(2026, 4, 1), -14.0, -65.0) == (date(2025, 7, 1), date(2025, 9, 30))  # Bolivia
    assert dry_season_window(date(2026, 8, 20), 23.0) == (date(2026, 2, 1), date(2026, 4, 30))  # no longitude: old rule


def test_town_and_forest_note():
    from app.flood_check import hidden_flood_note

    assert hidden_flood_note(None) == "" and hidden_flood_note({"built": 0.05, "trees": 0.1}) == ""
    note = hidden_flood_note({"built": 0.4, "trees": 0.2})
    assert "40% is built-up" in note and "20% is under trees" in note and "missed" in note


def test_reference_fallback_dates_handle_leap_day():
    from app.flood_check import _years_back

    assert _years_back(date(2024, 2, 29), 1) == date(2023, 2, 28)
    assert _years_back(date(2023, 8, 31), 2) == date(2021, 8, 31)


def test_optical_check_ignores_pictures_far_from_the_radar_pass():
    """An optical picture 2 weeks away from the radar pass must not veto the water radar saw on its own date."""
    from datetime import datetime
    from types import SimpleNamespace

    from app import flood_check

    calls = []

    class Client:
        async def search(self, params):
            return [SimpleNamespace(datetime=datetime(2022, 9, 17))]

        async def band_data(self, request, scene):
            calls.append(scene)
            raise AssertionError("must not download a picture 14 days away")

    import asyncio

    got = asyncio.run(flood_check.optical_dry_ground(Client(), [68, 26, 68.1, 26.1], date(2022, 8, 10), date(2022, 9, 18),
                                               date(2022, 9, 3)))
    assert got is None and not calls


def test_overlay_is_full_hd():
    import base64, io
    import numpy as np
    from PIL import Image
    from app.flood_risk import overlay_png

    level = np.zeros((25, 20), int)
    img = Image.open(io.BytesIO(base64.b64decode(overlay_png(level, level >= 0))))
    assert max(img.size) == 1920 and img.size == (1536, 1920)
