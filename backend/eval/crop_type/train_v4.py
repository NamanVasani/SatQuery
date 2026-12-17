"""Crop-type model v4 = v3 inputs + Sentinel-1 radar (VV, VH) season curves. Compared with the live v2.

usage (from backend/):
  SATQ_BACKEND=$PWD python eval/crop_type/train_v4.py <v1_series_dir> <new_series_dir> <s1_dir> <out_dir>

<s1_dir> comes from fetch_s1.py. Same data and the SAME held-out test fields as train_v2.py / train_v3.py
(spatial 20 km blocks, GroupShuffleSplit seed 7). Fields without radar get NaN radar features.
"Clearly better" = the 95% block-bootstrap interval of (v4 - v2) macro F1 is above zero AND the
accuracy interval is above zero too. Writes comparison.json always; model files only then (else exit 3).
"""

import glob
import hashlib
import json
import os
import sys

import joblib
import lightgbm as lgb
import numpy as np
import pandas as pd
from sklearn.ensemble import ExtraTreesClassifier, RandomForestClassifier
from sklearn.metrics import accuracy_score, confusion_matrix, f1_score, precision_recall_fscore_support
from sklearn.model_selection import GroupKFold, GroupShuffleSplit

sys.path.insert(0, os.environ["SATQ_BACKEND"])
from app import crop_type as ct  # noqa: E402

v1_dir, new_dir, s1_dir, outdir = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]
classes = list(ct.CLASSES)
K = len(classes)
MIN_TESTED = 10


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
    return X, y, meta.blk.values, meta


X1, y1, g1, m1 = load(v1_dir)
X2, y2, g2, m2 = load(new_dir)
tr1, te1 = next(GroupShuffleSplit(n_splits=1, test_size=0.2, random_state=7).split(X1, y1, g1))
tr2, te2 = next(GroupShuffleSplit(n_splits=1, test_size=0.2, random_state=7).split(X2, y2, g2))
X = np.vstack([X1, X2])
y = np.concatenate([y1, y2])
groups = np.concatenate([g1, g2])
meta = pd.concat([m1, m2])
tr = np.concatenate([tr1, len(X1) + tr2])
te = np.concatenate([te1, len(X1) + te2])
assert not set(groups[tr]) & set(groups[te]), "block leakage"
S1_GRID = np.arange(0, 181, 30)


def s1_features(ids):
    """Radar curves per field: VV, VH, VH-VV (dB) on a 30-day grid + season mean/std/min/max + day of VH peak."""
    obs = pd.concat([pd.read_csv(f) for f in glob.glob(os.path.join(s1_dir, "s1_*.csv"))]).dropna()
    groups_ = {fid: g.sort_values("day") for fid, g in obs.groupby("field_id")}
    rows = []
    width = 3 * len(S1_GRID) + 12 + 1
    for fid in ids:
        g = groups_.get(fid)
        if g is None or len(g) < 4:
            rows.append(np.full(width, np.nan))
            continue
        d = g.day.values.astype(float)
        series = [g.vv_db.values, g.vh_db.values, g.vh_db.values - g.vv_db.values]
        feats = []
        for v in series:
            feats += list(np.interp(S1_GRID, d, v))
        for v in series:
            feats += [v.mean(), v.std(), v.min(), v.max()]
        feats.append(d[int(np.argmax(series[1]))])
        rows.append(np.array(feats, float))
    return np.vstack(rows)


S1_NAMES = (
    [f"{b}_d{int(x):03d}" for b in ("vv", "vh", "vh_minus_vv") for x in S1_GRID]
    + [f"{b}_{s}" for b in ("vv", "vh", "vh_minus_vv") for s in ("mean", "std", "min", "max")]
    + ["vh_peak_day"]
)
S1 = s1_features(meta.index.values)
print("fields with radar", int(np.isfinite(S1[:, 0]).sum()), "of", len(S1), flush=True)
XV3 = ct.v3_features(X, meta.lon.values, meta.lat.values)
XV = np.hstack([XV3, S1])
print("fields", len(X), "train", len(tr), "test", len(te), flush=True)

LGB = dict(
    objective="multiclass",
    num_class=K,
    learning_rate=0.03,
    num_leaves=15,
    min_child_samples=20,
    feature_fraction=0.5,
    bagging_fraction=0.8,
    bagging_freq=1,
    lambda_l2=5.0,
    num_threads=4,
    verbose=-1,
    seed=0,
)


class _Lgb:
    def __init__(self, booster):
        self.booster, self.classes_ = booster, np.arange(K)

    def predict_proba(self, Xb):
        return self.booster.predict(Xb)


def _w(ya):
    c = np.bincount(ya, minlength=K).astype(float)
    return ((len(ya) / (K * np.maximum(c, 1)))[ya]) ** 0.5


CANDIDATES = {
    "random_forest_balanced": lambda Xa, ya: RandomForestClassifier(
        n_estimators=400, min_samples_leaf=2, n_jobs=4, random_state=0, class_weight="balanced"
    ).fit(Xa, ya),
    "extra_trees_balanced": lambda Xa, ya: ExtraTreesClassifier(
        n_estimators=600, min_samples_leaf=2, n_jobs=4, random_state=0, class_weight="balanced"
    ).fit(Xa, ya),
    "lightgbm_sqrt_weights": lambda Xa, ya: _Lgb(lgb.train(LGB, lgb.Dataset(Xa, ya, weight=_w(ya)), 400)),
}


def proba(model, Xb):
    p = np.zeros((len(Xb), K))
    p[:, model.classes_] = model.predict_proba(Xb)
    return p


def scores(yt, yp):
    return {
        "overall_accuracy": round(float(accuracy_score(yt, yp)), 4),
        "macro_f1": round(float(f1_score(yt, yp, average="macro", labels=range(K), zero_division=0)), 4),
    }


cv = {}
for name, make in CANDIDATES.items():
    oof = np.zeros(len(tr), int)
    for a, b in GroupKFold(n_splits=5).split(XV[tr], y[tr], groups[tr]):
        oof[b] = proba(make(XV[tr][a], y[tr][a]), XV[tr][b]).argmax(1)
    cv[name] = scores(y[tr], oof)
    print("CV", name, cv[name], flush=True)
best = max(cv, key=lambda n: cv[n]["macro_f1"])
print("chosen", best, flush=True)
model = CANDIDATES[best](XV[tr], y[tr])
p3 = proba(model, XV[te])
yp3 = p3.argmax(1)
v2_model, v2_card = ct.load_model()
yp2 = v2_model.predict(X[te]).argmax(1)
majority = int(np.bincount(y[tr]).argmax())
yt = y[te]
ypm = np.full(len(te), majority)
support = np.bincount(yt, minlength=K)
tested = [k for k in range(K) if support[k] >= MIN_TESTED]

rng = np.random.default_rng(0)
blocks = np.array(sorted(set(groups[te])))
by_block = {b: np.where(groups[te] == b)[0] for b in blocks}
d_f1, d_acc = [], []
for _ in range(2000):
    idx = np.concatenate([by_block[b] for b in rng.choice(blocks, len(blocks))])
    d_f1.append(scores(yt[idx], yp3[idx])["macro_f1"] - scores(yt[idx], yp2[idx])["macro_f1"])
    d_acc.append(accuracy_score(yt[idx], yp3[idx]) - accuracy_score(yt[idx], yp2[idx]))
ci = lambda a: [round(float(np.percentile(a, 2.5)), 4), round(float(np.percentile(a, 97.5)), 4)]  # noqa: E731
bootstrap = {
    "macro_f1_diff_95ci": ci(d_f1),
    "accuracy_diff_95ci": ci(d_acc),
    "resamples": 2000,
    "unit": "20 km test block",
}


def report(yp):
    pr, rc, f1, sup = precision_recall_fscore_support(yt, yp, labels=range(K), zero_division=0)
    return {
        **scores(yt, yp),
        "macro_f1_tested_classes": round(
            float(f1_score(yt, yp, average="macro", labels=tested, zero_division=0)), 4
        ),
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


rep3, rep2, repm = report(yp3), report(yp2), report(ypm)
print("MAJ", scores(yt, ypm), "V2", scores(yt, yp2), "V4", scores(yt, yp3), flush=True)
print("bootstrap", bootstrap, flush=True)
os.makedirs(outdir, exist_ok=True)
json.dump(
    {
        "v2": rep2,
        "v4_radar": rep3,
        "fields_with_radar": int(np.isfinite(S1[:, 0]).sum()),
        "majority": repm,
        "bootstrap": bootstrap,
        "cv": cv,
        "chosen": best,
    },
    open(os.path.join(outdir, "comparison.json"), "w"),
    indent=1,
)
if not (bootstrap["macro_f1_diff_95ci"][0] > 0 and bootstrap["accuracy_diff_95ci"][0] > 0):
    print("v4 NOT clearly better than v2: keeping v2.", flush=True)
    sys.exit(3)

conf = p3.max(1)
calib = []
for lo, hi in [(0, 0.4), (0.4, 0.6), (0.6, 0.8), (0.8, 1.01)]:
    m = (conf >= lo) & (conf < hi)
    if m.sum():
        calib.append(
            {
                "confidence_from": lo,
                "confidence_to": min(hi, 1.0),
                "fields": int(m.sum()),
                "accuracy": round(float((yp3[m] == yt[m]).mean()), 4),
            }
        )
if isinstance(model, _Lgb):
    model = model.booster
    path, fmt = os.path.join(outdir, "model.txt"), "lightgbm"
    model.save_model(path)
    gains = model.feature_importance("gain")
else:
    model.n_jobs = 1
    path, fmt = os.path.join(outdir, "model.joblib"), "sklearn_joblib"
    joblib.dump(model, path, compress=("xz", 9))
    gains = model.feature_importances_
names = ct.FEATURE_NAMES + ct.V3_EXTRA_NAMES + S1_NAMES
card = dict(v2_card)
card.update(
    {
        "version": "4.0.0",
        "feature_set": "v4_radar",
        "model_type": f"{best} ({'LightGBM' if fmt == 'lightgbm' else 'scikit-learn'})",
        "model_format": fmt,
        "model_file": os.path.basename(path),
        "model_sha256": hashlib.sha256(open(path, "rb").read()).hexdigest(),
        "feature_names": names,
        "tested_classes": [classes[k] for k in tested],
        "metrics": {
            "model": rep3,
            "baseline": {"name": f"always '{classes[majority]}' (majority class)", **repm},
            "previous_model": {"name": "v2 model (random forest, base features)", **rep2},
            "v4_minus_v2_bootstrap": bootstrap,
            "cross_validation_train_part": cv,
            "confusion_matrix": {
                "labels": classes,
                "rows_true_cols_predicted": confusion_matrix(yt, yp3, labels=range(K)).tolist(),
            },
            "confusion_matrix_previous_model": {
                "labels": classes,
                "rows_true_cols_predicted": confusion_matrix(yt, yp2, labels=range(K)).tolist(),
            },
            "confidence_vs_accuracy": calib,
        },
        "top_features": [
            {"feature": f, "gain": round(float(g), 4)}
            for f, g in sorted(zip(names, gains), key=lambda t: -t[1])[:15]
        ],
    }
)
card["split"] = {**card.get("split", {}), "train_fields": int(len(tr)), "test_fields": int(len(te))}
json.dump(card, open(os.path.join(outdir, "model_card.json"), "w"), indent=1)
print("WROTE v4", path, os.path.getsize(path), flush=True)
