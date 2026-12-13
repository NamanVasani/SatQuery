"""Crop-type classifier: features, scene choice, caching and API (no network)."""

from datetime import date

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app import crop_type, main


def synthetic_obs(peak_day=100, width=40, n=12):
    days = np.linspace(5, 175, n)
    ndvi = 0.15 + 0.65 * np.exp(-(((days - peak_day) / width) ** 2))
    red = np.full(n, 0.06)
    nir = red * (1 + ndvi) / (1 - ndvi)
    swir = nir * 0.6
    return days, np.column_stack([red, nir, swir]).astype("float32")


def test_season_window_and_latest_season():
    assert crop_type.season_window(2022) == (date(2021, 11, 1), date(2022, 4, 30))
    assert crop_type.latest_complete_season(date(2026, 12, 11)) == 2026
    assert crop_type.latest_complete_season(date(2026, 3, 1)) == 2025


def test_features_recover_phenology_and_shape():
    days, obs = synthetic_obs(peak_day=100)
    vector, info = crop_type.build_features(days, obs)
    assert vector.shape == (len(crop_type.FEATURE_NAMES),)
    assert np.isfinite(vector).all()
    assert info["phenology"]["peak_day"] == 100
    assert info["phenology"]["green_up_day"] < 100 < info["phenology"]["senescence_day"]
    assert info["phenology"]["peak_ndvi"] == pytest.approx(0.8, abs=0.02)


def test_cloudy_dates_are_ignored_and_too_few_dates_give_none():
    days, obs = synthetic_obs()
    obs[::2] = np.nan
    assert crop_type.build_features(days, obs) is not None
    obs[:-3] = np.nan
    assert crop_type.build_features(days, obs) is None


def item(tile, day_iso, cloud, ring=((80, 20), (81, 20), (81, 21), (80, 21), (80, 20))):
    return {
        "id": f"S2A_{tile}_{day_iso.replace('-', '')}_0_L2A",
        "geometry": {"type": "Polygon", "coordinates": [[list(p) for p in ring]]},
        "properties": {
            "datetime": f"{day_iso}T05:00:00Z",
            "eo:cloud_cover": cloud,
            "grid:code": f"MGRS-{tile}",
        },
    }


def test_select_scenes_keeps_one_tile_and_clearest_per_window():
    items = [
        item("44QKE", "2021-11-02", 30),
        item("44QKE", "2021-11-07", 5),
        item("44QKE", "2021-12-20", 10),
        item("44QKF", "2021-11-03", 0),
        item("44QKE", "2022-06-01", 0),
        item("44QKE", "2021-11-12", 1, ring=((90, 20), (91, 20), (91, 21), (90, 21), (90, 20))),
    ]
    chosen = crop_type.select_scenes(items, 80.5, 20.5, 2022)
    assert [c["id"] for c in chosen] == ["S2A_44QKE_20211107_0_L2A", "S2A_44QKE_20211220_0_L2A"]


def test_point_outside_india_and_bad_season_are_rejected():
    with pytest.raises(ValueError):
        crop_type.classify_point(None, 2.35, 48.85, 2022)
    with pytest.raises(ValueError):
        crop_type.classify_point(None, 80.0, 25.0, 2015)


def test_model_card_and_model_load_with_checksum():
    booster, card = crop_type.load_model()
    assert card["classes"] == list(crop_type.CLASSES)
    assert booster.num_feature() == len(crop_type.FEATURE_NAMES)
    days, obs = synthetic_obs()
    vector, _ = crop_type.build_features(days, obs)
    ranked = crop_type.predict_vector(vector)
    assert sum(p for _, p in ranked) == pytest.approx(1.0, abs=1e-4)
    assert ranked[0][1] >= ranked[-1][1]


def test_classify_endpoint_uses_cache_and_returns_probabilities(monkeypatch, tmp_path):
    monkeypatch.setattr(crop_type, "CACHE_DIR", tmp_path)
    crop_type._cache.clear()
    calls = []

    def fake_fetch(client, lon, lat, season_year):
        calls.append((lon, lat))
        days, obs = synthetic_obs()
        return days, obs, [{"id": "x", "date": "2022-01-01", "cloud_cover": 1.0, "clear_at_point": True}]

    monkeypatch.setattr(crop_type, "fetch_series", fake_fetch)
    client = TestClient(main.app)
    body = {"lat": 26.1, "lon": 83.2, "season_year": 2022}
    first = client.post("/api/crop-type/classify", json=body)
    assert first.status_code == 200, first.text
    data = first.json()
    assert data["status"] == "ok" and data["cached"] is False
    assert data["prediction"] in crop_type.CLASSES
    assert len(data["probabilities"]) == len(crop_type.CLASSES)
    assert len(data["ndvi_curve"]) == len(crop_type.GRID)
    second = client.post("/api/crop-type/classify", json=body)
    assert second.json()["cached"] is True and len(calls) == 1
    assert list(tmp_path.glob("crop-*.json"))


def test_classify_endpoint_reports_insufficient_data(monkeypatch, tmp_path):
    monkeypatch.setattr(crop_type, "CACHE_DIR", tmp_path)
    crop_type._cache.clear()
    days, obs = synthetic_obs()
    obs[2:] = np.nan
    monkeypatch.setattr(crop_type, "fetch_series", lambda *a: (days, obs, []))
    response = TestClient(main.app).post(
        "/api/crop-type/classify", json={"lat": 26.0, "lon": 83.0, "season_year": 2022}
    )
    assert response.status_code == 200
    assert response.json()["status"] == "insufficient_data"


def test_classify_endpoint_validates_location():
    response = TestClient(main.app).post(
        "/api/crop-type/classify", json={"lat": 48.8, "lon": 2.3, "season_year": 2022}
    )
    assert response.status_code == 422


def test_model_endpoint_exposes_metrics_and_curves():
    response = TestClient(main.app).get("/api/crop-type/model")
    assert response.status_code == 200
    card = response.json()
    assert set(card["typical_curves"]) == set(crop_type.CLASSES)
    assert 0 < card["metrics"]["model"]["overall_accuracy"] <= 1
    assert "feature_names" not in card


def test_boa_offset_is_not_applied_twice():
    asset = {"raster:bands": [{"scale": 0.0001, "offset": -0.1}]}
    applied = {"assets": {"red": asset}, "properties": {"earthsearch:boa_offset_applied": True}}
    raw = {"assets": {"red": asset}, "properties": {"earthsearch:boa_offset_applied": False}}
    assert crop_type._scale_offset(applied, "red") == (0.0001, 0.0)
    assert crop_type._scale_offset(raw, "red") == (0.0001, -0.1)


def test_tested_classes_follow_the_card():
    assert crop_type.tested_classes({"tested_classes": ["wheat"]}) == {"wheat"}
    card = {"metrics": {"model": {"per_class": {"wheat": {"support": 50}, "rice": {"support": 3}}}}}
    assert crop_type.tested_classes(card) == {"wheat"}


def test_model_card_values_are_honest():
    """The shipped card must compare against the baseline on the same test set and flag untested crops."""
    _, card = crop_type.load_model()
    metrics = card["metrics"]
    per_class = metrics["model"]["per_class"]
    assert set(per_class) == set(crop_type.CLASSES)
    test_fields = sum(m["support"] for m in per_class.values())
    assert test_fields == card["split"]["test_fields"]
    assert metrics["model"]["overall_accuracy"] > metrics["majority_class"]["overall_accuracy"]
    tested = crop_type.tested_classes(card)
    for c, m in per_class.items():
        assert (c in tested) == (m["support"] >= crop_type.MIN_TEST_FIELDS)
    if "previous_model" in metrics:  # v2 only replaces v1 when it is better on the same fields
        assert metrics["model"]["macro_f1"] > metrics["previous_model"]["macro_f1"]
        assert metrics["model"]["overall_accuracy"] >= metrics["previous_model"]["overall_accuracy"]
    assert crop_type.MODEL_PATH.stat().st_size < 30 * 1024 * 1024


def test_classify_flags_untested_classes_and_ignores_old_model_cache(monkeypatch, tmp_path):
    monkeypatch.setattr(crop_type, "CACHE_DIR", tmp_path)
    crop_type._cache.clear()
    days, obs = synthetic_obs()
    calls = []

    def fake_fetch(*a):
        calls.append(1)
        return days, obs, []

    monkeypatch.setattr(crop_type, "fetch_series", fake_fetch)
    _, card = crop_type.load_model()
    key = crop_type._cache_key(83.3, 26.2, 2022)
    crop_type.store(key, {"status": "ok", "model_version": "0.0.1", "prediction": "wheat"})
    data = TestClient(main.app).post(
        "/api/crop-type/classify", json={"lat": 26.2, "lon": 83.3, "season_year": 2022}
    ).json()
    assert calls == [1] and data["model_version"] == card["version"]
    tested = crop_type.tested_classes(card)
    assert data["prediction_tested"] == (data["prediction"] in tested)
    assert all(p["tested"] == (p["class"] in tested) for p in data["probabilities"])


def test_trained_area_flag_for_punjab_and_up():
    from app import crop_type

    assert crop_type.in_trained_area(81.38, 27.89)  # eastern Uttar Pradesh
    assert not crop_type.in_trained_area(75.60, 30.75)  # Punjab
    out = crop_type._with_area({"status": "ok"}, 75.60, 30.75)
    assert out["in_trained_area"] is False and "outside the area" in out["trained_area_note"]
    assert "trained_area_note" not in crop_type._with_area({"status": "ok"}, 81.38, 27.89)
