"""Deep final test (Dec 2026): result texts people read must be plain words, without index names or
contradictory numbers."""

import numpy as np

from app.crop_type import NO_CROP_PEAK_NDVI, no_crop_result
from app.optical_questions import measure_bands
from tests.test_questions import ALL, bands


def test_leaf_moisture_region_label_has_no_index_threshold():
    stats, _ = measure_bands("leaf_moisture", bands(ALL, 100), np.ones((1, 500), dtype=bool))
    assert stats.region_label == "Vegetated part of the area"
    assert "NDVI" not in stats.region_label


def test_open_water_note_is_plain_english():
    snow = {b: np.full((1, 10), v, dtype="float32") for b, v in zip(("B02", "B03", "B04", "B08", "B11"), (0.5, 0.5, 0.45, 0.4, 0.05))}
    water = bands(["water"] * 10)
    mixed = {b: np.concatenate([water[b], snow[b]], axis=1) for b in water}
    _, answer = measure_bands("open_water", mixed, np.ones((1, 20), dtype=bool))
    note = answer.split("Another", 1)[1]
    assert "MNDWI" not in note and "near-infrared" not in note
    assert "looks a bit like water" in answer


def test_no_crop_message_never_shows_peak_equal_to_limit():
    out = no_crop_result({}, NO_CROP_PEAK_NDVI - 0.001)
    assert f"highest greenness {NO_CROP_PEAK_NDVI:.2f}" not in out["message"]
    assert "NDVI" not in out["message"]


def test_cached_no_crop_answer_gets_current_wording(monkeypatch):
    from app import crop_type

    old = {"status": "not_vegetated", "peak_ndvi": 0.249,
           "message": "highest greenness NDVI 0.25; a growing crop reaches at least 0.25"}
    monkeypatch.setattr(crop_type, "cached", lambda key: dict(old))
    monkeypatch.setattr(crop_type, "load_model", lambda: (None, {"version": "x"}))
    out = crop_type.classify_point(None, 83.37, 26.75, 2025)
    assert "NDVI" not in out["message"] and out["cached"] is True
