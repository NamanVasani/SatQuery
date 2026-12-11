"""Step 3: train and evaluate the flood-risk model, then export the app files.

    FLOOD_DATA_DIR=/some/scratch python -m ml.flood_risk.train

Evaluation is spatially blocked: the map is cut into 0.5-degree blocks (~55 km)
and whole blocks are assigned to one of 5 folds, so a test cell never has a
near-identical neighbour in training. We also test region transfer (train on
three regions, test on the fourth).

Writes to backend/models/flood_risk/:
  model.json    LightGBM trees (final model, all data) + calibration table
  grid.npz      per-cell out-of-fold risk for the app map + coarse SHAP reasons
  metrics.json  every number quoted in MODEL_CARD.md
"""

import json
import os

import lightgbm as lgb
import numpy as np
from sklearn.isotonic import IsotonicRegression
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from .features import add_broad_relief
from .config import (
    BLOCK_DEG,
    CELL_DEG,
    FEATURE_DIR,
    N_FOLDS,
    REGIONS,
    REPO_MODEL_DIR,
    RISK_HIGH,
    RISK_MEDIUM,
    SEED,
)

THREADS = int(os.environ.get("FLOOD_THREADS", "4"))
PARAMS = dict(
    objective="binary",
    learning_rate=0.05,
    num_leaves=31,
    min_child_samples=200,
    subsample=0.8,
    subsample_freq=1,
    colsample_bytree=0.8,
    reg_lambda=1.0,
    n_estimators=300,
    n_jobs=THREADS,
    verbose=-1,
    random_state=SEED,
)
COARSE = 5  # reasons are stored per 5x5 cells (~5.5 km)


def load():
    rows = []
    for rid, region in enumerate(REGIONS):
        z = np.load(FEATURE_DIR / f"{region}.npz")
        X, valid, label = z["X"], z["valid"], z["label"]
        X, names = add_broad_relief(X, list(z["features"]))
        t = z["transform"]
        h, w = valid.shape
        rr, cc = np.nonzero(valid)
        lon = t[2] + (cc + 0.5) * t[0]
        lat = t[5] + (rr + 0.5) * t[4]
        bx = np.floor(lon / BLOCK_DEG).astype(int)
        by = np.floor(lat / BLOCK_DEG).astype(int)
        rows.append(
            dict(
                region=region,
                X=X[:, rr, cc].T,
                y=label[rr, cc].astype(int),
                rr=rr,
                cc=cc,
                block=np.array([f"{region}:{a}:{b}" for a, b in zip(bx, by)]),
                shape=(h, w),
                transform=t,
                flood_events=z["flood_events"],
                features=names,
                n_events=len(z["events"]),
            )
        )
    return rows


def assign_folds(blocks, rng):
    uniq = np.unique(blocks)
    perm = rng.permutation(len(uniq))
    fold_of = {b: int(perm[i] % N_FOLDS) for i, b in enumerate(uniq)}
    return np.array([fold_of[b] for b in blocks])


def scores(y, p, threshold_medium=RISK_MEDIUM, threshold_high=RISK_HIGH):
    out = {"cells": int(len(y)), "flooded_share": float(y.mean())}
    if 0 < y.sum() < len(y):
        out["roc_auc"] = float(roc_auc_score(y, p))
        out["pr_auc"] = float(average_precision_score(y, p))
    out["brier"] = float(brier_score_loss(y, np.clip(p, 0, 1)))
    for name, thr in (("high", threshold_high), ("medium_or_high", threshold_medium)):
        pred = p >= thr
        tp = int((pred & (y == 1)).sum())
        out[f"recall_{name}"] = float(tp / max(y.sum(), 1))
        out[f"precision_{name}"] = float(tp / max(pred.sum(), 1))
        out[f"share_flagged_{name}"] = float(pred.mean())
    return out


def reliability(y, p, bins=10):
    edges = np.linspace(0, 1, bins + 1)
    idx = np.clip(np.digitize(p, edges) - 1, 0, bins - 1)
    out = []
    for b in range(bins):
        m = idx == b
        if m.sum():
            out.append(
                {
                    "bin": f"{edges[b]:.1f}-{edges[b + 1]:.1f}",
                    "cells": int(m.sum()),
                    "mean_predicted": float(p[m].mean()),
                    "observed_flooded": float(y[m].mean()),
                }
            )
    return out


def best_hand_threshold(hand, y):
    """Baseline rule 'flood-prone if HAND < t': pick t that maximises F1 on training data."""
    best = (0, 5.0)
    for t in np.arange(0.5, 30.5, 0.5):
        pred = hand < t
        tp = (pred & (y == 1)).sum()
        f1 = 2 * tp / max(pred.sum() + y.sum(), 1)
        best = max(best, (f1, float(t)))
    return best[1]


def main():
    rng = np.random.default_rng(SEED)
    data = load()
    features = data[0]["features"]
    X = np.concatenate([d["X"] for d in data])
    y = np.concatenate([d["y"] for d in data])
    reg = np.concatenate([[i] * len(d["y"]) for i, d in enumerate(data)])
    blocks = np.concatenate([d["block"] for d in data])
    folds = assign_folds(blocks, rng)
    hand_i = features.index("hand_mean_m")
    print(f"{len(y)} cells, {y.mean():.1%} flooded, {len(np.unique(blocks))} blocks", flush=True)

    oof_raw = np.zeros(len(y))
    oof_lr = np.zeros(len(y))
    oof_rule = np.zeros(len(y), dtype=bool)
    contrib = np.zeros((len(y), len(features) + 1), dtype="float32")
    rule_thresholds = []
    for k in range(N_FOLDS):
        tr, te = folds != k, folds == k
        m = lgb.LGBMClassifier(**PARAMS).fit(X[tr], y[tr])
        oof_raw[te] = m.predict_proba(X[te])[:, 1]
        contrib[te] = m.predict(X[te], pred_contrib=True)
        lr = make_pipeline(StandardScaler(), LogisticRegression(max_iter=500)).fit(
            np.nan_to_num(X[tr]), y[tr]
        )
        oof_lr[te] = lr.predict_proba(np.nan_to_num(X[te]))[:, 1]
        t = best_hand_threshold(X[tr, hand_i], y[tr])
        rule_thresholds.append(t)
        oof_rule[te] = X[te, hand_i] < t
        print(f"fold {k}: test cells {te.sum()}, AUC {roc_auc_score(y[te], oof_raw[te]):.3f}", flush=True)

    # Cross-fitted calibration: each fold is calibrated by an isotonic map learnt on the other folds.
    oof = np.zeros(len(y))
    for k in range(N_FOLDS):
        iso = IsotonicRegression(out_of_bounds="clip", y_min=0, y_max=1).fit(
            oof_raw[folds != k], y[folds != k]
        )
        oof[folds == k] = iso.predict(oof_raw[folds == k])

    hand_score = -np.nan_to_num(X[:, hand_i], nan=999)
    rule_metrics = {
        "rule": f"flood-prone if mean HAND < threshold (threshold picked on training folds: {sorted(set(rule_thresholds))} m)",
        "cells": int(len(y)),
        "roc_auc": float(roc_auc_score(y, hand_score)),
        "pr_auc": float(average_precision_score(y, hand_score)),
        "recall": float((oof_rule & (y == 1)).sum() / y.sum()),
        "precision": float((oof_rule & (y == 1)).sum() / max(oof_rule.sum(), 1)),
        "share_flagged": float(oof_rule.mean()),
    }
    metrics = {
        "split": f"spatial blocks of {BLOCK_DEG} deg, {N_FOLDS} folds, seed {SEED}",
        "cells_total": int(len(y)),
        "flooded_share": float(y.mean()),
        "baseline_hand_rule": rule_metrics,
        "baseline_logistic_regression": scores(y, oof_lr),
        "lightgbm_raw": scores(y, oof_raw),
        "lightgbm_calibrated": scores(y, oof),
        "reliability_raw": reliability(y, oof_raw),
        "reliability_calibrated": reliability(y, oof),
        "per_region": {},
        "region_transfer": {},
    }
    for i, d in enumerate(data):
        m = reg == i
        metrics["per_region"][d["region"]] = {
            "flood_events_used": d["n_events"],
            "lightgbm_calibrated": scores(y[m], oof[m]),
            "baseline_hand_auc": float(roc_auc_score(y[m], hand_score[m]))
            if 0 < y[m].sum() < m.sum()
            else None,
            "baseline_logistic_auc": float(roc_auc_score(y[m], oof_lr[m]))
            if 0 < y[m].sum() < m.sum()
            else None,
        }

    # Region transfer: train on 3 regions, test on the unseen 4th (harder, more honest for new places).
    for i, d in enumerate(data):
        tr, te = reg != i, reg == i
        m = lgb.LGBMClassifier(**PARAMS).fit(X[tr], y[tr])
        p = m.predict_proba(X[te])[:, 1]
        metrics["region_transfer"][d["region"]] = {
            "roc_auc": float(roc_auc_score(y[te], p)),
            "pr_auc": float(average_precision_score(y[te], p)),
            "baseline_hand_auc": float(roc_auc_score(y[te], hand_score[te])),
        }
        print("transfer", d["region"], metrics["region_transfer"][d["region"]], flush=True)

    # Final model on all cells (for re-use), its calibration and global importance.
    final = lgb.LGBMClassifier(**PARAMS).fit(X, y)
    iso = IsotonicRegression(out_of_bounds="clip", y_min=0, y_max=1).fit(oof_raw, y)
    gain = final.booster_.feature_importance("gain")
    metrics["feature_importance_gain_share"] = {
        f: float(g / gain.sum()) for f, g in sorted(zip(features, gain), key=lambda x: -x[1])
    }
    metrics["mean_abs_shap_oof"] = {
        f: float(v) for f, v in sorted(zip(features, np.abs(contrib[:, :-1]).mean(0)), key=lambda x: -x[1])
    }

    REPO_MODEL_DIR.mkdir(parents=True, exist_ok=True)
    sample = np.linspace(0, len(y) - 1, 40).astype(int)
    model = {
        "format": "lightgbm-dump-v1",
        "features": features,
        "params": {k: v for k, v in PARAMS.items() if k not in ("n_jobs", "verbose")},
        "lightgbm_version": lgb.__version__,
        "trees": final.booster_.dump_model()["tree_info"],
        "calibration": {"x": iso.X_thresholds_.tolist(), "y": iso.y_thresholds_.tolist()},
        "check": {"X": X[sample].tolist(), "raw_probability": final.predict_proba(X[sample])[:, 1].tolist()},
    }
    (REPO_MODEL_DIR / "model.json").write_text(json.dumps(model, separators=(",", ":"), allow_nan=True))

    # App grid: out-of-fold calibrated risk (each cell scored by a model that never saw its block).
    grid = {
        "regions": np.array(list(REGIONS)),
        "features": np.array(features),
        "cell_deg": CELL_DEG,
        "coarse": COARSE,
    }
    start = 0
    for d in data:
        n = len(d["y"])
        h, w = d["shape"]
        prob = np.full((h, w), 255, "uint8")  # 255 = no data
        prob[d["rr"], d["cc"]] = np.round(oof[start : start + n] * 250).astype("uint8")
        hc, wc = -(-h // COARSE), -(-w // COARSE)
        csum = np.zeros((len(features), hc, wc), "float64")
        fsum = np.zeros((len(features), hc, wc), "float64")
        cnt = np.zeros((hc, wc), "float64")
        r2, c2 = d["rr"] // COARSE, d["cc"] // COARSE
        np.add.at(cnt, (r2, c2), 1)
        for j in range(len(features)):
            np.add.at(csum[j], (r2, c2), contrib[start : start + n, j])
            np.add.at(fsum[j], (r2, c2), np.nan_to_num(d["X"][:, j]))
        with np.errstate(invalid="ignore", divide="ignore"):
            cmean = (csum / cnt).astype("float16")
            fmean = (fsum / cnt).astype("float16")
        r = d["region"]
        grid[f"{r}_prob"] = prob
        grid[f"{r}_past"] = np.minimum(d["flood_events"], 254).astype("uint8")
        grid[f"{r}_transform"] = d["transform"]
        grid[f"{r}_contrib"] = cmean
        grid[f"{r}_feature_mean"] = fmean
        grid[f"{r}_count"] = cnt.astype("uint16")
        start += n
    np.savez_compressed(REPO_MODEL_DIR / "grid.npz", **grid)
    (REPO_MODEL_DIR / "metrics.json").write_text(json.dumps(metrics, indent=1))
    print(
        json.dumps(
            {
                k: metrics[k]
                for k in ("baseline_hand_rule", "baseline_logistic_regression", "lightgbm_calibrated")
            },
            indent=1,
        )
    )


if __name__ == "__main__":
    main()
