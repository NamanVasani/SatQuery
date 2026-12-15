"""Train the worldwide flood-risk model and measure it on held-out regions.

    FLOOD_DATA_DIR=/scratch python -m ml.flood_global.train

* Training: the TRAIN regions only. 5-fold cross-validation with whole 0.5-degree blocks per fold
  gives out-of-fold probabilities; isotonic calibration is fitted on those, and the reliability per
  level (what share of cells really flooded) comes from them too.
* Leave-one-region-out inside TRAIN: how well it carries to a region it has not seen.
* TEST regions are scored once with the final model, never used for any choice.
Writes backend/models/flood_global/{model.txt, calibration.json, metrics.json}.
"""

import json
import os
from pathlib import Path

import lightgbm as lgb
import numpy as np
from sklearn.isotonic import IsotonicRegression
from sklearn.metrics import average_precision_score, roc_auc_score

from app.flood_risk_levels import LEVELS, level_index

from .regions import TEST, TRAIN

DATA = Path(os.environ.get("FLOOD_DATA_DIR", "flood-data")).resolve()
OUT = Path(__file__).resolve().parents[2] / "models" / "flood_global"
PARAMS = dict(objective="binary", learning_rate=0.05, num_leaves=63, min_child_samples=200, feature_fraction=0.8,
              bagging_fraction=0.8, bagging_freq=1, lambda_l2=1.0, verbose=-1, seed=42, num_threads=4)
ROUNDS = 400
BLOCK = 0.5


def load(region):
    z = np.load(DATA / f"{region}.npz")
    valid = z["valid"]
    rr, cc = np.nonzero(valid)
    t = z["transform"]
    lon, lat = t[2] + (cc + 0.5) * t[0], t[5] + (rr + 0.5) * t[4]
    bx, by = np.floor(lon / BLOCK).astype(int), np.floor(lat / BLOCK).astype(int)
    blocks = np.array([f"{region}:{a}:{b}" for a, b in zip(bx, by)])
    return z["X"][:, rr, cc].T, z["label"][rr, cc].astype(int), blocks, list(z["features"]), len(z["events"])


def scores(y, p):
    out = {"cells": int(len(y)), "flooded_share": round(float(y.mean()), 4)}
    if 0 < y.sum() < len(y):
        out["roc_auc"] = round(float(roc_auc_score(y, p)), 4)
        out["pr_auc"] = round(float(average_precision_score(y, p)), 4)
    idx = level_index(p)
    for i, lv in enumerate(LEVELS):
        m = idx == i
        out[f"{lv['id']}_share"] = round(float(m.mean()), 4)
        out[f"{lv['id']}_flooded"] = round(float(y[m].mean()), 4) if m.any() else None
    for name, lo in (("high_or_above", 3), ("very_high", 4)):
        m = idx >= lo
        out[f"precision_{name}"] = round(float(y[m].mean()), 4) if m.any() else None
        out[f"recall_{name}"] = round(float(m[y == 1].mean()), 4) if y.any() else None
    return out


def fit(X, y):
    return lgb.train(PARAMS, lgb.Dataset(X, y), ROUNDS)


def main():
    data = {r: load(r) for r in TRAIN}
    features = data[next(iter(TRAIN))][3]
    X = np.concatenate([d[0] for d in data.values()])
    y = np.concatenate([d[1] for d in data.values()])
    blocks = np.concatenate([d[2] for d in data.values()])
    region_of = np.concatenate([[r] * len(d[1]) for r, d in data.items()])
    rng = np.random.default_rng(42)
    uniq = np.unique(blocks)
    fold_of = dict(zip(uniq, rng.permutation(len(uniq)) % 5))
    folds = np.array([fold_of[b] for b in blocks])
    oof = np.zeros(len(y))
    for f in range(5):
        tr, te = folds != f, folds == f
        oof[te] = fit(X[tr], y[tr]).predict(X[te])
        print("fold", f, flush=True)
    iso = IsotonicRegression(out_of_bounds="clip", y_min=0, y_max=1).fit(oof, y)
    cal = iso.predict(oof)
    hand_i = features.index("hand_mean_m")
    metrics = {
        "label": "Global Flood Database v1.4 (MODIS, 2000-2018): a ~1 km cell counts as flooded when >= 10% of it "
                 "was flood water in at least one event; mostly-permanent-water cells dropped",
        "features": features,
        "train_feature_median": [round(float(v), 4) for v in np.nanmedian(X, axis=0)],
        "train_regions": {r: {"name": TRAIN[r][0], "bbox": TRAIN[r][1], "events": data[r][4]} for r in TRAIN},
        "cross_validated": scores(y, cal),
        "cross_validated_per_region": {r: scores(y[region_of == r], cal[region_of == r]) for r in TRAIN},
        "baseline_hand_cv_roc_auc": round(float(roc_auc_score(y, -np.nan_to_num(X[:, hand_i], nan=999))), 4),
    }
    loro = {}
    for r in TRAIN:
        tr, te = region_of != r, region_of == r
        if 0 < y[te].sum() < te.sum():
            loro[r] = scores(y[te], iso.predict(fit(X[tr], y[tr]).predict(X[te])))
            print("left out", r, loro[r].get("roc_auc"), flush=True)
    metrics["leave_one_region_out"] = loro
    model = fit(X, y)
    test, tp, ty = {}, [], []
    for r in TEST:
        if not (DATA / f"{r}.npz").exists():
            continue
        Xt, yt, _, _, n_ev = load(r)
        p = iso.predict(model.predict(Xt))
        test[r] = {"name": TEST[r][0], "bbox": TEST[r][1], "events": n_ev, **scores(yt, p)}
        test[r]["baseline_hand_roc_auc"] = (round(float(roc_auc_score(yt, -np.nan_to_num(Xt[:, hand_i], nan=999))), 4)
                                            if 0 < yt.sum() < len(yt) else None)
        tp.append(p)
        ty.append(yt)
        print("test", r, test[r].get("roc_auc"), test[r].get("precision_very_high"), flush=True)
    metrics["held_out_test"] = test
    if tp:
        metrics["held_out_test_pooled"] = scores(np.concatenate(ty), np.concatenate(tp))
    OUT.mkdir(parents=True, exist_ok=True)
    model.save_model(str(OUT / "model.txt"))
    xs = np.linspace(0, 1, 201)
    (OUT / "calibration.json").write_text(json.dumps({"x": xs.round(4).tolist(), "y": iso.predict(xs).round(4).tolist()}))
    (OUT / "metrics.json").write_text(json.dumps(metrics, indent=1))
    print(json.dumps(metrics["cross_validated"]), json.dumps(metrics.get("held_out_test_pooled")))


if __name__ == "__main__":
    main()
