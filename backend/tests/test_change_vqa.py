import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from app import main
from app.change_vqa import normalize_question
from test_upload_pair import raster


@pytest.mark.parametrize("question",["How many people moved?","Predict flood risk","Has water depth changed?","Did buildings change between 2020 and 2024?"])
def test_change_qa_does_not_invent_unobserved_quantities_or_dates(question):
    with pytest.raises(HTTPException):normalize_question(question)


def test_normal_sentence_plan_and_distinct_model_provenance():
    assert "buildings" in normalize_question("Has built-up area increased?")
    main.request_times.clear()
    response=TestClient(main.app).post("/api/uploads/geotiff/change",data={"question":"Have the regions of buildings changed?"},
        files={"before":("before.tif",raster(40),"image/tiff"),"after":("after.tif",raster(180),"image/tiff")})
    assert response.status_code==200
    result=response.json()
    assert result["change_vqa_model_sha256"]=="14a98213e8c24cd62d0f7b500abbc2877fc079bc6b29e3523a955ea1e0cb8fa3"
    assert result["change_vqa_model_sha256"]!=result["model_sha256"]
    assert result["changed_fraction"]==1
    assert result["change_score_kind"]=="uncalibrated model probability"


def test_identical_inputs_do_not_create_a_learned_change_claim():
    main.request_times.clear();data=raster(80)
    response=TestClient(main.app).post("/api/uploads/geotiff/change",data={"question":"Have buildings changed?"},
        files={"before":("before.tif",data,"image/tiff"),"after":("after.tif",data,"image/tiff")})
    assert response.status_code==200
    result=response.json()
    assert result["changed_fraction"]==0 and result["change_answer_kind"]=="no_sampled_rgb_difference"
    assert "change_predicted_label" not in result


def test_change_qa_runtime_failure_preserves_measured_difference(monkeypatch):
    def fail(*args):
        raise RuntimeError("private runtime details")
    monkeypatch.setattr(main, "answer_change_pair", fail)
    main.request_times.clear()
    response=TestClient(main.app).post("/api/uploads/geotiff/change",data={"question":"Have buildings changed?"},
        files={"before":("before.tif",raster(40),"image/tiff"),"after":("after.tif",raster(180),"image/tiff")})
    assert response.status_code==200
    result=response.json()
    assert result["changed_fraction"]==1 and result["change_vqa_error"]
    assert "private" not in result["change_vqa_error"]
