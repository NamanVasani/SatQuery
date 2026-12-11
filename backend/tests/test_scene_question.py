import pytest
from fastapi import HTTPException
from app.scene_question import answer_scene


@pytest.mark.parametrize("question", ["How much water is here?", "What fraction is built up?", "Describe this scene", "What dominates this image?"])
def test_scene_answers_use_only_measured_classes(question):
    rows = [{"label": "water", "fraction": .7}, {"label": "artificial_surface", "fraction": .3}]
    answer = answer_scene(question, rows)
    assert "70.0%" in answer or "30.0%" in answer
    assert "pixel estimates" in answer


@pytest.mark.parametrize("question", ["How many buildings?", "Is the water safe?", "What colour is the roof?", "Predict flood risk"])
def test_unsupported_visual_inference_fails(question):
    with pytest.raises(HTTPException):
        answer_scene(question, [])


def test_rgb_classes_match_user_terms_without_unrelated_classes():
    answer = answer_scene("What fraction is forest?", [{"label":"woodland", "fraction":.6}, {"label":"building", "fraction":.4}])
    assert "woodland 60.0%" in answer
    assert "building" not in answer


def test_uploaded_scene_question_preserves_source_and_limits(monkeypatch):
    from fastapi.testclient import TestClient
    from app import main, landcover
    from test_upload_pair import raster
    import numpy as np
    monkeypatch.setattr(landcover, "predict_labels", lambda rgb: np.full((512,512), 3, dtype="uint8"))
    main.request_times.clear()
    client = TestClient(main.app)
    files = {"file":("source.tif", raster(20), "image/tiff")}
    response = client.post("/api/uploads/geotiff/question", data={"question":"What fraction is water?"}, files=files)
    assert response.status_code == 200
    result = response.json()
    assert "water 100.0%" in result["answer"].lower()
    assert result["source_sha256"] and result["raster"]["filename"] == "source.tif"
    assert "not supplied" in result["caption"]
    assert client.post("/api/uploads/geotiff/question", data={"question":"Is the water safe?"}, files=files).status_code == 422


def test_unexpected_vqa_failure_preserves_classes(monkeypatch):
    from fastapi.testclient import TestClient
    from app import main, landcover
    from test_upload_pair import raster
    import numpy as np
    monkeypatch.setattr(landcover, "predict_labels", lambda rgb: np.full((512,512), 3, dtype="uint8"))
    def fail(*args):
        raise RuntimeError("private runtime details")
    monkeypatch.setattr(main, "answer_image", fail)
    main.request_times.clear()
    response=TestClient(main.app).post("/api/uploads/geotiff/question", data={"question":"Is there a water area?"},
        files={"file":("source.tif",raster(80),"image/tiff")})
    assert response.status_code==200
    result=response.json()
    assert result["classes"][3]["fraction"]==1 and result["preview_png"]
    assert result["vqa_error"] and "private" not in result["vqa_error"]
