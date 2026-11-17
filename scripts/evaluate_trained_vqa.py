"""One frozen full RSVQA-LR test evaluation of the validation-selected candidate."""
import hashlib
import json
import sys
import zipfile
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"backend"))
from app.vqa import image_features, predict, model, METADATA_SHA256
from app.vqa_labels import answer_category
from acquire_rsvqa import FILES


def main():
    directory = ROOT/"backend/validation/public-rsvqa-lr"
    output = directory/"trained-v2-final"
    output.mkdir(exist_ok=False)
    for name, checksum in FILES.items():
        assert hashlib.md5((directory/name).read_bytes()).hexdigest() == checksum
    development = json.loads((ROOT/"backend/validation/rsvqa-candidate-v2/results.json").read_text())
    assert development["qualified"] and not development["final_test_opened_by_training"]
    _, metadata = model()
    protocol = {"model_metadata_sha256":METADATA_SHA256,"checkpoint_sha256":metadata["checkpoint_sha256"],
                "script_sha256":hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                "metric":"RSVQA-LR answer-category accuracy with authors' numeric count bins",
                "gate":{"overall_accuracy":.7,"minimum_type_accuracy":.5},
                "prior_exposure":"Earlier constrained baseline test opened; this candidate used train/validation only; no test-based tuning permitted after this evaluation"}
    (output/"protocol.json").write_text(json.dumps(protocol,indent=2))
    questions = [q for q in json.loads((directory/"LR_split_test_questions.json").read_text())["questions"] if q["active"]]
    features = {}; predictions = []
    with zipfile.ZipFile(directory/"Images_LR.zip") as archive:
        for q in questions:
            image_id = q["img_id"]
            if image_id not in features:
                features[image_id] = image_features(archive.read(f"Images_LR/{image_id}.tif"))
            label, score = predict(features[image_id],q["question"])
            predictions.append({"id":q["id"],"image_id":image_id,"type":q["type"],"answer":label,"uncalibrated_score":score})
    path = output/"predictions.json"; path.write_text(json.dumps(predictions))
    # Freeze all predictions before opening the final reference answers.
    answers = {a["id"]:answer_category(a["answer"]) for a in json.loads((directory/"LR_split_test_answers.json").read_text())["answers"] if a["active"]}
    counts = Counter(); correct = Counter()
    for q,p in zip(questions,predictions,strict=True):
        counts[q["type"]] += 1
        correct[q["type"]] += p["answer"] in [answers[i] for i in q["answers_ids"]]
    types = {key:{"total":n,"correct":correct[key],"accuracy":correct[key]/n} for key,n in counts.items()}
    accuracy = sum(correct.values())/len(predictions)
    report = {"accuracy":accuracy,"total":len(predictions),"images":len(features),"per_type":types,
              "qualified":accuracy>=.7 and min(row["accuracy"] for row in types.values())>=.5,
              "checkpoint_sha256":metadata["checkpoint_sha256"],"predictions_sha256":hashlib.sha256(path.read_bytes()).hexdigest(),
              "limitations":["RSVQA-LR test only; no VRSBench, CDVQA, private ISRO or cross-sensor qualification.",
                              "Model categories are not directly observed object counts. Probabilities are uncalibrated."]}
    (output/"results.json").write_text(json.dumps(report,indent=2))
    print(json.dumps(report))


if __name__ == "__main__":
    main()
