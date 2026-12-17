"""Train crop-type model v2 and compare it with v1 and the majority baseline on ONE shared held-out set.

usage (from backend/):
  SATQ_BACKEND=$PWD python eval/crop_type/train_v2.py <v1_series_dir> <new_series_dir> <out_dir>

- v1_series_dir: the 16 blocks v1 was trained/tested on (fetch_series.py ... 16).
- new_series_dir: extra AgriFieldNet blocks v1 never saw (fetch_series.py fields_rest.csv ... 30).
Held-out TEST set = v1's own 4 test blocks (same split as train.py, seed 7) + 20% of the new blocks.
v1 never saw any test field, so v1, v2 and the baseline are scored on exactly the same fields.
Model choice uses 5-fold GroupKFold by 20 km block on the training part only.
"Clearly better" = v2 beats v1 on macro F1 with a 95% block-bootstrap interval above zero,
and its accuracy is not lower.
Writes model.txt + model_card.json only when v2 is clearly better (otherwise prints why and exits 3).
Training uses at most 4 CPU threads.
"""

import glob
import hashlib
import json
import os
import sys

import lightgbm as lgb
import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import accuracy_score, confusion_matrix, f1_score, precision_recall_fscore_support
from sklearn.model_selection import GroupKFold, GroupShuffleSplit

sys.path.insert(0, os.environ["SATQ_BACKEND"])
from app import crop_type as ct  # noqa: E402

v1_dir, new_dir, outdir = sys.argv[1], sys.argv[2], sys.argv[3]
classes = list(ct.CLASSES)
K = len(classes)
MIN_TESTED = 10  # fewer held-out fields than this: the class is reported as "not tested enough"


def load(series):
    fields = pd.read_csv(os.path.join(series, "fields_used.csv")).set_index("field_id")
    obs = pd.concat([pd.read_csv(f) for f in glob.glob(os.path.join(series, "obs_*.csv"))])
    rows = []
    for fid, g in obs.groupby("field_id"):
        built = ct.build_features(g.day.values, g[["red", "nir", "swir16"]].values)
        if built is not None:
            rows.append((fid, built[0]))
    ids = np.array([r[0] for r in rows])
    X = np.vstack([r[1] for r in rows])
    meta = fields.loc[ids]
    y = np.array([classes.index(ct.AGRIFIELDNET_MAP[int(v)]) for v in meta.label.values])
    return ids, X, y, meta.blk.values, meta, len(fields) - len(ids)


ids1, X1, y1, g1, m1, drop1 = load(v1_dir)
ids2, X2, y2, g2, m2, drop2 = load(new_dir)
# v1's exact split (train.py: GroupShuffleSplit seed 7 over v1's data)
tr1, te1 = next(GroupShuffleSplit(n_splits=1, test_size=0.2, random_state=7).split(X1, y1, g1))
tr2, te2 = next(GroupShuffleSplit(n_splits=1, test_size=0.2, random_state=7).split(X2, y2, g2))
X = np.vstack([X1, X2])
y = np.concatenate([y1, y2])
groups = np.concatenate([g1, g2])
meta = pd.concat([m1, m2])
tr = np.concatenate([tr1, len(X1) + tr2])
te = np.concatenate([te1, len(X1) + te2])
assert not set(groups[tr]) & set(groups[te]), "block leakage"
assert not set(meta.index[tr]) & set(meta.index[te]), "field leakage"
print("fields", len(X), "train", len(tr), "test", len(te), "test blocks", len(set(groups[te])), flush=True)

LGB_V1 = dict(
    objective="multiclass",
    num_class=K,
    learning_rate=0.05,
    num_leaves=15,
    min_child_samples=10,
    feature_fraction=0.7,
    bagging_fraction=0.8,
    bagging_freq=1,
    lambda_l2=1.0,
    num_threads=4,
    verbose=-1,
    seed=0,
)
LGB_REG = {
    **LGB_V1,
    "learning_rate": 0.03,
    "num_leaves": 7,
    "min_child_samples": 30,
    "feature_fraction": 0.5,
    "lambda_l2": 5.0,
}
CANDIDATES = {
    "lgb_v1_config_sqrt_weights": (LGB_V1, 300, 0.5),
    "lgb_regularised_sqrt_weights": (LGB_REG, 500, 0.5),
    "lgb_regularised_full_weights": (LGB_REG, 500, 1.0),
    "random_forest_balanced": None,
}


def weights(ya, power):
    cnt = np.bincount(ya, minlength=K).astype(float)
    return (len(ya) / (K * np.maximum(cnt, 1)))[ya] ** power


def fit(name, Xa, ya):
    spec = CANDIDATES[name]
    if spec is None:
        model = fit.last_rf = RandomForestClassifier(
            n_estimators=400, min_samples_leaf=2, n_jobs=4, random_state=0, class_weight="balanced"
        ).fit(Xa, ya)
        return lambda Xb: _rf_proba(model, Xb)
    params, rounds, power = spec
    booster = lgb.train(params, lgb.Dataset(Xa, ya, weight=weights(ya, power)), num_boost_round=rounds)
    fit.last_booster = booster
    return booster.predict


def _rf_proba(model, Xb):
    p = np.zeros((len(Xb), K))
    p[:, model.classes_] = model.predict_proba(Xb)
    return p


def scores(yt, yp):
    return {
        "overall_accuracy": round(float(accuracy_score(yt, yp)), 4),
        "macro_f1": round(float(f1_score(yt, yp, average="macro", labels=range(K), zero_division=0)), 4),
    }


def tested_macro_f1(yt, yp, tested):
    return float(f1_score(yt, yp, average="macro", labels=tested, zero_division=0))


cv = {}
for name in CANDIDATES:
    oof = np.zeros(len(tr), int)
    for a, b in GroupKFold(n_splits=5).split(X[tr], y[tr], groups[tr]):
        oof[b] = fit(name, X[tr][a], y[tr][a])(X[tr][b]).argmax(1)
    cv[name] = scores(y[tr], oof)
    print("CV", name, cv[name], flush=True)
best = max(CANDIDATES, key=lambda n: cv[n]["macro_f1"])
print("chosen", best, flush=True)

predict_v2 = fit(best, X[tr], y[tr])
p_v2 = predict_v2(X[te])
yp_v2 = p_v2.argmax(1)
v1_booster, v1_card = ct.load_model()
p_v1 = v1_booster.predict(X[te], num_threads=4)
yp_v1 = p_v1.argmax(1)
majority = int(np.bincount(y[tr]).argmax())
yp_maj = np.full(len(te), majority)
yt = y[te]
support = np.bincount(yt, minlength=K)
tested = [k for k in range(K) if support[k] >= MIN_TESTED]

# block bootstrap of the v2 - v1 difference
rng = np.random.default_rng(0)
blocks = np.array(sorted(set(groups[te])))
by_block = {b: np.where(groups[te] == b)[0] for b in blocks}
d_f1, d_acc, d_tf1 = [], [], []
for _ in range(2000):
    idx = np.concatenate([by_block[b] for b in rng.choice(blocks, len(blocks))])
    d_f1.append(scores(yt[idx], yp_v2[idx])["macro_f1"] - scores(yt[idx], yp_v1[idx])["macro_f1"])
    d_acc.append(accuracy_score(yt[idx], yp_v2[idx]) - accuracy_score(yt[idx], yp_v1[idx]))
    d_tf1.append(tested_macro_f1(yt[idx], yp_v2[idx], tested) - tested_macro_f1(yt[idx], yp_v1[idx], tested))
ci = lambda a: [round(float(np.percentile(a, 2.5)), 4), round(float(np.percentile(a, 97.5)), 4)]  # noqa: E731
bootstrap = {
    "macro_f1_diff_95ci": ci(d_f1),
    "accuracy_diff_95ci": ci(d_acc),
    "tested_macro_f1_diff_95ci": ci(d_tf1),
    "resamples": 2000,
    "unit": "20 km test block",
}


def report(yp):
    pr, rc, f1, sup = precision_recall_fscore_support(yt, yp, labels=range(K), zero_division=0)
    return {
        **scores(yt, yp),
        "macro_f1_tested_classes": round(tested_macro_f1(yt, yp, tested), 4),
        "per_class": {
            c: {
                "precision": round(float(pr[i]), 4),
                "recall": round(float(rc[i]), 4),
                "f1": round(float(f1[i]), 4),
                "support": int(sup[i]),
                "tested": bool(sup[i] >= MIN_TESTED),
            }
            for i, c in enumerate(classes)
        },
    }


rep_v2, rep_v1, rep_maj = report(yp_v2), report(yp_v1), report(yp_maj)
print("MAJ", scores(yt, yp_maj), "V1", scores(yt, yp_v1), "V2", scores(yt, yp_v2), flush=True)
print("bootstrap", bootstrap, flush=True)
print("V1 per class", json.dumps(rep_v1["per_class"]))
print("V2 per class", json.dumps(rep_v2["per_class"]))
cm_v2 = confusion_matrix(yt, yp_v2, labels=range(K)).tolist()
cm_v1 = confusion_matrix(yt, yp_v1, labels=range(K)).tolist()
print("CM v2", cm_v2, "\nCM v1", cm_v1)
os.makedirs(outdir, exist_ok=True)
json.dump(
    {
        "v1": rep_v1,
        "v2": rep_v2,
        "majority": rep_maj,
        "bootstrap": bootstrap,
        "cv": cv,
        "chosen": best,
        "cm_v1": cm_v1,
        "cm_v2": cm_v2,
    },
    open(os.path.join(outdir, "comparison.json"), "w"),
    indent=1,
)

clearly_better = (
    bootstrap["macro_f1_diff_95ci"][0] > 0 and rep_v2["overall_accuracy"] >= rep_v1["overall_accuracy"]
)
if not clearly_better:
    print("v2 NOT clearly better than v1: keeping v1.", flush=True)
    sys.exit(3)

# final v2 model = the chosen model fitted on all training blocks (test blocks excluded)
is_rf = CANDIDATES[best] is None
conf = p_v2.max(1)
calib = []
for lo, hi in [(0, 0.4), (0.4, 0.6), (0.6, 0.8), (0.8, 1.01)]:
    m = (conf >= lo) & (conf < hi)
    if m.sum():
        calib.append(
            {
                "confidence_from": lo,
                "confidence_to": min(hi, 1.0),
                "fields": int(m.sum()),
                "accuracy": round(float((yp_v2[m] == yt[m]).mean()), 4),
            }
        )
ndvi_idx = [i for i, f in enumerate(ct.FEATURE_NAMES) if f.startswith("ndvi_d")]
typical = {
    c: [round(float(v), 4) for v in np.median(X[tr][y[tr] == k][:, ndvi_idx], axis=0)]
    for k, c in enumerate(classes)
}
ex = []
pick = np.random.default_rng(1)
for k, c in enumerate(classes):
    cand = np.where(yt == k)[0]
    if len(cand) == 0 or k not in tested:
        continue
    j = te[pick.choice(cand)]
    ex.append(
        {
            "name": f"{ct.CLASS_LABELS[c].split(' (')[0]} field (test)",
            "lat": round(float(meta.lat.iloc[j]), 5),
            "lon": round(float(meta.lon.iloc[j]), 5),
            "label": c,
            "season_year": 2022,
        }
    )

if is_rf:
    import joblib

    model_path = os.path.join(outdir, "model.joblib")
    joblib.dump(fit.last_rf, model_path, compress=("xz", 9))
    gains = fit.last_rf.feature_importances_
    model_type, model_format = (
        f"Random forest ({best}), {len(fit.last_rf.estimators_)} trees",
        "sklearn_joblib",
    )
else:
    booster = fit.last_booster
    model_path = os.path.join(outdir, "model.txt")
    booster.save_model(model_path)
    gains = booster.feature_importance("gain")
    model_type, model_format = f"LightGBM multiclass ({best}), {booster.num_trees() // K} rounds", "lightgbm"
sha = hashlib.sha256(open(model_path, "rb").read()).hexdigest()
imp = sorted(zip(ct.FEATURE_NAMES, gains), key=lambda t: -t[1])[:15]
counts = {c: int((y == k).sum()) for k, c in enumerate(classes)}
card = {
    "name": "SatQuery crop-type classifier (rabi season, India)",
    "version": "2.0.0",
    "model_type": model_type,
    "model_format": model_format,
    "model_file": os.path.basename(model_path),
    "model_sha256": sha,
    "classes": classes,
    "class_labels": ct.CLASS_LABELS,
    "tested_classes": [classes[k] for k in tested],
    "min_test_fields_for_tested": MIN_TESTED,
    "feature_names": ct.FEATURE_NAMES,
    "curve_days": [int(d) for d in ct.GRID],
    "typical_curves": typical,
    "training_data": {
        "labels": "AgriFieldNet Competition Dataset v1.0 (Radiant Earth Foundation & IDinsight, 2022), train split, "
        "field-level ground survey labels",
        "labels_licence": "CC-BY-4.0",
        "labels_doi": "https://doi.org/10.34911/rdnt.wu92p1",
        "label_season": "Rabi 2021-22 (dataset chip imagery matched to Sentinel-2 of 20 March 2022, r=0.996)",
        "imagery": "Sentinel-2 L2A COGs from AWS Open Data (sentinel-cogs) via Element84 Earth Search STAC; "
        "Copernicus Sentinel data terms (free, attribution)",
        "states": "Uttar Pradesh and Bihar (approx., from coordinates)",
        "fields_used": int(len(X)),
        "fields_dropped_cloudy": int(drop1 + drop2),
        "class_counts": counts,
        "sampling": f"the {len(set(groups))} most field-dense 20 km x 20 km map blocks of AgriFieldNet "
        "(v1 used 16)",
    },
    "split": {
        "method": "spatially blocked by 20 km map block. Test = v1's own 4 held-out blocks + 20% of the new blocks "
        "(v1 never saw any of them). Model chosen by 5-fold GroupKFold on the training blocks only.",
        "train_fields": int(len(tr)),
        "test_fields": int(len(te)),
        "test_blocks": int(len(blocks)),
    },
    "metrics": {
        "model": rep_v2,
        "baseline": {"name": f"always '{classes[majority]}' (majority class)", **rep_maj},
        "previous_model": {"name": f"v{v1_card.get('version', '1.0.0')} model (rabi, 16 blocks)", **rep_v1},
        "majority_class": {"name": f"always '{classes[majority]}'", **scores(yt, yp_maj)},
        "v2_minus_v1_bootstrap": bootstrap,
        "cross_validation_train_part": cv,
        "confusion_matrix": {"labels": classes, "rows_true_cols_predicted": cm_v2},
        "confusion_matrix_previous_model": {"labels": classes, "rows_true_cols_predicted": cm_v1},
        "confidence_vs_accuracy": calib,
    },
    "top_features": [{"feature": f, "gain": round(float(g), 4)} for f, g in imp],
    "examples": ex,
    "intended_use": "Teaching / exploration: rough crop type of a field in the rabi season in north and east India.",
    "not_for": "Insurance, subsidy, legal or any per-farmer decision. Kharif crops, cotton, other states and other "
    "years are unvalidated.",
}
json.dump(card, open(os.path.join(outdir, "model_card.json"), "w"), indent=1)
print("WROTE v2", model_path, os.path.getsize(model_path), flush=True)
