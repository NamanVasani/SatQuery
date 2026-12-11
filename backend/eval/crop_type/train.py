"""Train + evaluate the crop-type model with spatially blocked splits.
usage: 03_train.py series_dir out_model_dir
- 20% of 10 km map blocks are a final held-out TEST set (never used for training or tuning).
- 5-fold GroupKFold over the remaining blocks for model selection.
"""

import sys, os, glob, json, hashlib
import numpy as np, pandas as pd
from sklearn.model_selection import GroupKFold, GroupShuffleSplit
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import accuracy_score, f1_score, precision_recall_fscore_support, confusion_matrix
import lightgbm as lgb

sys.path.insert(0, os.environ["SATQ_BACKEND"])
from app import crop_type as ct

series, outdir = sys.argv[1], sys.argv[2]
os.makedirs(outdir, exist_ok=True)
fields = pd.read_csv(os.path.join(series, "fields_used.csv")).set_index("field_id")
obs = pd.concat([pd.read_csv(f) for f in glob.glob(os.path.join(series, "obs_*.csv"))])
print("observations", len(obs), "fields with obs", obs.field_id.nunique())

rows, info = [], {}
for fid, g in obs.groupby("field_id"):
    built = ct.build_features(g.day.values, g[["red", "nir", "swir16"]].values)
    if built is None:
        continue
    rows.append((fid, built[0]))
    info[fid] = built[1]
ids = np.array([r[0] for r in rows])
X = np.vstack([r[1] for r in rows])
meta = fields.loc[ids]
y_name = meta.label.map(ct.AGRIFIELDNET_MAP).values
classes = list(ct.CLASSES)
y = np.array([classes.index(c) for c in y_name])
groups = meta.blk.values


def region(lon, lat):
    if lat < 22.6 and lon > 81.3:
        return "Odisha (approx.)"
    if lon < 78.3:
        return "Rajasthan (approx.)"
    if lon > 83.4 and lat > 24.3:
        return "Bihar (approx.)"
    return "Uttar Pradesh (approx.)"


regions = np.array([region(a, b) for a, b in zip(meta.lon, meta.lat)])
dropped = len(fields) - len(ids)
print("usable fields", len(ids), "dropped (too cloudy / no scene)", dropped)
print(pd.Series(y_name).value_counts().to_dict())

gss = GroupShuffleSplit(n_splits=1, test_size=0.2, random_state=7)
tr, te = next(gss.split(X, y, groups))
print("train", len(tr), "test", len(te), "test blocks", len(set(groups[te])))
simple_idx = [ct.FEATURE_NAMES.index(f) for f in ct.SIMPLE_FEATURES]
ndvi_idx = [i for i, f in enumerate(ct.FEATURE_NAMES) if f.startswith("ndvi_d")]


class CurveRule:
    """Baseline 1: nearest median NDVI curve per crop (no ML)."""

    def fit(self, X, y):
        self.c = np.vstack([np.median(X[y == k][:, ndvi_idx], axis=0) for k in range(len(classes))])
        return self

    def predict(self, X):
        return np.argmin(((X[:, ndvi_idx][:, None, :] - self.c[None]) ** 2).sum(-1), axis=1)


def rf():
    return RandomForestClassifier(
        n_estimators=300, min_samples_leaf=2, n_jobs=4, random_state=0, class_weight="balanced"
    )


LGB_BASE = dict(
    objective="multiclass",
    num_class=len(classes),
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


def lgb_fit(Xa, ya, balanced, rounds=300):
    w = None
    if balanced:
        cnt = np.bincount(ya, minlength=len(classes)).astype(float)
        w = (len(ya) / (len(classes) * np.maximum(cnt, 1)))[ya] ** 0.5
    return lgb.train(LGB_BASE, lgb.Dataset(Xa, ya, weight=w), num_boost_round=rounds)


def scores(yt, yp):
    return {
        "overall_accuracy": round(accuracy_score(yt, yp), 4),
        "macro_f1": round(f1_score(yt, yp, average="macro", labels=range(len(classes)), zero_division=0), 4),
    }


# ---------- model selection: 5-fold blocked CV on the training part
cv = {}
gkf = GroupKFold(n_splits=5)
cands = {"curve_rule": None, "rf_simple": None, "lgb_plain": False, "lgb_balanced": True}
for name in cands:
    oof = np.zeros(len(tr), int)
    for a, b in gkf.split(X[tr], y[tr], groups[tr]):
        Xa, ya, Xb = X[tr][a], y[tr][a], X[tr][b]
        if name == "curve_rule":
            oof[b] = CurveRule().fit(Xa, ya).predict(Xb)
        elif name == "rf_simple":
            oof[b] = rf().fit(Xa[:, simple_idx], ya).predict(Xb[:, simple_idx])
        else:
            oof[b] = lgb_fit(Xa, ya, cands[name]).predict(Xb).argmax(1)
    cv[name] = scores(y[tr], oof)
    print("CV", name, cv[name], flush=True)
best_lgb = max(["lgb_plain", "lgb_balanced"], key=lambda n: cv[n]["macro_f1"])
print("chosen", best_lgb)

# ---------- final fit on train part, evaluate once on held-out test blocks
final = lgb_fit(X[tr], y[tr], cands[best_lgb])
p_test = final.predict(X[te])
yp = p_test.argmax(1)
rule_p = CurveRule().fit(X[tr], y[tr]).predict(X[te])
rf_p = rf().fit(X[tr][:, simple_idx], y[tr]).predict(X[te][:, simple_idx])


def report(yt, yp):
    pr, rc, f1, sup = precision_recall_fscore_support(yt, yp, labels=range(len(classes)), zero_division=0)
    return {
        **scores(yt, yp),
        "per_class": {
            c: {
                "precision": round(float(pr[i]), 4),
                "recall": round(float(rc[i]), 4),
                "f1": round(float(f1[i]), 4),
                "support": int(sup[i]),
            }
            for i, c in enumerate(classes)
        },
    }


model_rep = report(y[te], yp)
cm = confusion_matrix(y[te], yp, labels=range(len(classes))).tolist()
per_region = {}
for r in sorted(set(regions[te])):
    m = regions[te] == r
    per_region[r] = {
        **scores(y[te][m], yp[m]),
        "fields": int(m.sum()),
        "baseline_rf_accuracy": round(accuracy_score(y[te][m], rf_p[m]), 4),
    }
# confidence vs accuracy (is "confidence" meaningful?)
conf = p_test.max(1)
calib = []
for lo, hi in [(0, 0.4), (0.4, 0.6), (0.6, 0.8), (0.8, 1.01)]:
    m = (conf >= lo) & (conf < hi)
    if m.sum():
        calib.append(
            {
                "confidence_from": lo,
                "confidence_to": min(hi, 1.0),
                "fields": int(m.sum()),
                "accuracy": round(float((yp[m] == y[te][m]).mean()), 4),
            }
        )
majority = np.bincount(y[tr]).argmax()

typical = {
    c: [round(float(v), 4) for v in np.median(X[tr][y[tr] == k][:, ndvi_idx], axis=0)]
    for k, c in enumerate(classes)
}
# examples: one correctly and one wrongly predicted test field per class where possible, honestly labelled
ex = []
rng = np.random.default_rng(1)
for k, c in enumerate(classes):
    cand = np.where(y[te] == k)[0]
    if len(cand) == 0:
        continue
    j = te[rng.choice(cand)]
    ex.append(
        {
            "name": f"{ct.CLASS_LABELS[c].split(' (')[0]} field (test)",
            "lat": round(float(meta.lat.iloc[j]), 5),
            "lon": round(float(meta.lon.iloc[j]), 5),
            "label": c,
            "season_year": 2022,
        }
    )

model_path = os.path.join(outdir, "model.txt")
final.save_model(model_path)
sha = hashlib.sha256(open(model_path, "rb").read()).hexdigest()
imp = sorted(zip(ct.FEATURE_NAMES, final.feature_importance("gain")), key=lambda t: -t[1])[:15]
card = {
    "name": "SatQuery crop-type classifier (rabi season, India)",
    "version": "1.0.0",
    "model_type": f"LightGBM multiclass ({best_lgb}), {final.num_trees() // len(classes)} rounds",
    "model_sha256": sha,
    "classes": classes,
    "class_labels": ct.CLASS_LABELS,
    "feature_names": ct.FEATURE_NAMES,
    "curve_days": [int(d) for d in ct.GRID],
    "typical_curves": typical,
    "training_data": {
        "labels": "AgriFieldNet Competition Dataset v1.0 (Radiant Earth Foundation & IDinsight, 2022), train split, field-level ground survey labels",
        "labels_licence": "CC-BY-4.0",
        "labels_doi": "https://doi.org/10.34911/rdnt.wu92p1",
        "label_season": "Rabi 2021-22 (dataset chip imagery matched to Sentinel-2 of 20 March 2022, r=0.996)",
        "imagery": "Sentinel-2 L2A COGs from AWS Open Data (sentinel-cogs) via Element84 Earth Search STAC; Copernicus Sentinel data terms (free, attribution)",
        "states": "Uttar Pradesh, Bihar, Odisha, Rajasthan",
        "fields_labelled": int(len(fields) + 0),
        "fields_used": int(len(ids)),
        "fields_dropped_cloudy": int(dropped),
        "class_counts": {c: int((y == k).sum()) for k, c in enumerate(classes)},
        "sampling": f"the {len(set(groups))} most field-dense 20 km x 20 km map blocks (of 100 with labels), to keep downloads small on a slow link",
    },
    "split": {
        "method": "spatially blocked: 20 km map blocks; 20% of blocks held out as the final test set; 5-fold GroupKFold over the rest for model selection",
        "train_fields": int(len(tr)),
        "test_fields": int(len(te)),
        "test_blocks": int(len(set(groups[te]))),
    },
    "metrics": {
        "model": model_rep,
        "baseline": {"name": "random forest on 7 simple band/NDVI stats", **report(y[te], rf_p)},
        "curve_rule": {"name": "nearest typical NDVI curve (no ML)", **report(y[te], rule_p)},
        "majority_class": {
            "name": f"always '{classes[majority]}'",
            **scores(y[te], np.full(len(te), majority)),
        },
        "cross_validation_train_part": cv,
        "confusion_matrix": {"labels": classes, "rows_true_cols_predicted": cm},
        "per_region": per_region,
        "confidence_vs_accuracy": calib,
    },
    "top_features": [{"feature": f, "gain": round(float(g), 1)} for f, g in imp],
    "examples": ex,
    "intended_use": "Teaching / exploration: rough crop type of a field in the rabi season in north and east India.",
    "not_for": "Insurance, subsidy, legal or any per-farmer decision. Kharif crops, cotton, other states and other years are unvalidated.",
}
json.dump(card, open(os.path.join(outdir, "model_card.json"), "w"), indent=1)
print(json.dumps({k: card["metrics"][k] for k in ["majority_class"]}, indent=0))
print(
    "MODEL",
    model_rep["overall_accuracy"],
    model_rep["macro_f1"],
    "RF",
    card["metrics"]["baseline"]["overall_accuracy"],
    card["metrics"]["baseline"]["macro_f1"],
    "RULE",
    card["metrics"]["curve_rule"]["overall_accuracy"],
    card["metrics"]["curve_rule"]["macro_f1"],
)
print(json.dumps(model_rep["per_class"]), "\n", per_region, "\n", calib, "\n", cm)
print("size", os.path.getsize(model_path))
