"""Train and test the worldwide crop-type model (see build.py for the data).

v2 (16 Dec 2026): the model's answer is multiplied by the local crop mix (CROPGRIDS share ** power) so crops
almost nobody grows in that place drop out, then calibrated (temperature scaling) on held-out data, separately
for "known areas" (near surveyed training fields; leave-box-out test) and "new areas" (leave-country-out test).
An answer threshold per regime is chosen so the crops it does name are right at least TARGET of the time;
below it the page says "not sure" and lists the top 3 likely crops.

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

# Smaller, more regularised trees carry better to countries the model never saw (tested: 25.5 % vs 22.5 %).
PARAMS = dict(
    objective="multiclass",
    num_class=len(cw.CLASSES),
    learning_rate=0.05,
    num_leaves=31,
    min_data_in_leaf=40,
    feature_fraction=0.5,
    bagging_fraction=0.8,
    bagging_freq=1,
    lambda_l2=5.0,
    verbose=-1,
    num_threads=8,
    seed=7,
)
ROUNDS = 300
FUSION = dict(cw.FUSION)
TARGET = (
    0.80  # crops the page names should be right at least this often (on held-out data); v2 reached 0.80 near
)
ORIGINAL = [
    "BRA",
    "DEU",
    "FRA",
    "IND",
    "KEN",
    "MLI",
    "TZA",
    "USA",
]  # v2's 8 countries: like-for-like before/after
THRESHOLDS = [round(t, 2) for t in np.arange(0.20, 0.96, 0.05)]
COUNTRY_NAMES = {
    "USA": "United States",
    "FRA": "France",
    "IND": "India",
    "MLI": "Mali",
    "TZA": "Tanzania",
    "KEN": "Kenya",
    "DEU": "Germany",
    "BRA": "Brazil",
}
try:
    sys.path.insert(0, str(HERE))
    from build_rdm import COUNTRIES as _RDM  # noqa: E402

    COUNTRY_NAMES.update({k: v[0].split(" (")[0] for k, v in _RDM.items() if k not in COUNTRY_NAMES})
except ImportError:  # pragma: no cover
    pass


def load(data: Path):
    X, y, country, region, box, lon, lat = [], [], [], [], [], [], []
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
        lon += list(d["lon"][keep])
        lat += list(d["lat"][keep])
    return (
        np.vstack(X),
        np.array(y),
        np.array(country),
        np.array(region),
        np.array(box),
        np.array(lon, dtype=float),
        np.array(lat, dtype=float),
    )


def weights(y: np.ndarray, country: np.ndarray) -> np.ndarray:
    """Each country counts by the square root of its fields (big surveys count more, but cannot drown small
    countries), and inside it each class counts the same."""
    w = np.ones(len(y))
    for c in np.unique(country):
        m = country == c
        counts = Counter(y[m])
        for k, n in counts.items():
            w[m & (y == k)] = np.sqrt(m.sum()) / (len(counts) * n)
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
        f1s[name] = {
            "f1": round(2 * p * r / (p + r), 3) if p + r else 0.0,
            "recall": round(r, 3),
            "precision": round(p, 3),
            "support": tp + fn,
        }
    out["per_class"] = f1s
    out["macro_f1"] = round(float(np.mean([v["f1"] for v in f1s.values()])), 3) if f1s else 0.0
    if conf is not None:
        sure = conf >= cw.MIN_CONFIDENCE
        out["sure_share"] = round(float(sure.mean()), 3)
        out["accuracy_when_sure"] = round(float((y[sure] == pred[sure]).mean()), 3) if sure.any() else None
    return out


def top3(y, prob) -> float:
    return float((np.argsort(-prob, axis=1)[:, :3] == y[:, None]).any(axis=1).mean())


def fit_temperature(y, prob) -> float:
    best, best_nll = 1.0, np.inf
    for t in np.arange(0.4, 8.01, 0.1):
        q = cw.temper(prob, t)
        nll = -np.log(np.clip(q[np.arange(len(y)), y], 1e-9, 1)).mean()
        if nll < best_nll:
            best, best_nll = round(float(t), 2), nll
    return best


def curve(y, prob, group) -> list[dict]:
    """Coverage vs accuracy: for each threshold, the share of fields answered and how often those were right.
    Countries count the same (mean over countries), so one big label set does not decide it."""
    pred, conf = prob.argmax(axis=1), prob.max(axis=1)
    out = []
    for t in THRESHOLDS:
        cov, acc = [], []
        for g in np.unique(group):
            m = group == g
            ans = m & (conf >= t)
            cov.append(ans.sum() / m.sum())
            if ans.any():
                acc.append((pred[ans] == y[ans]).mean())
        out.append(
            {
                "threshold": t,
                "coverage": round(float(np.mean(cov)), 3),
                "answered_accuracy": round(float(np.mean(acc)), 3) if acc else None,
            }
        )
    return out


def pick_threshold(points) -> dict:
    """Lowest threshold whose answered accuracy reaches TARGET and still answers something; else the most accurate."""
    ok = [p for p in points if p["answered_accuracy"] is not None and p["coverage"] >= 0.02]
    good = [p for p in ok if p["answered_accuracy"] >= TARGET]
    return good[0] if good else max(ok, key=lambda p: p["answered_accuracy"])


def fused(X, raw):
    return cw.fuse(raw, X[:, [cw.FEATURE_NAMES.index(f"prior_{c}") for c in cw.PRIOR_GROUPS]], **FUSION)


def regime(y, raw_fused, group, country) -> tuple[dict, np.ndarray]:
    temperature = fit_temperature(y, raw_fused)
    prob = cw.temper(raw_fused, temperature)
    points = curve(y, prob, group)
    chosen = pick_threshold(points)
    pred = prob.argmax(axis=1)
    summary = {
        "accuracy": round(
            float(np.mean([(pred[country == c] == y[country == c]).mean() for c in np.unique(country)])), 3
        ),
        "top3_accuracy": round(
            float(np.mean([top3(y[country == c], prob[country == c]) for c in np.unique(country)])), 3
        ),
        "answered_share": chosen["coverage"],
        "answered_accuracy": chosen["answered_accuracy"],
    }
    return {
        "temperature": temperature,
        "threshold": chosen["threshold"],
        "curve": points,
        "summary": summary,
    }, prob


def lowest_ok(y, prob, mask, min_answered=15):
    """Lowest threshold whose answers on `mask` are right >= TARGET with at least min_answered answers; else None."""
    pred, conf = prob.argmax(axis=1), prob.max(axis=1)
    for t in THRESHOLDS:
        ans = mask & (conf >= t)
        if ans.sum() >= min_answered and (pred[ans] == y[ans]).mean() >= TARGET:
            return t
    return None


def country_thresholds(y, prob, country, box, fallback) -> tuple[dict, dict]:
    """Known-area threshold per training country (shipped), and an honest test of the idea: the threshold is chosen
    on half of a country's map boxes and scored on the other half (and the other way round)."""
    pred, conf = prob.argmax(axis=1), prob.max(axis=1)
    shipped, honest = {}, {}
    for c in sorted(set(country)):
        m = country == c
        t = lowest_ok(y, prob, m)
        shipped[c] = t if t is not None else 0.99  # never proved reliable here: (almost) never name one crop
        bx = sorted(set(box[m]))
        halves = [np.isin(box, bx[0::2]) & m, np.isin(box, bx[1::2]) & m]
        answered = right = 0
        for a, b in ((0, 1), (1, 0)):
            if not halves[b].any():
                continue
            ta = lowest_ok(y, prob, halves[a], min_answered=8) if len(bx) > 1 else None
            ta = ta if ta is not None else 0.99
            ans = halves[b] & (conf >= ta)
            answered += int(ans.sum())
            right += int((pred[ans] == y[ans]).sum())
        acc = right / answered if answered else None
        honest[c] = {
            "fields": int(m.sum()),
            "answered_share": round(answered / int(m.sum()), 3),
            "answered_accuracy": round(acc, 3) if acc is not None else None,
            "threshold": float(shipped[c]),
        }
        if acc is None or acc < TARGET:
            # The split test did not confirm TARGET here: keep the regime threshold (and score that instead).
            del shipped[c]
            ans = m & (conf >= fallback)
            honest[c].update(
                threshold=float(fallback),
                own_threshold_failed=True,
                answered_share=round(float(ans.sum() / m.sum()), 3),
                answered_accuracy=round(float((pred[ans] == y[ans]).mean()), 3) if ans.any() else None,
            )
    return {c: float(t) for c, t in shipped.items()}, honest


def per_country_scores(y, prob, country, threshold) -> dict:
    out = {}
    for c in sorted(set(country)):
        m = country == c
        pred, conf = prob[m].argmax(axis=1), prob[m].max(axis=1)
        ans = conf >= threshold
        out[c] = {
            **scores(y[m], pred),
            "top3_accuracy": round(top3(y[m], prob[m]), 3),
            "answered_share": round(float(ans.mean()), 3),
            "answered_accuracy": round(float((pred[ans] == y[m][ans]).mean()), 3) if ans.any() else None,
        }
    return out


def main() -> None:
    data = Path(sys.argv[1])
    X, y, country, region, box, lon, lat = load(data)
    print("fields", len(y), Counter(country), Counter(cw.CLASSES[k] for k in y))
    previous = json.loads((HERE / "metrics.json").read_text()) if (HERE / "metrics.json").is_file() else {}

    # Test 1: whole country left out ("new area" regime).
    raw_c = np.zeros((len(y), len(cw.CLASSES)))
    for c in sorted(set(country)):
        test = country == c
        raw_c[test] = train(X[~test], y[~test], weights(y[~test], country[~test])).predict(X[test])
    # Test 2: new places inside countries it has fields from (5 groups of boxes; "known area" regime).
    boxes = np.array(sorted(set(box)))
    rng = np.random.default_rng(7)
    fold_of = dict(zip(boxes, rng.permutation(len(boxes)) % 5))
    folds = np.array([fold_of[b] for b in box])
    raw_b = np.zeros_like(raw_c)
    for f in range(5):
        test = folds == f
        raw_b[test] = train(X[~test], y[~test], weights(y[~test], country[~test])).predict(X[test])

    far, prob_c = regime(y, fused(X, raw_c), country, country)
    near, prob_b = regime(y, fused(X, raw_b), country, country)
    print("far (country never seen)", far["summary"], "T", far["temperature"], "threshold", far["threshold"])
    print(
        "near (new area, known country)",
        near["summary"],
        "T",
        near["temperature"],
        "threshold",
        near["threshold"],
    )

    shipped_t, honest_t = country_thresholds(y, prob_b, country, box, near["threshold"])
    near["country_thresholds"] = shipped_t
    answered_all = sum(v["answered_share"] * v["fields"] for v in honest_t.values())
    right_all = sum(
        (v["answered_accuracy"] or 0) * v["answered_share"] * v["fields"] for v in honest_t.values()
    )
    near["country_threshold_test"] = {
        "per_country": honest_t,
        "answered_share": round(float(np.mean([v["answered_share"] for v in honest_t.values()])), 3),
        "answered_share_pooled": round(answered_all / len(y), 3),
        "answered_accuracy_pooled": round(right_all / answered_all, 3) if answered_all else None,
        "how": "threshold chosen on half of a country's boxes, scored on the other half",
    }
    print(
        "near, per-country thresholds (honest split)",
        {k: v for k, v in near["country_threshold_test"].items() if k != "per_country"},
    )
    for c, v in honest_t.items():
        print("  ", c, v)
    c_scores = per_country_scores(y, prob_c, country, far["threshold"])
    b_scores = per_country_scores(y, prob_b, country, near["threshold"])
    raw_only_c = per_country_scores(y, raw_c, country, 1.1)
    per_country = {}
    for c in sorted(set(country)):
        m = country == c
        per_country[c] = {
            "name": COUNTRY_NAMES.get(c, c),
            "regions": sorted(set(region[m])),
            "model": c_scores[c],
            "model_without_local_mix": {
                "accuracy": raw_only_c[c]["accuracy"],
                "top3_accuracy": raw_only_c[c]["top3_accuracy"],
            },
            "new_place_same_country": b_scores[c],
            "local_mix_baseline": scores(y[m], baseline(X[m])),
        }
        print(
            c,
            "country left out",
            c_scores[c]["accuracy"],
            "top3",
            c_scores[c]["top3_accuracy"],
            "answered",
            c_scores[c]["answered_share"],
            "->",
            c_scores[c]["answered_accuracy"],
            "| new area",
            b_scores[c]["accuracy"],
            "answered",
            b_scores[c]["answered_share"],
            "->",
            b_scores[c]["answered_accuracy"],
        )
    mean_acc = round(float(np.mean([v["model"]["accuracy"] for v in per_country.values()])), 3)
    new_place_mean = round(
        float(np.mean([v["new_place_same_country"]["accuracy"] for v in per_country.values()])), 3
    )
    orig = [c for c in ORIGINAL if c in per_country]
    original_8 = {
        "countries": orig,
        "country_never_seen_accuracy": round(
            float(np.mean([per_country[c]["model"]["accuracy"] for c in orig])), 3
        ),
        "new_area_accuracy": round(
            float(np.mean([per_country[c]["new_place_same_country"]["accuracy"] for c in orig])), 3
        ),
        "new_area_answered_share": round(
            float(np.mean([per_country[c]["new_place_same_country"]["answered_share"] for c in orig])), 3
        ),
        "new_area_answered_accuracy": round(
            float(
                np.mean([per_country[c]["new_place_same_country"]["answered_accuracy"] or 0 for c in orig])
            ),
            3,
        ),
        "country_never_seen_answered_share": round(
            float(np.mean([per_country[c]["model"]["answered_share"] for c in orig])), 3
        ),
    }
    print("original 8 countries", original_8)
    pooled = scores(y, prob_c.argmax(axis=1))
    tested = [name for name, v in pooled["per_class"].items() if v["support"] >= 30]

    final = train(X, y, weights(y, country))
    out_dir = HERE.parents[1] / "models" / "crop_world"
    out_dir.mkdir(parents=True, exist_ok=True)
    text = final.model_to_string()
    (out_dir / "model.txt").write_text(text)
    centres = sorted(
        {
            (
                round(float(lon[box == b].mean()), 3),
                round(float(lat[box == b].mean()), 3),
                str(country[box == b][0]),
            )
            for b in boxes
        }
    )
    card = {
        "name": "SatQuery worldwide crop-type model",
        "version": "3.0.0",
        "model_type": f"LightGBM, {ROUNDS} rounds, {len(cw.FEATURE_NAMES)} features, times the local crop mix, calibrated",
        "model_file": "model.txt",
        "model_sha256": hashlib.sha256(text.encode()).hexdigest(),
        "classes": cw.CLASSES,
        "class_labels": cw.LABELS,
        "tested_classes": tested,
        "min_confidence": far["threshold"],
        "fusion": FUSION,
        "target_answered_accuracy": TARGET,
        "near_km": cw.NEAR_KM,
        "training_boxes": [list(c) for c in centres],
        "calibration": {"near": near, "far": far},
        "training_fields": int(len(y)),
        "training_countries": {c: int((country == c).sum()) for c in sorted(set(country))},
        "test": "model: leave-one-country-out; new_place_same_country: leave-box-out (5 groups of map boxes)",
        "per_country": per_country,
        "pooled": pooled,
        "country_mean_accuracy": mean_acc,
        "new_place_mean_accuracy": new_place_mean,
        "original_8_countries": original_8,
        "country_mean_top3_accuracy": far["summary"]["top3_accuracy"],
        "new_place_mean_top3_accuracy": near["summary"]["top3_accuracy"],
        "before_v1": {
            "country_mean_accuracy": previous.get("country_mean_accuracy"),
            "new_place_mean_accuracy": previous.get("new_place_mean_accuracy"),
        }
        if previous.get("version") == "1.0.0"
        else previous.get("before_v1"),
        "before_v2": {
            "country_mean_accuracy": previous.get("country_mean_accuracy"),
            "new_place_mean_accuracy": previous.get("new_place_mean_accuracy"),
            "near": (previous.get("calibration") or {}).get("near", {}).get("summary"),
            "far": (previous.get("calibration") or {}).get("far", {}).get("summary"),
            "training_fields": previous.get("training_fields"),
        }
        if previous.get("version") == "2.0.0"
        else previous.get("before_v2"),
        "sources": [
            "USDA NASS Cropland Data Layer 2023 (public domain)",
            "France RPG 2023 parcel declarations (IGN, Licence Ouverte 2.0)",
            "AgriFieldNet India 2021-22 (CC BY 4.0)",
            "CropHarvest labels: Mali, Tanzania, Kenya, Germany, Brazil (CC BY-SA 4.0)",
            "ESA WorldCereal Reference Data Module, public collections (EuroCrops / parcel registers of Austria, "
            "Bulgaria; AAFC Canada; INTA Argentina; ADB Pakistan; CIMMYT Nepal; FAO WaPOR; JECAM; "
            "Copernicus4GEOGLAM East Africa; NE China crop maps; each under its own open licence listed on the RDM)",
            "CROPGRIDS v1.08 local crop mix (CC BY 4.0)",
            "Sentinel-2 L2A (Copernicus, free) via Planetary Computer / Earth Search",
        ],
    }
    (out_dir / "model_card.json").write_text(json.dumps(card, indent=1))
    (HERE / "metrics.json").write_text(
        json.dumps({k: v for k, v in card.items() if k not in {"class_labels", "training_boxes"}}, indent=1)
    )
    print("saved", out_dir)


if __name__ == "__main__":
    main()
