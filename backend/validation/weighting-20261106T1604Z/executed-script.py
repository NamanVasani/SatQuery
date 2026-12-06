"""Expanded development-only geography for satellite-native tree baselines.

Never reads the old final-test labels or changes production weights. A successful
development candidate still needs a separately frozen, untouched final test.
"""
import argparse
import asyncio
import json
import resource
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from independent_landcover import Data, confusion, distance, metrics, rank, sample_data, sha, support, transform_bounds, write


async def prepare(args):
    target = args.output / "development-manifest.json"
    if target.exists():
        raise ValueError("Development manifest already frozen")
    previous = json.loads(args.previous.read_text())
    samples, excluded = [], []
    async with Data(args.cache) as data:
        for original in previous["samples"]:
            if original["split"] == "test":
                continue
            # Existing SCL assets choose the reference observation without labels.
            scores = []
            for date in original["dates"]:
                _, files = await data.listing(date)
                scl = await data.asset(next(f for f in files if "_SCL_" in f))
                clear = scl[3] & np.isin(scl[0][0], [4, 5, 6, 7])
                scores.append((float(clear.mean()), date))
            reference = sorted(scores, key=lambda item: (-item[0], item[1]))[0][1]
            stamp = reference.rstrip("/").rsplit("_", 1)[1]
            chips, _ = await data.listing(original["tile"])
            chosen = [original["chip"]] + [c for c in sorted(chips, key=rank) if c != original["chip"]][:4]
            for chip in chosen:
                dates, _ = await data.listing(chip + "S2/")
                matching = [d for d in dates if d.rstrip("/").endswith("_" + stamp)]
                if len(matching) != 1:
                    excluded.append({"chip": chip, "reason": "Reference observation absent; no substitution"})
                    continue
                _, files = await data.listing(chip)
                label = next(f for f in files if f.endswith("_LC_10m.tif"))
                samples.append({**original, "chip": chip, "label": label, "dates": matching})
            print("Prepared", original["split"], original["tile"], flush=True)
    assert all(s["split"] in ("train", "validation") for s in samples)
    assert not ({s["tile"] for s in samples if s["split"] == "train"} &
                {s["tile"] for s in samples if s["split"] == "validation"})
    write(target, {"at": datetime.now(timezone.utc).isoformat(), "previous_sha256": sha(args.previous.read_bytes()),
                   "protocol_sha256": sha((args.output / "protocol.json").read_bytes()), "samples": samples, "excluded": excluded})


async def develop(args):
    sys.path.insert(0, str(args.packages))
    from sklearn.ensemble import ExtraTreesClassifier, HistGradientBoostingClassifier
    from threadpoolctl import threadpool_limits
    import joblib

    target = args.output / "development-results.json"
    if target.exists():
        raise ValueError("Preserve previous development results")
    manifest = json.loads((args.output / "development-manifest.json").read_text())
    protocol = json.loads((args.output / "protocol.json").read_text())
    assert manifest["protocol_sha256"] == sha((args.output / "protocol.json").read_bytes())
    assert manifest.get("geography_verified"), "Verify each chip's actual geometry before opening labels"
    sets = {"train": [], "validation": []}
    async with Data(args.cache) as data:
        for sample in manifest["samples"]:
            assert sample["split"] != "test"
            loaded = await sample_data(data, sample)
            sets[sample["split"]].append(loaded)
            print("Loaded", sample["split"], sample["chip"], loaded[3]["class_support"], flush=True)
        assets = data.assets
    rng = np.random.default_rng(20261106)
    xx, yy = [], []
    for x, y, _, _ in sets["train"]:
        chosen = []
        for cls in range(4):
            pool = np.flatnonzero(y == cls)
            chosen.extend(rng.choice(pool, min(1024, len(pool)), replace=False))
        indices = np.asarray(chosen, dtype="int64")
        xx.append(x[indices]); yy.append(y[indices])
    x, y = np.concatenate(xx), np.concatenate(yy)
    assert np.isfinite(x).all() and set(np.unique(y)) == {0, 1, 2, 3}
    candidates = {
        "extra-trees": ExtraTreesClassifier(n_estimators=96, max_depth=24, min_samples_leaf=4,
                                            class_weight="balanced", random_state=20261106, n_jobs=2),
        "hist-gradient": HistGradientBoostingClassifier(max_iter=150, max_leaf_nodes=31,
                                                        learning_rate=.1, l2_regularization=1,
                                                        class_weight="balanced", early_stopping=False,
                                                        random_state=20261106),
    }
    if protocol.get("experiment") == "training-prevalence-v1":
        # Sampling already boosts rare classes; these weights use train data only.
        native = np.sum([np.bincount(row[1], minlength=4) for row in sets["train"]], axis=0)
        sampled = np.bincount(y, minlength=4)
        ratio = native / sampled
        candidates = {
            name: HistGradientBoostingClassifier(max_iter=150, max_leaf_nodes=31,
                learning_rate=.1, l2_regularization=1, early_stopping=False,
                class_weight=dict(enumerate((ratio ** power).tolist())), random_state=20261106)
            for name, power in (("native-prevalence", 1.0), ("sqrt-prevalence", .5))
        }
    rows = {}
    with threadpool_limits(limits=2):
        for name, model in candidates.items():
            started = time.monotonic(); model.fit(x, y); elapsed = time.monotonic() - started
            artifact = args.output / (name + ".joblib"); joblib.dump(model, artifact)
            matrix = np.zeros((4, 4), dtype="int64"); scenes = []; timings = []
            for vx, vy, _, meta in sets["validation"]:
                if not len(vy):
                    scenes.append({**meta, "excluded": "No valid pixels"}); continue
                start = time.monotonic(); prediction = model.predict(vx); timings.append(time.monotonic() - start)
                cm = confusion(vy, prediction); matrix += cm
                scenes.append({**meta, "metrics": metrics(cm)})
            rows[name] = {"metrics": metrics(matrix), "samples": scenes, "training_seconds": elapsed,
                          "inference_seconds": timings, "artifact_sha256": sha(artifact.read_bytes())}
            print(name, rows[name]["metrics"], flush=True)
    chosen = max(rows, key=lambda n: (rows[n]["metrics"]["mean_iou"], rows[n]["metrics"]["balanced_accuracy"]))
    # Count independent regions rather than adjacent chips as independent support.
    supports = {}
    for split, values in sets.items():
        regions = {}
        for _, _, _, meta in values:
            regions.setdefault(meta["tile"], np.zeros(4, dtype="int64"))
            regions[meta["tile"]] += meta["class_support"]
        supports[split] = support([{"class_support": v.tolist()} for v in regions.values()], split)
    m = rows[chosen]["metrics"]
    gates = {"support": all(s["qualified"] for s in supports.values()),
             "accuracy": m["pixel_accuracy"] >= .7, "mean_iou": m["mean_iou"] >= .5,
             "balanced_accuracy": m["balanced_accuracy"] >= .6,
             "minimum_class_iou": all(v is not None and v >= .25 for v in m["class_iou"].values())}
    write(target, {"at": datetime.now(timezone.utc).isoformat(), "scope": "Development only; no final-test outcomes read",
                   "protocol": protocol, "selected": chosen, "candidates": rows, "support": supports,
                   "development_gates": gates, "ready_for_untouched_test": all(gates.values()),
                   "training_sample_counts": np.bincount(y, minlength=4).tolist(), "assets": assets,
                   "peak_rss_mib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024**2})
    print("Development gates", gates, flush=True)


async def geography(args):
    path = args.output / "development-manifest.json"
    manifest = json.loads(path.read_text())
    if manifest.get("geography_verified"):
        raise ValueError("Geography already verified")
    async with Data(args.cache) as data:
        for sample in manifest["samples"]:
            _, files = await data.listing(sample["dates"][0])
            red = await data.asset(next(f for f in files if "_B04_" in f))
            w, s, e, n = transform_bounds(red[2], "EPSG:4326", *red[4])
            sample["centre"] = [(w + e) / 2, (s + n) / 2]
            sample["bounds_wgs84"] = [w, s, e, n]
        manifest["geometry_asset_sha256"] = data.assets
    train = [s for s in manifest["samples"] if s["split"] == "train"]
    validation = [s for s in manifest["samples"] if s["split"] == "validation"]
    distances = [distance(a["centre"], b["centre"]) for a in train for b in validation]
    assert min(distances) > 100, "Adjacent training/validation geography requires a new split protocol"
    manifest["minimum_train_validation_chip_distance_km"] = min(distances)
    manifest["geography_verified"] = True
    path.rename(args.output / "development-manifest-before-geography.json")
    write(path, manifest)
    print("Verified actual chip geography", min(distances), flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("stage", choices=("prepare", "geography", "develop"))
    p.add_argument("--previous", type=Path, required=True)
    p.add_argument("--cache", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--packages", type=Path, required=True)
    args = p.parse_args(); args.output.mkdir(parents=True, exist_ok=True)
    asyncio.run(globals()[args.stage](args))
