import hashlib
import importlib.util
from pathlib import Path

import numpy as np
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from rasterio.io import MemoryFile
from rasterio.transform import from_bounds

from app import landcover, main


def rgb_tiff(dtype="uint8", count=4, georeferenced=True):
    profile = dict(driver="GTiff", width=2, height=2, count=count, dtype=dtype)
    if georeferenced:
        profile.update(crs="EPSG:4326", transform=from_bounds(72.5, 22.9, 72.7, 23.1, 2, 2))
    values = np.full((count, 2, 2), 180, dtype=dtype)
    if count == 4:
        values[3] = [[255, 255], [0, 0]]
    with MemoryFile() as memory:
        with memory.open(**profile) as dataset:
            dataset.write(values)
        return memory.read()


def test_upload_analysis_preserves_hash_and_excludes_nodata(monkeypatch):
    monkeypatch.setattr(landcover, "predict_labels", lambda rgb: np.full((512, 512), 2, dtype="uint8"))
    main.request_times.clear()
    data = rgb_tiff()
    response = TestClient(main.app).post("/api/uploads/geotiff/analyze", files={"file": ("source.tif", data, "image/tiff")})
    assert response.status_code == 200
    result = response.json()
    assert result["raster"]["filename"] == "source.tif"
    assert result["raster"]["crs"] == "EPSG:4326"
    assert result["scene"] is None
    assert result["source_sha256"] == hashlib.sha256(data).hexdigest()
    assert result["valid_fraction"] == 0.5
    assert result["classes"][2]["fraction"] == 1.0
    assert sum(item["fraction"] for item in result["classes"]) == 1.0
    assert "confidence" not in result
    assert result["model_sha256"] == landcover.MODEL_SHA256
    assert result["mask_png"].startswith("data:image/png;base64,")
    import base64
    for field in ("preview","mask"):
        assert result[field+"_sha256"]==hashlib.sha256(base64.b64decode(result[field+"_png"].split(',',1)[1])).hexdigest()
    assert "derived" in result["preprocessing"]


@pytest.mark.parametrize("options", [{"dtype": "uint16"}, {"count": 1}, {"georeferenced": False}])
def test_rejects_incompatible_upload_before_inference(options, monkeypatch):
    def fail(*args):
        pytest.fail("Invalid upload reached inference")
    monkeypatch.setattr(landcover, "predict_labels", fail)
    main.request_times.clear()
    response = TestClient(main.app).post("/api/uploads/geotiff/analyze", files={"file": ("source.tif", rgb_tiff(**options), "image/tiff")})
    assert response.status_code == 422


def test_missing_and_modified_checkpoints_fail_closed(tmp_path, monkeypatch):
    path = tmp_path / "missing.onnx"
    monkeypatch.setattr(landcover, "MODEL_PATH", path)
    landcover.model_session.cache_clear()
    try:
        with pytest.raises(HTTPException) as missing:
            landcover.model_session()
        assert missing.value.status_code == 503
        path.write_bytes(b"untrusted model")
        with pytest.raises(HTTPException) as modified:
            landcover.model_session()
        assert modified.value.status_code == 503
    finally:
        landcover.model_session.cache_clear()


def test_input_normalization_and_probability_class_mapping(monkeypatch):
    class FakeSession:
        def run(self, outputs, inputs):
            assert inputs["input"].shape == (1, 3, 512, 512)
            assert inputs["input"].dtype == np.float32
            assert float(inputs["input"].max()) == 1.0
            probabilities = np.zeros((1, 5, 512, 512), dtype="float32")
            probabilities[:, 3] = 1
            return [probabilities]
    monkeypatch.setattr(landcover, "model_session", lambda: FakeSession())
    labels = landcover.predict_labels(np.full((3, 512, 512), 255, dtype="uint8"))
    assert np.all(labels == 3)


def test_invalid_model_output_is_rejected(monkeypatch):
    class FakeSession:
        def run(self, outputs, inputs):
            return [np.full((1, 5, 512, 512), np.nan)]
    monkeypatch.setattr(landcover, "model_session", lambda: FakeSession())
    with pytest.raises(HTTPException) as raised:
        landcover.predict_labels(np.zeros((3, 512, 512), dtype="uint8"))
    assert raised.value.status_code == 502


def test_no_valid_pixels_are_rejected():
    with MemoryFile(rgb_tiff()) as memory, memory.open() as source:
        profile = source.profile
        values = source.read()
        values[3] = 0
    with MemoryFile() as memory:
        with memory.open(**profile) as dataset:
            dataset.write(values)
        with pytest.raises(HTTPException) as raised:
            landcover.read_rgb(memory.read())
    assert raised.value.status_code == 422


def test_satellite_analysis_uses_multispectral_and_preserves_scene(monkeypatch):
    from app.models import Scene, ProcessingProvenance
    source = Scene(id="real-source-id", datetime="2025-03-14T00:00:00Z", cloud_cover=4, bbox=[72.5, 22.9, 72.7, 23.1])
    class Client:
        def cached_scene(self, scene_id, *args):
            return source
        async def multispectral_data(self, request, scene):
            assert request.render == "true_color"
            assert request.width == request.height == 1920
            assert scene == source
            return rgb_tiff(), ProcessingProvenance(collection=scene.collection, time_from=scene.datetime, time_to=scene.datetime, mosaicking_order="fixture", sources=[], raster_sha256="a"*64)
    monkeypatch.setattr(main.worldcover, "reference", lambda bbox, size=1920: (None, None))
    monkeypatch.setattr(main, "analyze_multispectral", lambda data, bbox=None, keep_labels=False: {"answer":"fixture", "model":"multispectral", "model_sha256":"a"*64, "model_source":"fixture", "classes":[], "valid_fraction":1, "source_sha256":"a"*64, "preview_png":"fixture", "mask_png":"fixture", "preview_sha256":"a"*64, "mask_sha256":"a"*64, "preprocessing":"fixture", "limitations":[]})
    main.app.dependency_overrides[main.service] = lambda: Client()
    main.request_times.clear()
    try:
        response = TestClient(main.app).post("/api/analysis/landcover", json={
            "west": 72.5, "south": 22.9, "east": 72.7, "north": 23.1,
            "date_from": "2025-01-01", "date_to": "2025-03-31", "render": "ndvi", "width": 1024, "height": 1024,
        })
        assert response.status_code == 200
        assert response.json()["scene"]["id"] == source.id
        assert response.json()["raster"] is None
        # The same scene and box again is answered from the result cache (no second download).
        before = len(main.landcover_results)
        again = TestClient(main.app).post("/api/analysis/landcover", json={
            "west": 72.5, "south": 22.9, "east": 72.7, "north": 23.1,
            "date_from": "2025-01-01", "date_to": "2025-03-31", "render": "ndvi", "width": 1024, "height": 1024,
        })
        assert again.status_code == 200 and again.json() == response.json()
        assert len(main.landcover_results) == before and before >= 1
    finally:
        main.landcover_results.clear()
        main.app.dependency_overrides.pop(main.service, None)


def test_evaluation_metrics_count_false_positive_and_false_negative():
    path = Path(__file__).resolve().parents[2] / "scripts/evaluate_landcover.py"
    spec = importlib.util.spec_from_file_location("evaluate_landcover", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    matrix = module.confusion_matrix(np.array([0, 1, 2, 3, 4]), np.array([0, 0, 2, 3, 4]))
    result = module.metrics(matrix)
    assert result["pixel_accuracy"] == pytest.approx(0.8)
    assert result["mean_iou"] == pytest.approx(0.7)
    assert result["class_iou"]["background"] == 0.5
    assert result["class_iou"]["building"] == 0
    with pytest.raises(ValueError):
        module.confusion_matrix(np.array([-1]), np.array([0]))
