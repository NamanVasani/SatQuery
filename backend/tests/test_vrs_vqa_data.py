import sys
from pathlib import Path

import pytest

# The training script needs torchvision (requirements-training.txt), not the app.
pytest.importorskip("torchvision", reason="training extras not installed")

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from train_vrs_vqa import question_text, question_kind, training_rows


def test_training_excludes_evaluation_input_copies_and_other_tasks():
    def row(image, tag):
        return {"image": image, "conversations": [{"from": "human", "value": f"<image>\n[{tag}] How many buildings?. A short answer to the question is"}, {"from": "gpt", "value": " 2 "}]}
    rows=training_rows([row("keep.png","vqa"),row("excluded.png","vqa"),row("caption.png","caption")], {"excluded.png"})
    assert rows==[{"image":"keep.png","question":"How many buildings?","answer":"2"}]
    assert question_kind(rows[0]["question"])=="count"
    assert question_text("Is water present?")=="Is water present?"
