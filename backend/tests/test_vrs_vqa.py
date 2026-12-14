import hashlib

import pytest
from fastapi import HTTPException

from app import vqa
from rasters import raster


def test_aerial_specialist_is_explicit():
    data=raster(80)
    result=vqa.answer_image(data,"What color are the buildings?","vrsbench")
    assert result["vqa_profile"]=="vrsbench"
    assert result["vqa_image_sha256"]==hashlib.sha256(data).hexdigest()
    assert result["vqa_model_sha256"]=="a079dff8de8732a5ad0a5ac79ae312b6c8ab5dfc11b39e199d9f734f5e6a6f5d"
    assert "54.02%" in result["vqa_limitations"][0]
    assert vqa.answer_image(data,"Is there a water area?")["vqa_profile"]=="rsvqa_lr"


@pytest.mark.parametrize("question",["Is the water safe to drink?","Who is this person?","Predict flood risk."])
def test_aerial_specialist_keeps_safety_and_privacy_boundaries(question):
    with pytest.raises(HTTPException):vqa.validate_question(question,"vrsbench")


def test_aerial_model_hash_is_enforced(monkeypatch,tmp_path):
    vqa.vrs_model.cache_clear()
    monkeypatch.setattr(vqa,"DIRECTORY",tmp_path)
    (tmp_path/"vrs-vqa.json").write_text("{}")
    with pytest.raises(HTTPException,match="503"):vqa.vrs_model()
    vqa.vrs_model.cache_clear()
