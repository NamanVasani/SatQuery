"""Train VRSBench VQA on deduplicated training inputs; final answers stay closed."""
import hashlib
import json
import re
from pathlib import Path

import numpy as np
import torch
from torch import nn

from train_rsvqa_candidate import Head, words
from train_vrs_caption import development_group

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "backend/validation/public-benchmarks/vrsbench"
OUTPUT = ROOT / "backend/validation/vrs-vqa-candidate-v1"


def question_text(text):
    text = text.replace("<image>", "").replace("[vqa]", "").strip()
    return re.sub(r"\.?\s*A short answer to the question is\s*$", "", text).strip()


def question_kind(text):
    text = text.lower()
    if "how many" in text or "number of" in text:
        return "count"
    if re.search(r"\bcolou?r\b", text):
        return "color"
    if re.search(r"\b(where|position|located|location)\b", text):
        return "position"
    if re.match(r"(?:is|are|does|do|can)\b", text):
        return "presence"
    return "other"


def training_rows(records, excluded):
    rows = []
    for record in records:
        turns = record["conversations"]
        if record["image"] in excluded or "[vqa]" not in turns[0]["value"]:
            continue
        assert turns[0]["from"] == "human" and turns[1]["from"] == "gpt"
        rows.append({"image": record["image"], "question": question_text(turns[0]["value"]),
                     "answer": turns[1]["value"].strip().lower()})
    return rows


def main():
    OUTPUT.mkdir(exist_ok=False)
    torch.manual_seed(20261117)
    np.random.seed(20261117)
    torch.set_num_threads(2)
    protocol = {"seed": 20261117, "epochs": 60, "batch_size": 512, "learning_rate": .001,
                "selection": "Highest internal development exact-match accuracy; source-parent split of official training only",
                "gates": {"accuracy": .5, "minimum_question_kind_accuracy": .2, "shuffled_image_drop": .02},
                "final_vqa_answers_read": False, "metric": "Lowercase trimmed exact match; not the authors' cloud semantic judge",
                "script_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                "limitations": "Shared caption inputs have previously been evaluated, but final VQA references are not read by training. Engineering gates are not official SIH qualification."}
    (OUTPUT / "protocol.json").write_text(json.dumps(protocol, indent=2))
    excluded = set(json.loads((DATA / "training-exclusions.json").read_text())["excluded_training_images"])
    rows = training_rows(json.loads((DATA / "VRSBench_train.json").read_text()), excluded)
    train = [row for row in rows if not development_group(row["image"])]
    val = [row for row in rows if development_group(row["image"])]
    assert {r["image"] for r in train}.isdisjoint(r["image"] for r in val)
    manifest = json.loads((DATA / "features-train.json").read_text())
    records = {r["image"]: r for r in manifest["images"]}
    features = {}
    for name in sorted({r["image"] for r in rows}):
        path = DATA / "features-train" / (name + ".npz")
        assert hashlib.sha256(path.read_bytes()).hexdigest() == records[name]["features_sha256"]
        with np.load(path, allow_pickle=False) as saved:
            features[name] = torch.from_numpy(saved["features"].copy())
    vocabulary = {word: i+2 for i, word in enumerate(sorted({w for r in train for w in words(r["question"])}))}
    answers = sorted({r["answer"] for r in train})
    labels = {answer: i for i, answer in enumerate(answers)}
    def tensors(selected):
        tokens = np.zeros((len(selected), 32), dtype="int64")
        for i, row in enumerate(selected):
            sequence = [vocabulary.get(word, 1) for word in words(row["question"])]
            tokens[i, :len(sequence)] = sequence
        return (torch.stack([features[r["image"]] for r in selected]), torch.from_numpy(tokens),
                torch.tensor([labels.get(r["answer"], -1) for r in selected]))
    tx, tq, ty = tensors(train)
    vx, vq, vy = tensors(val)
    model = Head(len(vocabulary)+2, len(answers))
    optimizer = torch.optim.AdamW(model.parameters(), lr=.001)
    def predict(images):
        with torch.inference_mode():
            return torch.cat([model(images[i:i+512], vq[i:i+512]).argmax(1) for i in range(0, len(val), 512)])
    best = -1
    history = []
    for epoch in range(60):
        model.train()
        order = torch.randperm(len(train))
        for start in range(0, len(train), 512):
            batch = order[start:start+512]
            optimizer.zero_grad()
            loss = nn.functional.cross_entropy(model(tx[batch], tq[batch]), ty[batch])
            loss.backward()
            optimizer.step()
        model.eval()
        accuracy = float((predict(vx) == vy).float().mean())
        history.append({"epoch": epoch+1, "accuracy": accuracy})
        if accuracy > best:
            best = accuracy
            torch.save({"state_dict": model.state_dict(), "vocabulary": vocabulary, "answers": answers}, OUTPUT / "selected.pt")
        if (epoch+1) % 10 == 0:
            print(f"VRS VQA epoch {epoch+1}: development {accuracy:.4f}", flush=True)
    saved = torch.load(OUTPUT / "selected.pt", map_location="cpu", weights_only=True)
    model.load_state_dict(saved["state_dict"])
    model.eval()
    predicted = predict(vx)
    kinds = {}
    for kind in sorted({question_kind(r["question"]) for r in val}):
        mask = torch.tensor([question_kind(r["question"]) == kind for r in val])
        kinds[kind] = {"accuracy": float((predicted[mask] == vy[mask]).float().mean()), "questions": int(mask.sum())}
    shuffled = float((predict(vx[torch.randperm(len(val))]) == vy).float().mean())
    report = {"validation_accuracy": best, "per_kind": kinds, "shuffled_image_accuracy": shuffled,
              "qualified": best >= .5 and min(r["accuracy"] for r in kinds.values()) >= .2 and best-shuffled >= .02,
              "train_questions": len(train), "validation_questions": len(val), "answer_classes": len(answers),
              "checkpoint_sha256": hashlib.sha256((OUTPUT / "selected.pt").read_bytes()).hexdigest(),
              "final_vqa_answers_read": False, "history": history}
    (OUTPUT / "results.json").write_text(json.dumps(report, indent=2))
    print(json.dumps({k: v for k, v in report.items() if k != "history"}), flush=True)


if __name__ == "__main__":
    main()
