import pytest
from fastapi import HTTPException
from app.change_vqa import answer_pair, normalize_question
from rasters import raster


@pytest.mark.parametrize("question",["How many people moved?","Predict flood risk","Has water depth changed?","Did buildings change between 2020 and 2024?"])
def test_change_qa_does_not_invent_unobserved_quantities_or_dates(question):
    with pytest.raises(HTTPException):normalize_question(question)


def test_normal_sentence_plan_and_distinct_model_provenance():
    assert "buildings" in normalize_question("Has built-up area increased?")
    result=answer_pair(raster(40),raster(180),"Have the regions of buildings changed?")
    assert result["change_vqa_model_sha256"]=="14a98213e8c24cd62d0f7b500abbc2877fc079bc6b29e3523a955ea1e0cb8fa3"
    assert result["change_score_kind"]=="uncalibrated model probability"
