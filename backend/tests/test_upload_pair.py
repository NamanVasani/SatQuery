import hashlib

import numpy as np
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from rasterio.io import MemoryFile
from rasterio.transform import from_origin

from app.main import app, request_times
from app.upload_change import analyze_pair


def raster(value, shift=0, transparent=False):
    with MemoryFile() as memory:
        with memory.open(driver="GTiff", width=4, height=4, count=4, dtype="uint8", crs="EPSG:4326", transform=from_origin(70+shift, 23, .001, .001)) as ds:
            values = np.full((4, 4, 4), value, dtype="uint8")
            values[3] = 0 if transparent else 255
            ds.write(values)
        return memory.read()


def test_pair_measures_known_difference_and_preserves_sources():
    before, after = raster(0), raster(255)
    result = analyze_pair(before, after)
    assert result["changed_fraction"] == 1
    assert result["mean_absolute_rgb_difference"] == 1
    assert result["before_sha256"] == hashlib.sha256(before).hexdigest()
    assert result["after_sha256"] == hashlib.sha256(after).hexdigest()
    assert analyze_pair(before, before)["changed_fraction"] == 0


@pytest.mark.parametrize("after", [raster(0, shift=.001), raster(0, transparent=True)])
def test_incompatible_or_empty_pair_fails(after):
    with pytest.raises(HTTPException) as error:
        analyze_pair(raster(0), after)
    assert error.value.status_code == 422


def test_pair_upload_endpoint():
    request_times.clear()
    response = TestClient(app).post("/api/uploads/geotiff/change", files={
        "before": ("before.tif", raster(0), "image/tiff"),
        "after": ("after.tif", raster(255), "image/tiff")})
    assert response.status_code == 200
    assert response.json()["changed_fraction"] == 1


def test_semantic_transitions_use_common_valid_denominator(monkeypatch):
    predictions = iter([np.zeros((512, 512), dtype="uint8"), np.full((512, 512), 3, dtype="uint8")])
    monkeypatch.setattr("app.upload_change.predict_labels", lambda rgb: next(predictions))
    result = analyze_pair(raster(0), raster(255))
    water = result["experimental_class_changes"][3]
    assert water["before_fraction"] == 0 and water["after_fraction"] == 1
    assert water["delta_percentage_points"] == 100
    assert result["class_transition_pixel_counts"][0][3] == 512*512
