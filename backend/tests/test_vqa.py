import hashlib
import numpy as np
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from app import main, vqa
from test_upload_pair import raster


@pytest.mark.parametrize("question", ["Is the water safe to drink?", "Is there a person here?", "What colour is the roof?", "What is two plus two?"])
def test_vqa_rejects_untrained_or_unmeasurable_questions(question):
    with pytest.raises(HTTPException):
        vqa.validate_question(question)


def test_learned_uploaded_answer_has_distinct_model_and_input_provenance():
    main.request_times.clear()
    data = raster(80)
    response = TestClient(main.app).post("/api/uploads/geotiff/question", data={"question":"Is there a water area?"}, files={"file":("source.tif",data,"image/tiff")})
    assert response.status_code == 200
    result = response.json()
    assert result["vqa_image_sha256"] == hashlib.sha256(data).hexdigest()
    assert result["vqa_model_sha256"] != result["model_sha256"]
    assert result["score_kind"] == "uncalibrated model probability"
    assert "not a verified physical measurement" in result["answer"]


def test_vqa_failure_preserves_valid_class_output(monkeypatch):
    def fail(*args):
        raise HTTPException(422,"No suitable VQA pixels")
    monkeypatch.setattr(main,"answer_image",fail)
    main.request_times.clear()
    response = TestClient(main.app).post("/api/uploads/geotiff/question", data={"question":"Is there a water area?"}, files={"file":("source.tif",raster(80),"image/tiff")})
    assert response.status_code == 200
    assert response.json()["classes"]
    assert response.json()["vqa_error"] == "No suitable VQA pixels"
