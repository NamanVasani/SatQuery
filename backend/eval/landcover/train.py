"""Train the WorldCover-labelled land-cover model and compare it with the old U-Net on held-out places.

Run from backend/:  python -m eval.landcover.train
Writes models/landcover_s2/{model.txt, model_card.json} and eval/landcover/results.json.
Training uses at most 4 CPU cores.
"""

import hashlib
import json
from pathlib import Path

import numpy as np

from app import landcover_s2 as S2
from eval.landcover.common import CLASSES, labels_from_wc, metrics

HERE = Path(__file__).resolve().parent
PLACES = {p["id"]: p for p in json.loads((HERE / "places.json").read_text())}
PER_BOX = 24_000
RNG = np.random.default_rng(7)


def boxes(split):
    for path in sorted((HERE / "cache").glob("*.npz")):
        pid = path.stem.rsplit("-", 1)[0]
        if PLACES[pid]["split"] == split:
            d = np.load(path)
            yield pid, path.stem, d["refl"].astype("float32"), d["clear"], labels_from_wc(d["wc"])


def old_model_predict(refl, clear):
    from app.satellite_model import features, onnx_model

    session, mean, std = onnx_model()
    return session.run(None, {"input": features(refl, clear, mean, std)[None]})[0][0].argmax(0)


def train():
    import lightgbm

    xs, ys = [], []
    for _, _, refl, clear, y in boxes("train"):
        f = S2.feature_stack(refl, clear)
        ok = np.flatnonzero((clear & (y < 4)).ravel())
        pick = RNG.choice(ok, min(PER_BOX, ok.size), replace=False)
        xs.append(f.reshape(f.shape[0], -1)[:, pick].T)
        ys.append(y.ravel()[pick])
    x, y = np.concatenate(xs), np.concatenate(ys)
    counts = np.bincount(y, minlength=4)
    # Mild balancing (square root) so rare water/built-up are learnt without being over-predicted.
    weight = (counts.sum() / np.maximum(counts, 1)) ** 0.5
    params = dict(
        objective="multiclass",
        num_class=4,
        learning_rate=0.08,
        num_leaves=63,
        min_data_in_leaf=200,
        feature_fraction=0.8,
        bagging_fraction=0.8,
        bagging_freq=1,
        lambda_l2=1.0,
        num_threads=4,
        verbose=-1,
        seed=7,
    )
    booster = lightgbm.train(params, lightgbm.Dataset(x, y, weight=weight[y]), num_boost_round=300)
    return booster, int(len(y)), counts.tolist()


def evaluate():
    rows, pooled = {}, {"old": ([], []), "new": ([], [])}
    for pid, key, refl, clear, y in boxes("test"):
        ok = clear & (y < 4)
        preds = {"old": old_model_predict(refl, clear), "new": S2.predict(refl, clear)}
        row = {
            "place": pid,
            "country": PLACES[pid].get("country", ""),
            "reference_built_up": float((y[ok] == 1).mean()),
        }
        for name, p in preds.items():
            row[f"{name}_built_up"] = float((p[ok] == 1).mean())
            row[f"{name}_accuracy"] = float((p[ok] == y[ok]).mean())
            pooled[name][0].append(y[ok])
            pooled[name][1].append(p[ok])
        rows[key] = row
    summary = {name: metrics(np.concatenate(t), np.concatenate(p)) for name, (t, p) in pooled.items()}
    return rows, summary


if __name__ == "__main__":
    booster, n, counts = train()
    S2.MODEL_DIR.mkdir(parents=True, exist_ok=True)
    text = booster.model_to_string().encode()
    S2.MODEL_PATH.write_bytes(text)
    cached = sorted(path.stem for path in (HERE / "cache").glob("*.npz"))
    train_places = [k for k in cached if PLACES[k.rsplit("-", 1)[0]]["split"] == "train"]
    card = {
        "model_sha256": hashlib.sha256(text).hexdigest(),
        "classes": list(CLASSES),
        "labels": "ESA WorldCover 2021 v200 (CC BY 4.0), mapped: tree/shrub/mangrove->woody, built-up->built, water->water, rest->other",
        "imagery": "Sentinel-2 L2A 2021 (Feb-Apr and mid-Sep-mid-Dec), Microsoft Planetary Computer, 512x512 per 0.13 deg box",
        "training_pixels": n,
        "training_class_counts": counts,
        "train_places": train_places,
        "test_places": [k for k in cached if PLACES[k.rsplit("-", 1)[0]]["split"] == "test"],
    }
    S2.load.cache_clear()
    S2.CARD_PATH.write_text(json.dumps(card, indent=1))
    rows, summary = evaluate()
    card["holdout"] = {m: summary["new"][m] for m in ("pixel_accuracy", "precision", "recall", "iou")}
    S2.CARD_PATH.write_text(json.dumps(card, indent=1))
    (HERE / "results.json").write_text(json.dumps({"per_box": rows, "pooled": summary}, indent=1))
    for key, r in rows.items():
        print(
            f"{key:18s} ref {r['reference_built_up']:.1%}  old {r['old_built_up']:.1%} (acc {r['old_accuracy']:.1%})  new {r['new_built_up']:.1%} (acc {r['new_accuracy']:.1%})"
        )
    for name in ("old", "new"):
        s = summary[name]
        print(name, "acc", round(s["pixel_accuracy"], 4), "P", s["precision"], "R", s["recall"])
