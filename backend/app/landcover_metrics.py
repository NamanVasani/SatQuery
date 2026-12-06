"""Class-aware segmentation metrics shared by the two offline evaluators."""

import numpy as np


def summarize_confusion(matrix, classes):
    """Compute accuracy and per-class scores from a confusion matrix."""
    matrix = np.asarray(matrix)
    if (
        matrix.shape != (len(classes), len(classes))
        or not np.issubdtype(matrix.dtype, np.number)
        or not np.isfinite(matrix).all()
        or np.any(matrix < 0)
        or np.any(matrix != np.floor(matrix))
        or matrix.sum() <= 0
    ):
        raise ValueError("Expected a nonempty square matrix of finite, nonnegative integer counts")
    support, predicted, correct = matrix.sum(1), matrix.sum(0), matrix.diagonal()
    union = support + predicted - correct
    iou = [float(c / u) if u else None for c, u in zip(correct, union)]
    recall = [float(c / s) if s else None for c, s in zip(correct, support)]
    precision = [float(c / p) if p else None for c, p in zip(correct, predicted)]
    f1 = [float(2 * c / (s + p)) if s + p else None for c, s, p in zip(correct, support, predicted)]
    return {
        "pixels": int(matrix.sum()),
        "pixel_accuracy": float(correct.sum() / matrix.sum()),
        "balanced_accuracy": float(np.mean([r for r in recall if r is not None])),
        "macro_f1": float(np.mean([f for f in f1 if f is not None])),
        "mean_iou": float(np.mean([i for i in iou if i is not None])),
        "class_iou": dict(zip(classes, iou)),
        "class_recall": dict(zip(classes, recall)),
        "class_precision": dict(zip(classes, precision)),
        "class_f1": dict(zip(classes, f1)),
        "class_support": dict(zip(classes, support.astype("int64").tolist())),
        "majority_class": classes[int(support.argmax())],
        "majority_baseline_accuracy": float(support.max() / matrix.sum()),
        "confusion_matrix": matrix.astype("int64").tolist(),
    }
