"""Image-conditioned caption hypotheses; class measurements remain separate."""

import hashlib
import json
import re
from functools import lru_cache

import numpy as np
from fastapi import HTTPException

from .vqa import DIRECTORY, METADATA_SHA256 as ENCODER_METADATA_SHA256, image_features

METADATA_SHA256 = "36239cbb8bacd0fdebca0eb1701ca0b2e4378fde3443dd132a763ce2847c98b9"


@lru_cache(maxsize=1)
def model():
    """Load and cache the local ONNX captioning model."""
    import onnxruntime as ort

    try:
        raw = (DIRECTORY / "caption.json").read_bytes()
        if hashlib.sha256(raw).hexdigest() != METADATA_SHA256:
            raise ValueError("Caption metadata hash mismatch")
        metadata = json.loads(raw)
        if metadata["encoder_metadata_sha256"] != ENCODER_METADATA_SHA256:
            raise ValueError("Caption encoder mismatch")
        sessions = []
        for name in ("initial", "step"):
            path = DIRECTORY / f"caption-{name}.onnx"
            if hashlib.sha256(path.read_bytes()).hexdigest() != metadata[f"{name}_sha256"]:
                raise ValueError("Caption model hash mismatch")
            options = ort.SessionOptions()
            options.intra_op_num_threads = 2
            options.inter_op_num_threads = 1
            sessions.append(
                ort.InferenceSession(str(path), sess_options=options, providers=["CPUExecutionProvider"])
            )
        return sessions, metadata
    except Exception as exc:
        raise HTTPException(503, "Caption model is missing or failed its integrity check.") from exc


def predict(features):
    """Generate caption text from image features."""
    sessions, metadata = model()
    visual = sessions[0].run(None, {"features": features})[0]
    hidden = visual[None].copy()
    token = np.full((1, 1), 2, dtype="int64")
    words = []
    for _ in range(metadata["maximum_tokens"]):
        logits, hidden = sessions[1].run(None, {"visual": visual, "tokens": token, "hidden": hidden})
        if not np.isfinite(logits).all() or not np.isfinite(hidden).all():
            raise HTTPException(502, "Invalid caption model output.")
        index = int(logits[0, 0].argmax())
        if index == 3:
            break
        if index > 3:
            words.append(metadata["vocabulary"][index])
        token[0, 0] = index
    if not words:
        raise HTTPException(422, "No supported caption could be generated.")
    return re.sub(r"\s+([.,;:!?])", r"\1", " ".join(words))


def caption_image(data):
    """Describe an uploaded image in one sentence."""
    text = predict(image_features(data))
    # Source/date claims must come from provenance, never the language decoder.
    sentences = re.split(r"(?<=[.!?])\s+", text)
    text = " ".join(
        sentence
        for sentence in sentences
        if not re.search(
            r"\b(google\s*earth|sourced?|captured|acquired|photographed|sentinel|landsat)\b|\b(?:19|20)\d{2}\b",
            sentence,
            re.I,
        )
    )
    if not text:
        raise HTTPException(
            422,
            "The caption contained unsupported source/date claims. Use the measured class description and recorded provenance.",
        )
    _, metadata = model()
    return {
        "caption_hypothesis": text,
        "caption_model_sha256": metadata["checkpoint_sha256"],
        "caption_export_metadata_sha256": METADATA_SHA256,
        "caption_image_sha256": hashlib.sha256(data).hexdigest(),
        "caption_training_source": metadata["source"],
        "caption_output_policy": "Sentences asserting acquisition source/date are suppressed; all remaining descriptions are unverified hypotheses.",
        "caption_limitations": [
            "Experimental image-conditioned VRSBench caption; named objects, counts and spatial relationships are unverified hypotheses, not measured facts.",
            "Trained on high-resolution aerial RGB chips; Sentinel-2 and other sensors can differ substantially. Use the separately measured cover values and provenance.",
            "The model cannot establish location, acquisition date, safety or private-site accuracy from image appearance.",
        ],
    }
