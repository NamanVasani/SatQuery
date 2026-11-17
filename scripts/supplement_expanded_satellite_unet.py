"""Add train-fit, regional uncertainty, and equivalent-baseline evidence."""
import argparse
import asyncio
import json
import resource
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from develop_expanded_satellite_unet import dense_grid, normalize, make_model
from develop_spatial_landcover import OfflineData
from independent_landcover import confusion, metrics, sha, write


async def run(args):
    import torch

    out = args.output
    result = json.loads((out / "results.json").read_text())
    protocol = json.loads((out / "training-protocol.json").read_text())
    manifest = json.loads((out / "development-manifest.json").read_text())
    dataset = json.loads((out / "dataset.json").read_text())
    if (out / "supplement.json").exists():
        raise ValueError("Refusing to overwrite prior supplement")
    if result["final_test_opened"] or not result["validation_reused_for_development"]:
        raise ValueError("Unexpected test or validation status")
    torch.set_num_threads(2)
    model = make_model()
    selected = result["selected"]
    checkpoint = out / f"epoch-{selected}.pt"
    saved = torch.load(checkpoint, weights_only=True, map_location="cpu")
    model.load_state_dict(saved["state_dict"])
    model.eval()
    mean, std = saved["mean"].numpy(), saved["std"].numpy()
    matrices = {split: np.zeros((4, 4), dtype="int64") for split in ("train", "validation")}
    raw_matrices = {split: np.zeros((7, 4), dtype="int64") for split in matrices}
    timings = []
    measured = {"train": [], "validation": []}
    async with OfflineData(args.cache) as data:
        with torch.inference_mode():
            for sample in manifest["samples"]:
                x, clear, truth, meta = await dense_grid(data, sample)
                if not meta["valid_pixels"]:
                    continue
                tensor = torch.from_numpy(normalize(x, clear, mean, std)[None])
                started = time.monotonic()
                logits = model(tensor)
                elapsed = time.monotonic() - started
                if not torch.isfinite(logits).all():
                    raise ValueError("Nonfinite logits in supplementary evaluation")
                prediction = logits.argmax(1)[0].numpy()
                valid = truth != 255
                matrices[sample["split"]] += confusion(truth[valid], prediction[valid])
                source = await data.asset(sample["label"])
                raw_labels = source[0][0][valid].astype("int64")
                raw_matrices[sample["split"]] += np.bincount(
                    (raw_labels - 1) * 4 + prediction[valid], minlength=28
                ).reshape(7, 4)
                measured[sample["split"]].append({**meta, "confusion_matrix": confusion(truth[valid], prediction[valid]).tolist()})
                if sample["split"] == "validation":
                    timings.append(elapsed)
        if data.assets != dataset["assets"]:
            raise ValueError("Supplementary asset hashes differ from frozen dataset")

    candidate = result["candidates"][selected]
    if matrices["validation"].tolist() != candidate["metrics"]["confusion_matrix"]:
        raise ValueError("Recomputed selected validation confusion disagrees")
    if sha(checkpoint.read_bytes()) != candidate["artifact_sha256"]:
        raise ValueError("Selected checkpoint hash does not match results")

    tiles, regions = {}, {}
    for row in candidate["samples"]:
        cm = np.asarray(row["metrics"]["confusion_matrix"], dtype="int64")
        tiles.setdefault(row["tile"], np.zeros((4, 4), dtype="int64"))
        tiles[row["tile"]] += cm
        regions.setdefault(row["region"], np.zeros((4, 4), dtype="int64"))
        regions[row["region"]] += cm
    tile_matrices = np.stack(list(tiles.values()))
    rng = np.random.default_rng(20261107)
    keys = ("pixel_accuracy", "mean_iou", "balanced_accuracy", "macro_f1")
    draws = np.asarray([
        [metrics(tile_matrices[rng.integers(len(tile_matrices), size=len(tile_matrices))].sum(0))[k] for k in keys]
        for _ in range(2000)
    ])
    intervals = dict(zip(keys, np.quantile(draws, [.025, .975], axis=0).T.tolist()))
    baseline = json.loads(args.baseline.read_text())
    prior = json.loads(args.prior_summary.read_text())
    if baseline["baselines"]["production"]["pixels"] != int(matrices["validation"].sum()):
        raise ValueError("Production baseline has a different validation denominator")
    summary = {
        "protocol_sha256": sha((out / "training-protocol.json").read_bytes()),
        "selected_checkpoint_sha256": sha(checkpoint.read_bytes()),
        "asset_sha256_count": len(data.assets),
        "selected_train_metrics": metrics(matrices["train"]),
        "selected_validation_metrics": metrics(matrices["validation"]),
        "raw7class_to4prediction_confusions": {k: v.tolist() for k, v in raw_matrices.items()},
        "raw_class_order": ["water", "artificial", "natural_bare", "snow", "woody", "cultivated", "herbaceous"],
        "regional_validation_metrics": {k: metrics(v) for k, v in regions.items()},
        "tile_validation_metrics": {k: metrics(v) for k, v in tiles.items()},
        "region_bootstrap_95": intervals,
        "bootstrap_regions": len(tile_matrices),
        "bootstrap_draws": 2000,
        "median_forward_ms_per_validation_chip": float(np.median(timings) * 1000),
        "p90_forward_ms_per_validation_chip": float(np.quantile(timings, .9) * 1000),
        "supplement_peak_rss_mib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024**2,
        "train_metrics_not_independent": True,
        "production_baseline_same_validation_pixels": baseline["baselines"]["production"],
        "majority_baseline_same_validation_pixels": baseline["baselines"]["training_majority"],
        "prior_unet_selected_validation_metrics": prior["candidates"][prior["selected"]]["metrics"],
        "validation_reused": True,
        "final_test_opened": False,
        "source_hashes": {
            "manifest": sha((out / "development-manifest.json").read_bytes()),
            "dataset": sha((out / "dataset.json").read_bytes()),
            "training_protocol": sha((out / "training-protocol.json").read_bytes()),
            "training_script": sha(Path(__file__).with_name("develop_expanded_satellite_unet.py").read_bytes()),
            "supplement_script": sha(Path(__file__).read_bytes()),
        },
    }
    write(out / "supplement.json", summary)
    print(json.dumps({"train": summary["selected_train_metrics"], "validation": summary["selected_validation_metrics"], "bootstrap": intervals}, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--prior-summary", type=Path, required=True)
    parser.add_argument("--packages", type=Path, required=True)
    args = parser.parse_args()
    sys.path.insert(0, str(args.packages))
    asyncio.run(run(args))
