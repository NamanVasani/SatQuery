"""Score cells with the exported model.json using only NumPy (no LightGBM needed)."""

import json
import math
from pathlib import Path

import numpy as np


def load_model(path: Path) -> dict:
    return json.loads(Path(path).read_text())


def _tree_value(node: dict, row: np.ndarray) -> float:
    while "leaf_value" not in node:
        x = row[node["split_feature"]]
        if math.isnan(x):
            go_left = (
                node.get("default_left", True)
                if node.get("missing_type") == "NaN"
                else 0.0 <= node["threshold"]
            )
        else:
            go_left = x <= node["threshold"]
        node = node["left_child"] if go_left else node["right_child"]
    return node["leaf_value"]


def raw_probability(model: dict, X: np.ndarray) -> np.ndarray:
    """Uncalibrated probability, identical to LightGBM predict_proba."""
    X = np.asarray(X, dtype="float64")
    out = np.empty(len(X))
    for i, row in enumerate(X):
        score = sum(_tree_value(t["tree_structure"], row) for t in model["trees"])
        out[i] = 1.0 / (1.0 + math.exp(-score))
    return out


def probability(model: dict, X: np.ndarray) -> np.ndarray:
    """Calibrated probability (isotonic table learnt on out-of-fold predictions)."""
    cal = model["calibration"]
    return np.interp(raw_probability(model, X), cal["x"], cal["y"])
