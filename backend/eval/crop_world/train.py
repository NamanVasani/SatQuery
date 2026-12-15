"""Train and test the worldwide crop-type model (see build.py for the data).

Honest test: leave-one-country-out. For each country the model is trained on all OTHER countries and
tested on that country's fields, so every number is for a country the model has never seen. A
"local-mix" baseline (always answer the crop with most hectares nearby in CROPGRIDS) is scored on the same
fields, to show what the satellite curve adds. The shipped model is then trained on every country.

usage (from backend/): python eval/crop_world/train.py <data dir>
Writes models/crop_world/model.txt + model_card.json and eval/crop_world/metrics.json.
"""

from __future__ import annotations

import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from app import crop_world as cw  # noqa: E402

PARAMS = dict(
    objective="multiclass", num_class=len(cw.CLASSES), learning_rate=0.05, num_leaves=31, min_data_in_leaf=20,
    feature_fraction=0.7, bagging_fraction=0.8, bagging_freq=1, lambda_l2=1.0, verbose=-1, num_threads=4, seed=7,
)
ROUNDS = 300
COUNTRY_NAMES = {"USA": "United States", "FRA": "France", "IND": "India", "MLI": "Mali", "TZA": "Tanzania",
                 "KEN": "Kenya", "DEU": "Germany", "BRA": "Brazil"}


def load(data: Path):
    X, y, country, region, box = [], [], [], [], []
    for path in sorted((data / "boxes").glob("*.npz")):
        d = np.load(path, allow_pickle=False)
        if "empty" in d.files:
            continue
        labels = d["label"]
        keep = np.isfinite(d["ndvi"]).sum(axis=1) >= cw.MIN_CLEAR_MONTHS
        if not keep.any():
            continue
        months = [str(m) for m in d["months"]]
        priors = cw.priors_at(d["lon"][keep], d["lat"][keep])
        X.append(cw.features(d["ndvi"][keep], d["ndmi"][keep], months, d["lat"][keep], priors))
        y += [cw.CLASSES.index(str(c)) for c in labels[keep]]
        n = int(keep.sum())
        country += [str(d["country"])] * n
        region += [str(d["region"])] * n
        box += [str(d["box"])] * n
    return np.vstack(X), np.array(y), np.array(country), np.array(region), np.array(box)


def weights(y: np.ndarray, country: np.ndarray) -> np.ndarray:
    """Each country counts the same in training, and inside it each class counts the same."""
    w = np.ones(len(y))
    for c in np.unique(country):
        m = country == c
        counts = Counter(y[m])
        for k, n in counts.items():
            w[m & (y == k)] = 1.0 / (len(counts) * n)
    return w / w.mean()


def train(X, y, w):
    import lightgbm as lgb

    return lgb.train(PARAMS, lgb.Dataset(X, y, weight=w, feature_name=cw.FEATURE_NAMES), ROUNDS)


def baseline(X) -> np.ndarray:
    """Most-grown crop group nearby (CROPGRIDS), ignoring the satellite curve."""
    prior = X[:, [cw.FEATURE_NAMES.index(f"prior_{c}") for c in cw.PRIOR_GROUPS]]
    return np.array([cw.CLASSES.index(list(cw.PRIOR_GROUPS)[i]) for i in prior.argmax(axis=1)])


def scores(y, pred, conf=None):
    out = {"fields": int(len(y)), "accuracy": round(float((y == pred).mean()), 3)}
    f1s = {}
    for k, name in enumerate(cw.CLASSES):
        tp = int(((pred == k) & (y == k)).sum())
        fp = int(((pred == k) & (y != k)).sum())
        fn = int(((pred != k) & (y == k)).sum())
        if tp + fn == 0:
            continue
        p = tp / (tp + fp) if tp + fp else 0.0
        r = tp / (tp + fn)
        f1s[name] = {"f1": round(2 * p * r / (p + r), 3) if p + r else 0.0, "recall": round(r, 3),
                     "precision": round(p, 3), "support": tp + fn}
    out["per_class"] = f1s
    out["macro_f1"] = round(float(np.mean([v["f1"] for v in f1s.values()])), 3) if f1s else 0.0
    if conf is not None:
        sure = conf >= cw.MIN_CONFIDENCE
        out["sure_share"] = round(float(sure.mean()), 3)
        out["accuracy_when_sure"] = round(float((y[sure] == pred[sure]).mean()), 3) if sure.any() else None
    return out


def main() -> None:
    data = Path(sys.argv[1])
    X, y, country, region, box = load(data)
    print("fields", len(y), Counter(country), Counter(cw.CLASSES[k] for k in y))
    per_country, all_y, all_pred, all_conf, all_base = {}, [], [], [], []
    for c in sorted(set(country)):
        test = country == c
        model = train(X[~test], y[~test], weights(y[~test], country[~test]))
        prob = model.predict(X[test])
        pred, conf = prob.argmax(axis=1), prob.max(axis=1)
        base = baseline(X[test])
        per_country[c] = {
            "name": COUNTRY_NAMES.get(c, c),
            "regions": sorted(set(region[test])),
            "model": scores(y[test], pred, conf),
            "local_mix_baseline": scores(y[test], base),
        }
        all_y.append(y[test]); all_pred.append(pred); all_conf.append(conf); all_base.append(base)
        m = per_country[c]["model"]
        print(f"{c}: {m['fields']} fields, accuracy {m['accuracy']}, macro F1 {m['macro_f1']}, "
              f"sure {m.get('sure_share')} -> {m.get('accuracy_when_sure')}; baseline {per_country[c]['local_mix_baseline']['accuracy']}")
    pooled = scores(np.concatenate(all_y), np.concatenate(all_pred), np.concatenate(all_conf))
    pooled_base = scores(np.concatenate(all_y), np.concatenate(all_base))
    # A country-weighted average, so the biggest label set does not decide the headline.
    mean_acc = round(float(np.mean([v["model"]["accuracy"] for v in per_country.values()])), 3)
    print("pooled", pooled["accuracy"], pooled["macro_f1"], "country mean", mean_acc, "baseline", pooled_base["accuracy"])
    # Second test: new places inside countries it has fields from (leave-one-box-out, 5 groups of boxes).
    boxes = np.array(sorted(set(box)))
    rng = np.random.default_rng(7)
    fold_of = dict(zip(boxes, rng.permutation(len(boxes)) % 5))
    folds = np.array([fold_of[b] for b in box])
    pred_b = np.zeros(len(y), dtype=int)
    for f in range(5):
        test = folds == f
        model = train(X[~test], y[~test], weights(y[~test], country[~test]))
        pred_b[test] = model.predict(X[test]).argmax(axis=1)
    for c in per_country:
        m = country == c
        per_country[c]["new_place_same_country"] = scores(y[m], pred_b[m])
        print(c, "new place in known country:", per_country[c]["new_place_same_country"]["accuracy"])
    new_place_mean = round(float(np.mean([v["new_place_same_country"]["accuracy"] for v in per_country.values()])), 3)
    print("new-place mean", new_place_mean)
    tested = [name for name, v in pooled["per_class"].items() if v["support"] >= 30]

    final = train(X, y, weights(y, country))
    out_dir = HERE.parents[1] / "models" / "crop_world"
    out_dir.mkdir(parents=True, exist_ok=True)
    text = final.model_to_string()
    (out_dir / "model.txt").write_text(text)
    card = {
        "name": "SatQuery worldwide crop-type model",
        "version": "1.0.0",
        "model_type": f"LightGBM, {ROUNDS} rounds, {len(cw.FEATURE_NAMES)} features",
        "model_file": "model.txt",
        "model_sha256": hashlib.sha256(text.encode()).hexdigest(),
        "classes": cw.CLASSES,
        "class_labels": cw.LABELS,
        "tested_classes": tested,
        "min_confidence": cw.MIN_CONFIDENCE,
        "training_fields": int(len(y)),
        "training_countries": {c: int((country == c).sum()) for c in sorted(set(country))},
        "test": "leave-one-country-out: every number below is for a country left out of training",
        "per_country": per_country,
        "pooled": pooled,
        "pooled_local_mix_baseline": pooled_base,
        "country_mean_accuracy": mean_acc,
        "new_place_mean_accuracy": new_place_mean,
        "sources": [
            "USDA NASS Cropland Data Layer 2023 (public domain)",
            "France RPG 2023 parcel declarations (IGN, Licence Ouverte 2.0)",
            "AgriFieldNet India 2021-22 (CC BY 4.0)",
            "CropHarvest labels: Mali, Tanzania, Kenya, Germany, Brazil (CC BY-SA 4.0)",
            "CROPGRIDS v1.08 local crop mix (CC BY 4.0)",
            "Sentinel-2 L2A (Copernicus, free) via Planetary Computer / Earth Search",
        ],
    }
    (out_dir / "model_card.json").write_text(json.dumps(card, indent=1))
    (HERE / "metrics.json").write_text(json.dumps({k: v for k, v in card.items() if k not in {"class_labels"}}, indent=1))
    print("saved", out_dir)


if __name__ == "__main__":
    main()
