import importlib.util
from pathlib import Path
import pytest

spec=importlib.util.spec_from_file_location("vrs_features",Path(__file__).resolve().parents[2]/"scripts/prepare_vrs_features.py")
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)


def test_caption_loader_excludes_other_task_answers():
    rows=[{"image":"a.png","conversations":[{"from":"human","value":"<image> [caption] Describe"},{"from":"gpt","value":"A forest."}]},
          {"image":"a.png","conversations":[{"from":"human","value":"[vqa] Is water present?"},{"from":"gpt","value":"yes"}]}]
    assert module.captions(rows)=={"a.png":["A forest."]}


def test_ambiguous_image_names_fail_instead_of_choosing_a_source():
    class Archive:
        def namelist(self):return ["one/a.png","two/a.png"]
    with pytest.raises(ValueError,match="Ambiguous"):
        module.image_members(Archive())
