import hashlib
import numpy as np
from rasterio.io import MemoryFile

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app import main, vqa
from test_upload_pair import raster


def test_aerial_specialist_is_explicit_and_preserves_rgb_workflow():
    data=raster(80)
    main.request_times.clear()
    client=TestClient(main.app)
    files={"file":("source.tif",data,"image/tiff")}
    response=client.post("/api/uploads/geotiff/question",data={"question":"What color are the buildings?","vqa_profile":"vrsbench"},files=files)
    assert response.status_code==200
    result=response.json()
    assert result["classes"] and result["vqa_profile"]=="vrsbench"
    assert result["vqa_image_sha256"]==hashlib.sha256(data).hexdigest()
    assert result["vqa_model_sha256"]=="a079dff8de8732a5ad0a5ac79ae312b6c8ab5dfc11b39e199d9f734f5e6a6f5d"
    assert result["model_sha256"]!=result["vqa_model_sha256"]
    assert "54.02%" in result["vqa_limitations"][0]
    response=client.post("/api/uploads/geotiff/question",data={"question":"Is there a water area?"},files=files)
    assert response.status_code==200 and response.json()["vqa_profile"]=="rsvqa_lr"
    assert client.post("/api/uploads/geotiff/question",data={"question":"Describe this scene","vqa_profile":"unknown"},files=files).status_code==422


@pytest.mark.parametrize("question",["Is the water safe to drink?","Who is this person?","Predict flood risk."])
def test_aerial_specialist_keeps_safety_and_privacy_boundaries(question):
    with pytest.raises(HTTPException):vqa.validate_question(question,"vrsbench")


def test_aerial_model_hash_is_enforced(monkeypatch,tmp_path):
    vqa.vrs_model.cache_clear()
    monkeypatch.setattr(vqa,"DIRECTORY",tmp_path)
    (tmp_path/"vrs-vqa.json").write_text("{}")
    with pytest.raises(HTTPException,match="503"):vqa.vrs_model()
    vqa.vrs_model.cache_clear()


def test_missing_optional_aerial_head_does_not_hide_valid_classes(monkeypatch):
    def unavailable():raise HTTPException(503,"Aerial head unavailable")
    monkeypatch.setattr(vqa,"vrs_model",unavailable)
    main.request_times.clear()
    response=TestClient(main.app).post("/api/uploads/geotiff/question",data={"question":"What color are the buildings?","vqa_profile":"vrsbench"},
        files={"file":("source.tif",raster(80),"image/tiff")})
    assert response.status_code==200
    assert response.json()["classes"] and response.json()["vqa_error"]=="Aerial head unavailable"


def test_unreferenced_benchmark_tiff_is_question_only_not_geographic_analysis():
    with MemoryFile() as memory:
        with memory.open(driver="GTiff",width=32,height=32,count=3,dtype="uint8") as raster_file:
            raster_file.write(np.full((3,32,32),80,dtype="uint8"))
        data=memory.read()
    main.request_times.clear();client=TestClient(main.app)
    files={"file":("benchmark.tif",data,"image/tiff")}
    result=client.post("/api/uploads/geotiff/question",data={"question":"What color are the buildings?","vqa_profile":"vrsbench"},files=files)
    assert result.status_code==200
    assert result.json()["raster"]["has_georeferencing"] is False
    assert "pixel coordinates" in result.json()["limitations"][-1]
    assert client.post("/api/uploads/geotiff/analyze",files=files).status_code==422
