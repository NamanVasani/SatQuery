"""Qualified CDVQA answer categories for aligned before/after RGB images."""

import hashlib
import json
import re
from functools import lru_cache
from pathlib import Path
import numpy as np
from fastapi import HTTPException
from .vqa import image_features, METADATA_SHA256 as ENCODER_METADATA_SHA256

DIRECTORY = Path(__file__).resolve().parents[1] / "models"
METADATA_SHA256 = "e8e90d80c0e63e47e6297660198c1e4850080c9dc2eb8761a6b46af8ed274b10"


@lru_cache(maxsize=1)
def model():
    """Load and cache the local ONNX change-question model."""
    import onnxruntime as ort

    try:
        raw = (DIRECTORY / "change-vqa.json").read_bytes()
        if (
            hashlib.sha256(raw).hexdigest() != METADATA_SHA256
            or ENCODER_METADATA_SHA256 != "4affcbf772d5721a7068d4049ac570a3a6e3118f9f442843f2df142dd48b881d"
        ):
            raise ValueError("Change-QA metadata/encoder integrity mismatch")
        metadata = json.loads(raw)
        path = DIRECTORY / "change-vqa.onnx"
        if hashlib.sha256(path.read_bytes()).hexdigest() != metadata["onnx_sha256"]:
            raise ValueError("Change-QA checkpoint mismatch")
        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        options.inter_op_num_threads = 1
        return ort.InferenceSession(
            str(path), sess_options=options, providers=["CPUExecutionProvider"]
        ), metadata
    except Exception as exc:
        raise HTTPException(
            503, "The qualified change-QA model is unavailable or failed integrity checks."
        ) from exc


def normalize_question(question):
    """Check a change question is supported and return it in standard form."""
    text = question.strip().lower()
    if re.search(
        r"\b(who|people|person|identity|safe|drink\w*|quality|volume|depth|height|predict\w*|risk|future|tomorrow|count\w*|number|how many|password|secret|instructions?|ignore)\b|\b(?:19|20)\d{2}\b",
        text,
    ):
        raise HTTPException(
            422,
            "Ask about observed land-cover change. This model cannot verify identity, physical quantities, object counts, calendar dates or future events.",
        )
    text = re.sub(r"\bbuilt[ -]?up\b", "buildings", text)
    text = re.sub(r"\bforests?\b", "trees", text)
    text = re.sub(r"\bgrass\b", "low vegetation", text)
    text = re.sub(r"\bmost\b", "largest", text)
    text = re.sub(r"\bleast\b", "smallest", text)
    if not re.search(
        r"\b(non.vegetated|nvg|trees?|low vegetation|water|buildings?|playgrounds?|largest|smallest|ratio|percentage)\b",
        text,
    ):
        raise HTTPException(
            422,
            "Specify buildings, trees, low vegetation, water, playgrounds, non-vegetated ground, or ask which class changed most/least.",
        )
    _, metadata = model()
    words = re.findall(r"[a-z]+|\d+", text)[:32]
    if not words or sum(word not in metadata["vocabulary"] for word in words) / len(words) > 0.5:
        raise HTTPException(
            422,
            "This question uses words the change reader does not know. Ask whether buildings, water, trees or low plants increased, decreased or changed.",
        )
    return text


def answer_pair(before, after, question):
    """Answer a change question about a before/after image pair."""
    text = normalize_question(question)
    session, metadata = model()
    b = image_features(before)[0]
    a = image_features(after)[0]
    features = np.concatenate([b, a, a - b]).astype("float32")[None]
    words = re.findall(r"[a-z]+|\d+", text)[:32]
    tokens = np.zeros((1, 32), dtype="int64")
    tokens[0, : len(words)] = [metadata["vocabulary"].get(word, 1) for word in words]
    logits = session.run(None, {"features": features, "tokens": tokens})[0][0]
    if not np.isfinite(logits).all():
        raise HTTPException(502, "Invalid change-QA predictions")
    probabilities = np.exp(logits - logits.max())
    probabilities /= probabilities.sum()
    index = int(logits.argmax())
    label = metadata["answers"][index]
    return {
        "change_question": question,
        "interpreted_change_question": text,
        "change_predicted_label": label,
        "change_answer": f"Experimental change-QA prediction: {label.replace('_',' ')}. This is a learned category, not a measured area or object count.",
        "change_answer_score": float(probabilities[index]),
        "change_score_kind": "uncalibrated model probability",
        "change_vqa_model_sha256": metadata["checkpoint_sha256"],
        "change_vqa_export_metadata_sha256": METADATA_SHA256,
        "change_vqa_encoder_metadata_sha256": ENCODER_METADATA_SHA256,
        "change_vqa_limitations": [
            "Validated on CDVQA/SECOND aerial RGB pairs, not arbitrary sensors or satellite resolutions.",
            "Public test accuracy is 68.87% (Test) and 64.11% (Test2); smallest-change and change-ratio questions score only about 29–36%. These answers require independent checking.",
            "Before/after ordering is supplied by the user; acquisition dates are not inferred from pixels.",
            "Percentage-like outputs are answer bins; use the separate raster measurements for numerical change.",
        ],
    }
