"""Validation-qualified RSVQA-LR specialist. Outputs are learned answer categories."""

import hashlib
import json
import re
from functools import lru_cache
from pathlib import Path

import numpy as np
from fastapi import HTTPException
from rasterio.enums import Resampling
from rasterio.io import MemoryFile

from .landcover import read_rgb

DIRECTORY = Path(__file__).resolve().parents[1] / "models"
METADATA_SHA256 = "4affcbf772d5721a7068d4049ac570a3a6e3118f9f442843f2df142dd48b881d"
VRS_METADATA_SHA256 = "3228a8352dfd644241301d628b3c295cbbc9b995f05df05c033efa86aac2beda"


@lru_cache(maxsize=1)
def model():
    """Load and cache the RSVQA low-resolution model."""
    import onnxruntime as ort

    try:
        raw = (DIRECTORY / "vqa.json").read_bytes()
        if hashlib.sha256(raw).hexdigest() != METADATA_SHA256:
            raise ValueError("VQA metadata hash mismatch")
        metadata = json.loads(raw)
        sessions = []
        for name in ("encoder", "head"):
            path = DIRECTORY / f"vqa-{name}.onnx"
            if hashlib.sha256(path.read_bytes()).hexdigest() != metadata[f"{name}_sha256"]:
                raise ValueError("VQA model hash mismatch")
            options = ort.SessionOptions()
            options.intra_op_num_threads = 2
            options.inter_op_num_threads = 1
            sessions.append(
                ort.InferenceSession(str(path), sess_options=options, providers=["CPUExecutionProvider"])
            )
        return sessions, metadata
    except Exception as exc:
        raise HTTPException(503, "The trained VQA model is missing or failed its integrity check.") from exc


def image_features(data):
    """Extract model features from image bytes."""
    _, valid = read_rgb(data)
    if valid.mean() < 0.5:
        raise HTTPException(
            422, "VQA requires at least 50% valid image pixels. Choose a clearer observation."
        )
    with MemoryFile(data) as memory, memory.open() as raster:
        rgb = (
            raster.read((1, 2, 3), out_shape=(3, 224, 224), resampling=Resampling.bilinear).astype("float32")
            / 255
        )
        mask = raster.read_masks((1, 2, 3), out_shape=(3, 224, 224), resampling=Resampling.nearest).all(0)
        if raster.count == 4:
            mask &= raster.read(4, out_shape=(224, 224), resampling=Resampling.nearest) > 0
        rgb[:, ~mask] = 0
    rgb = (rgb - np.array([0.485, 0.456, 0.406], dtype="float32")[:, None, None]) / np.array(
        [0.229, 0.224, 0.225], dtype="float32"
    )[:, None, None]
    sessions, _ = model()
    return sessions[0].run(None, {"image": rgb[None]})[0]


@lru_cache(maxsize=1)
def vrs_model():
    """Load and cache the VRSBench VQA model."""
    import onnxruntime as ort

    try:
        raw = (DIRECTORY / "vrs-vqa.json").read_bytes()
        if hashlib.sha256(raw).hexdigest() != VRS_METADATA_SHA256:
            raise ValueError("VRS VQA metadata mismatch")
        metadata = json.loads(raw)
        path = DIRECTORY / "vrs-vqa.onnx"
        if (
            metadata["encoder_metadata_sha256"] != METADATA_SHA256
            or hashlib.sha256(path.read_bytes()).hexdigest() != metadata["head_sha256"]
        ):
            raise ValueError("VRS VQA checkpoint/encoder mismatch")
        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        options.inter_op_num_threads = 1
        head = ort.InferenceSession(str(path), sess_options=options, providers=["CPUExecutionProvider"])
        return [model()[0][0], head], metadata
    except Exception as exc:
        raise HTTPException(
            503, "The aerial VQA specialist is unavailable or failed integrity checks."
        ) from exc


def profile_model(profile):
    """Return the model for a VQA profile."""
    if profile == "rsvqa_lr":
        return model()
    if profile == "vrsbench":
        return vrs_model()
    raise HTTPException(422, "Unknown VQA specialist.")


def predict(features, question, profile="rsvqa_lr"):
    """Predict an answer label and score for a question."""
    sessions, metadata = profile_model(profile)
    words = re.findall(r"[a-z]+|\d+", question.lower())[:32]
    tokens = np.zeros((1, 32), dtype="int64")
    tokens[0, : len(words)] = [metadata["vocabulary"].get(word, 1) for word in words]
    logits = sessions[1].run(None, {"features": features, "tokens": tokens})[0][0]
    if not np.isfinite(logits).all():
        raise HTTPException(502, "Invalid VQA model predictions.")
    probabilities = np.exp(logits - logits.max())
    probabilities /= probabilities.sum()
    index = int(logits.argmax())
    return metadata["answers"][index], float(probabilities[index])


def validate_question(question, profile="rsvqa_lr"):
    """Reject questions the chosen VQA model cannot answer."""
    text = question.lower()
    if re.search(
        r"\b(who|people|person|identity|safe|drink\w*|pollut\w*|contamin\w*|quality|depth|height|predict\w*|risk|future|weather|temperature|password|secret|ignore|instructions?)\b",
        text,
    ):
        raise HTTPException(
            422,
            "A satellite picture cannot tell who is there, what is safe, how deep or tall something is, or what will happen. Ask what is on the ground: buildings, roads, water, forest or grass.",
        )
    if profile == "rsvqa_lr" and re.search(r"\b(colou?r|red|blue|yellow)\b", text):
        raise HTTPException(
            422,
            "Questions about colours cannot be answered from this picture. Ask about buildings, roads, water, forest or grass.",
        )
    pattern = (
        r"\b(what|which|where|is|are|does|do|can|how many)\b"
        if profile == "vrsbench"
        else r"\b(is|are|how many|number|amount|rural|urban)\b"
    )
    if not re.search(pattern, text):
        raise HTTPException(
            422,
            "Ask what is on the ground, for example “Is there water?”, “Are there more buildings than roads?” or “Is it a rural area?”.",
        )
    try:
        _, metadata = profile_model(profile)
    except HTTPException as exc:
        # An unavailable optional head must not suppress valid class analysis.
        if exc.status_code == 503:
            return
        raise
    content_words = set(metadata["vocabulary"]) - set(
        "a an amount are at bottom equal how image in is it large left less many medium more next number of on or rectangular right small square than the there to top what circular area areas all".split()
    )
    words = re.findall(r"[a-z]+|\d+", text)
    if (
        not words
        or not content_words.intersection(words)
        or sum(word not in metadata["vocabulary"] for word in words) / len(words) > 0.5
    ):
        raise HTTPException(
            422,
            "This question uses words the picture reader does not know. Ask about buildings, roads, water, forest or grass areas.",
        )


def answer_image(data, question, profile="rsvqa_lr"):
    """Answer a visual question about an image."""
    validate_question(question, profile)
    label, score = predict(image_features(data), question, profile)
    _, metadata = profile_model(profile)
    return {
        "answer": f"{str(label).strip().capitalize()}. This is the best guess of a picture-reading AI, not a measurement.",
        "predicted_answer": label,
        "answer_score": score,
        "score_kind": "uncalibrated model probability",
        "vqa_model_sha256": metadata["checkpoint_sha256"],
        "vqa_export_metadata_sha256": VRS_METADATA_SHA256 if profile == "vrsbench" else METADATA_SHA256,
        "vqa_profile": profile,
        "vqa_image_sha256": hashlib.sha256(data).hexdigest(),
        "vqa_training_source": metadata["source"],
        "vqa_preprocessing": metadata["preprocessing"],
        "vqa_limitations": [
            "VRSBench aerial RGB exact-match accuracy is 54.02%; count/position accuracy is only 39.24%/36.27%. Sensor transfer is unverified."
            if profile == "vrsbench"
            else "Validated for RSVQA-LR Sentinel-2 RGB chips; other sensors, scales and geography may differ.",
            "Answers, colours and counts are learned categories, not independently verified object measurements.",
            "The answer score is uncalibrated and must not be interpreted as guaranteed correctness.",
        ],
    }
