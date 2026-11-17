"""Frozen full LR test baseline; score current RGB QA verbatim, count abstentions.

No test-label training, answer rewriting, class threshold fitting or cherry-picking.
This evaluates the constrained baseline, not a general VQA model.
"""
import hashlib
import json
import sys
import zipfile
from collections import Counter
from pathlib import Path

from fastapi import HTTPException

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from app.landcover import analyze_rgb, MODEL_SHA256
from app.scene_question import answer_scene
from acquire_rsvqa import FILES


def main():
    directory = ROOT / "backend/validation/public-rsvqa-lr"
    output = directory / "frozen-baseline"
    output.mkdir(exist_ok=False)
    for name, expected in FILES.items():
        assert hashlib.md5((directory/name).read_bytes()).hexdigest() == expected
    sha = lambda path: hashlib.sha256(path.read_bytes()).hexdigest()
    protocol = {"model_sha256":MODEL_SHA256, "script_sha256":sha(Path(__file__)),
                "scene_question_sha256":sha(ROOT/"backend/app/scene_question.py"),
                "rgb_pipeline_sha256":sha(ROOT/"backend/app/landcover.py"),
                "split":"All active questions in publisher LR_split_test_questions.json",
                "metric":"Verbatim casefolded/whitespace-trimmed exact-match; unsupported inputs count incorrect in full denominator",
                "test_training":False, "files_md5":FILES}
    (output/"protocol.json").write_text(json.dumps(protocol, indent=2))
    questions = [q for q in json.loads((directory/"LR_split_test_questions.json").read_text())["questions"] if q["active"]]
    classes = {}; predictions = []
    with zipfile.ZipFile(directory/"Images_LR.zip") as archive:
        for q in questions:
            row = {"id":q["id"], "img_id":q["img_id"], "type":q["type"], "prediction":None}
            try:
                answer_scene(q["question"], [])
                image_id = q["img_id"]
                if image_id not in classes:
                    classes[image_id] = analyze_rgb(archive.read(f"Images_LR/{image_id}.tif"))["classes"]
                row["prediction"] = answer_scene(q["question"], classes[image_id])
            except HTTPException as exc:
                row["abstention_status"] = exc.status_code
            predictions.append(row)
    predictions_path = output/"predictions.json"
    predictions_path.write_text(json.dumps(predictions))
    # Open answers only after freezing every prediction to disk.
    answers = {a["id"]:a for a in json.loads((directory/"LR_split_test_answers.json").read_text())["answers"] if a["active"]}
    groups = Counter(); correct = Counter(); abstained = Counter()
    for q, row in zip(questions, predictions, strict=True):
        groups[q["type"]] += 1
        if row["prediction"] is None:
            abstained[q["type"]] += 1
            continue
        references = [str(answers[i]["answer"]).strip().casefold() for i in q["answers_ids"]]
        correct[q["type"]] += row["prediction"].strip().casefold() in references
    report = {"dataset":"RSVQA-LR official test", "total":len(predictions), "exact_match_accuracy":sum(correct.values())/len(predictions),
              "abstentions":sum(abstained.values()), "types":{key:{"total":n,"correct":correct[key],"abstentions":abstained[key]} for key,n in groups.items()},
              "model_sha256":MODEL_SHA256, "predictions_sha256":sha(predictions_path), "images_inferred":len(classes),
              "limitations":["Constrained class-fraction responses do not implement benchmark object counts, comparisons or general VQA. No broad-VQA qualification is claimed.",
                             "Existing aerial RGB model is out of domain for Sentinel-2. This baseline is diagnostic; final test must not be used to tune it."]}
    (output/"results.json").write_text(json.dumps(report, indent=2))
    print(json.dumps(report))


if __name__ == "__main__":
    main()
