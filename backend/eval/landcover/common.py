"""Shared helpers: WorldCover -> app classes, metrics."""

import numpy as np

CLASSES = ("other_land", "artificial_surface", "woody_vegetation", "water")
# ESA WorldCover 2021 codes -> the app's four classes (0 = no label).
# 10 tree, 20 shrub, 95 mangrove -> woody; 50 built-up; 80 water;
# 30 grass, 40 crop, 60 bare, 70 snow, 90 wetland, 100 moss -> other land.
WC_TO_CLASS = np.full(256, 255, dtype="uint8")
for code, cls in {10: 2, 20: 2, 95: 2, 50: 1, 80: 3, 30: 0, 40: 0, 60: 0, 70: 0, 90: 0, 100: 0}.items():
    WC_TO_CLASS[code] = cls


def labels_from_wc(wc):
    return WC_TO_CLASS[wc]


def metrics(truth, pred, n=4):
    """Pixel accuracy, per-class precision/recall/IoU and share error from flat arrays."""
    cm = np.bincount(truth.astype(int) * n + pred.astype(int), minlength=n * n).reshape(n, n)
    tp = np.diag(cm).astype(float)
    with np.errstate(divide="ignore", invalid="ignore"):
        precision = tp / cm.sum(0)
        recall = tp / cm.sum(1)
        iou = tp / (cm.sum(0) + cm.sum(1) - tp)
    return {
        "pixels": int(cm.sum()),
        "pixel_accuracy": float(tp.sum() / cm.sum()),
        "precision": dict(zip(CLASSES, np.nan_to_num(precision).round(4).tolist())),
        "recall": dict(zip(CLASSES, np.nan_to_num(recall).round(4).tolist())),
        "iou": dict(zip(CLASSES, np.nan_to_num(iou).round(4).tolist())),
        "true_share": dict(zip(CLASSES, (cm.sum(1) / cm.sum()).round(4).tolist())),
        "pred_share": dict(zip(CLASSES, (cm.sum(0) / cm.sum()).round(4).tolist())),
        "confusion": cm.tolist(),
    }
