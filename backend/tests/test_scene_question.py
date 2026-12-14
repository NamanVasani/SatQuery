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
