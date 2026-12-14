import hashlib
import pytest
from fastapi import HTTPException
from app import vqa
from rasters import raster


@pytest.mark.parametrize("question", ["Is the water safe to drink?", "Is there a person here?", "What colour is the roof?", "What is two plus two?"])
def test_vqa_rejects_untrained_or_unmeasurable_questions(question):
    with pytest.raises(HTTPException):
        vqa.validate_question(question)


def test_learned_answer_has_distinct_model_and_input_provenance():
    data = raster(80)
    result = vqa.answer_image(data, "Is there a water area?")
    assert result["vqa_image_sha256"] == hashlib.sha256(data).hexdigest()
    assert result["score_kind"] == "uncalibrated model probability"
    assert "not a verified physical measurement" in result["answer"]
