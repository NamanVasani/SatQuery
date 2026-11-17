"""Small real-image smoke evaluation; not a Sentinel-2 accuracy benchmark."""
import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from zipfile import ZipFile

import numpy as np
from rasterio.io import MemoryFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.landcover import CLASS_NAMES, MODEL_SHA256, predict_labels, read_rgb
from app.landcover_metrics import summarize_confusion

SAMPLE_URL = "https://huggingface.co/datasets/isaaccorley/landcoverai/resolve/5cdf9299bd6c1232506cf79373df01f6e6596b50/landcoverai100.zip"
SAMPLE_SHA256 = "bfe5bcf501a54cfd8ebf985346da50be5e8b751d3491812cd0c226b5a3abff41"
TEST_SPLIT = Path(__file__).resolve().parents[1] / "backend/validation/landcover-test-split.txt"
TEST_SPLIT_SHA256 = "df381ab217cb7bfd526cca4249bc863cb11d8b99edbe6837b086f513fe9c123f"
TEST_SPLIT_URL = "https://huggingface.co/datasets/dragon7/LandCover.ai/resolve/262c75fbbf77d107f0a8335e9eef1f6234481d08/test.txt"


def confusion_matrix(truth, predicted):
    if truth.shape != predicted.shape or np.any(truth < 0) or np.any(predicted < 0) or np.any(truth > 4) or np.any(predicted > 4):
        raise ValueError("Invalid evaluation labels or image dimensions")
    return np.bincount((truth.astype("int64") * 5 + predicted).ravel(), minlength=25).reshape(5, 5)


def metrics(matrix):
    return summarize_confusion(matrix, CLASS_NAMES)


def evaluate(archive_path: Path):
    if hashlib.sha256(archive_path.read_bytes()).hexdigest() != SAMPLE_SHA256:
        raise ValueError("Evaluation archive failed its pinned SHA-256 check")
    matrix = np.zeros((5, 5), dtype="int64")
    test_split = TEST_SPLIT.read_bytes()
    if hashlib.sha256(test_split).hexdigest() != TEST_SPLIT_SHA256:
        raise ValueError("Official test split failed its pinned SHA-256 check")
    official_test = set(test_split.decode().splitlines())
    with ZipFile(archive_path) as archive:
        ids = archive.read("test.txt").decode().splitlines()
        training = set(archive.read("train.txt").decode().splitlines())
        validation = set(archive.read("val.txt").decode().splitlines())
        if len(ids) != 15 or len(set(ids)) != 15 or not set(ids).issubset(official_test) or set(ids) & (training | validation):
            raise ValueError("Unexpected evaluation split")
        for name in ids:
            image_path, label_path = f"output/{name}.jpg", f"output/{name}_m.png"
            if archive.getinfo(image_path).file_size > 4 * 1024 * 1024 or archive.getinfo(label_path).file_size > 4 * 1024 * 1024:
                raise ValueError("Oversized evaluation image")
            rgb, valid = read_rgb(archive.read(image_path))
            with MemoryFile(archive.read(label_path)) as memory, memory.open() as dataset:
                truth = dataset.read(1)
            predicted = predict_labels(rgb)
            matrix += confusion_matrix(truth[valid], predicted[valid])
    return {"evaluated_at": datetime.now(timezone.utc).isoformat(), "model_sha256": MODEL_SHA256,
            "dataset": "LandCoverAI100", "source": SAMPLE_URL, "archive_sha256": SAMPLE_SHA256,
            "license": "CC BY-NC-SA 4.0", "split": "15 images also in the official test split", "images": len(ids), "image_ids": ids,
            "official_test_split": {"source": TEST_SPLIT_URL, "sha256": TEST_SPLIT_SHA256, "membership_verified": True},
            "metrics": metrics(matrix), "limitations": [
                "This is a 15-image aerial smoke evaluation, not a full benchmark or evidence of Sentinel-2 accuracy.",
                "Checkpoint training membership has not been independently audited; official split membership cannot prove absence of training leakage.",
                "No task confidence is calibrated by this evaluation.",
            ]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--zip", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = evaluate(args.zip)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({"images": report["images"], "metrics": report["metrics"]}, indent=2))
