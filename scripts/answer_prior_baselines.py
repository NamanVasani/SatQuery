"""Blind answer-prior baselines for the two VQA models (no images, no model).

A VQA model is only useful if it beats guessing the most common answer.
This script fits answer priors on the *training* split only and scores
them with the same exact-match rule as the frozen evaluations:

* VRSBench VQA: global majority answer, and majority answer per question
  kind (same keyword heuristic the training script uses).
* CDVQA: majority training answer per official question type.
* RSVQA-LR: majority training answer category per question type, scored
  with the same count bins (app.vqa_labels.answer_category) as the model.

Writes backend/validation/answer-prior-baselines.json.
Needs the public benchmarks from scripts/acquire_public_benchmarks.py and
scripts/acquire_rsvqa.py.
"""
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "backend"))
from train_vrs_vqa import question_kind, question_text  # noqa: E402
from app.vqa_labels import answer_category  # noqa: E402

DATA = ROOT / "backend/validation/public-benchmarks"
RSVQA = ROOT / "backend/validation/public-rsvqa-lr"
OUTPUT = ROOT / "backend/validation/answer-prior-baselines.json"


def norm(text):
    return str(text).strip().lower()


def vrsbench():
    train = json.loads((DATA / "vrsbench/VRSBench_train.json").read_text())
    overall, by_kind = Counter(), defaultdict(Counter)
    for record in train:
        turns = record["conversations"]
        if "[vqa]" not in turns[0]["value"]:
            continue
        answer = norm(turns[1]["value"])
        overall[answer] += 1
        by_kind[question_kind(question_text(turns[0]["value"]))][answer] += 1
    majority = overall.most_common(1)[0][0]
    kind_majority = {kind: counts.most_common(1)[0][0] for kind, counts in by_kind.items()}
    test = json.loads((DATA / "vrsbench/VRSBench_EVAL_vqa.json").read_text())
    hits_global = sum(norm(row["ground_truth"]) == majority for row in test)
    hits_kind = sum(norm(row["ground_truth"]) == kind_majority.get(question_kind(row["question"]), majority)
                    for row in test)
    return {"questions": len(test), "training_answers": sum(overall.values()),
            "global_majority_answer": majority,
            "global_majority_accuracy": hits_global / len(test),
            "per_kind_majority_answers": kind_majority,
            "per_kind_majority_accuracy": hits_kind / len(test)}


def cdvqa_split(name):
    questions = [q for q in json.loads((DATA / f"cdvqa/{name}_questions.json").read_text())["questions"] if q["active"]]
    answers = {a["question_id"]: norm(a["answer"])
               for a in json.loads((DATA / f"cdvqa/{name}_answers.json").read_text())["answers"] if a["active"]}
    return [(q["type"], answers[q["id"]]) for q in questions if q["id"] in answers]


def cdvqa():
    by_type = defaultdict(Counter)
    for kind, answer in cdvqa_split("Train"):
        by_type[kind][answer] += 1
    prior = {kind: counts.most_common(1)[0][0] for kind, counts in by_type.items()}
    report = {"per_type_majority_answers": prior}
    for split in ("Test", "Test2"):
        rows = cdvqa_split(split)
        report[split] = {"questions": len(rows),
                         "per_type_majority_accuracy": sum(prior.get(k) == a for k, a in rows) / len(rows)}
    return report


def rsvqa_split(name):
    questions = [q for q in json.loads((RSVQA / f"LR_split_{name}_questions.json").read_text())["questions"] if q["active"]]
    answers = {a["id"]: answer_category(a["answer"])
               for a in json.loads((RSVQA / f"LR_split_{name}_answers.json").read_text())["answers"] if a["active"]}
    return [(q["type"], [answers[i] for i in q["answers_ids"] if i in answers]) for q in questions]


def rsvqa():
    by_type = defaultdict(Counter)
    for kind, refs in rsvqa_split("train"):
        for answer in refs:
            by_type[kind][answer] += 1
    prior = {kind: counts.most_common(1)[0][0] for kind, counts in by_type.items()}
    rows = rsvqa_split("test")
    return {"per_type_majority_answers": prior, "questions": len(rows),
            "per_type_majority_accuracy": sum(prior.get(k) in refs for k, refs in rows) / len(rows)}


def main():
    report = {"method": "Answer priors fitted on training split only; lowercase trimmed exact match; no images",
              "vrsbench_vqa": vrsbench(), "cdvqa": cdvqa(), "rsvqa_lr": rsvqa()}
    OUTPUT.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
