"""Independent accuracy check of SatQuery's own trained models (re-runnable, free data only).

Two fresh checks are run here; the other models already have frozen public test results,
which `summary` collects into the same results file.

  landcover : the live land-cover model (and the older U-Net) on 9 NEW places in 9 countries that
              were never used for training, model choice or earlier tests. Truth = ESA WorldCover
              2021 (10 m, CC BY 4.0). Sentinel-2 imagery from 2021 (same year as the truth).
  flood     : the flood-risk grid vs a DIFFERENT satellite record: JRC Global Surface Water
              seasonality (Landsat, 1984-2020). The model learnt from MODIS flood maps (Global
              Flood Database), so this tests whether its risk agrees with another source.
  summary   : copies the frozen held-out results of the other models (no re-scoring).

Run from backend/:
    python -m eval.accuracy.run landcover   # ~10 min, ~0.5 GB download, one box at a time
    python -m eval.accuracy.run flood       # ~3 min, reads COG windows only
    python -m eval.accuracy.run summary
Results: eval/accuracy/results.json (raw data is not kept; nothing large is written).
Only Microsoft Planetary Computer (free, anonymous) is used; the Copernicus quota is never touched.
"""

import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parents[1]
OUT = HERE / "results.json"
CLASS_NAMES = ("Other land (crops, grass, bare)", "Built-up", "Trees and shrubs", "Water")

# New places: none is in eval/landcover/places.json (train or test) or near one (> 150 km away).
FRESH_PLACES = [
    {
        "id": "bhopal",
        "lat": 23.2599,
        "lon": 77.4126,
        "country": "India",
        "window": ("2021-02-01", "2021-04-30"),
    },
    {
        "id": "coimbatore",
        "lat": 11.0168,
        "lon": 76.9558,
        "country": "India",
        "window": ("2021-01-15", "2021-04-15"),
    },
    {
        "id": "hanoi",
        "lat": 21.0278,
        "lon": 105.8342,
        "country": "Vietnam",
        "window": ("2021-09-15", "2021-12-31"),
    },
    {
        "id": "accra",
        "lat": 5.6037,
        "lon": -0.1870,
        "country": "Ghana",
        "window": ("2021-11-01", "2022-02-28"),
    },
    {
        "id": "toronto",
        "lat": 43.6532,
        "lon": -79.3832,
        "country": "Canada",
        "window": ("2021-06-01", "2021-09-15"),
    },
    {
        "id": "ankara",
        "lat": 39.9334,
        "lon": 32.8597,
        "country": "Turkey",
        "window": ("2021-05-01", "2021-09-30"),
    },
    {
        "id": "perth",
        "lat": -31.9523,
        "lon": 115.8613,
        "country": "Australia",
        "window": ("2021-09-15", "2021-12-31"),
    },
    {
        "id": "krakow",
        "lat": 50.0647,
        "lon": 19.9450,
        "country": "Poland",
        "window": ("2021-05-01", "2021-09-15"),
    },
    {
        "id": "santiago",
        "lat": -33.4489,
        "lon": -70.6693,
        "country": "Chile",
        "window": ("2021-10-01", "2022-01-31"),
    },
]
GRID = 1440  # 0.13 deg box at about 10 m, the WorldCover pixel size


def confusion(truth, pred, n=4):
    return np.bincount(truth.astype(int) * n + pred.astype(int), minlength=n * n).reshape(n, n)


def scores(cm):
    """Overall accuracy, per-class precision / recall / F1 / IoU from a confusion matrix (rows = truth)."""
    cm = np.asarray(cm, dtype=float)
    tp = np.diag(cm)
    with np.errstate(divide="ignore", invalid="ignore"):
        precision = np.nan_to_num(tp / cm.sum(0))
        recall = np.nan_to_num(tp / cm.sum(1))
        f1 = np.nan_to_num(2 * precision * recall / (precision + recall))
        iou = np.nan_to_num(tp / (cm.sum(0) + cm.sum(1) - tp))
    per = {
        name: {
            "precision": round(p, 3),
            "recall": round(r, 3),
            "f1": round(f, 3),
            "iou": round(i, 3),
            "truth_share": round(t, 3),
        }
        for name, p, r, f, i, t in zip(CLASS_NAMES, precision, recall, f1, iou, cm.sum(1) / cm.sum())
    }
    return {
        "pixels": int(cm.sum()),
        "overall_accuracy": round(float(tp.sum() / cm.sum()), 4),
        "macro_f1": round(float(f1.mean()), 4),
        "per_class": per,
        "confusion": cm.astype(int).tolist(),
    }


def unet_predict(refl, clear):
    """The older Dynamic World U-Net (ONNX), run on the same 10 m pixels."""
    from app.satellite_model import features, onnx_model

    session, mean, std = onnx_model()
    x = features(refl, clear, mean, std)[None]
    h, w = clear.shape
    ph, pw = (-h) % 16, (-w) % 16
    x = np.pad(x, ((0, 0), (0, 0), (0, ph), (0, pw)))
    return session.run(None, {"input": x})[0][0, :, :h, :w].argmax(0).astype("uint8")


def landcover():
    from app import landcover_s2 as L
    from app import providers as P
    from app.satellite_model import sand_is_not_built

    from eval.landcover import build_dataset as B
    from eval.landcover.common import labels_from_wc

    P._executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="cog")
    B.SIZE = GRID
    done = json.loads(OUT.read_text()) if OUT.exists() else {}
    rows = done.setdefault("landcover", {}).setdefault("per_place", {})
    for place in FRESH_PLACES:
        if "live" in rows.get(place["id"], {}):
            continue
        bbox = B.bbox_of(place["lat"], place["lon"])
        start, end = (datetime.fromisoformat(d).replace(tzinfo=timezone.utc) for d in place["window"])
        row = {
            "country": place["country"],
            "bbox": [round(v, 4) for v in bbox],
            "imagery_window": place["window"],
        }
        try:
            items = P.optical_items(P.PLANETARY, bbox, start, end, 20, 40)[:3]
            values = {b: np.full((GRID, GRID), np.nan, dtype="float32") for b in B.BANDS}
            mask = np.zeros((GRID, GRID), dtype=bool)
            sources = []
            P.fill_optical(
                items,
                P.PLANETARY,
                B.BANDS,
                bbox,
                GRID,
                GRID,
                "nearest",
                values,
                mask,
                sources,
                stop_fraction=0.1,
            )
            row["scenes"] = [s["id"] for s in sources]
            row["clear_share"] = round(float(mask.mean()), 3)
            if mask.mean() < 0.5:
                row["skipped"] = "too cloudy (under 50% clear pixels)"
            else:
                refl = np.stack([np.where(mask, np.nan_to_num(values[b]), 0) for b in B.BANDS]).astype(
                    "float32"
                )
                truth = labels_from_wc(B.worldcover(bbox))
                ok = mask & (truth != 255)
                live = sand_is_not_built(
                    L.predict_for_bbox(refl, mask, bbox), refl, bbox
                )  # exactly the app path
                unet = unet_predict(refl, mask)
                row["live"] = scores(confusion(truth[ok], live[ok]))
                row["unet"] = scores(confusion(truth[ok], unet[ok]))
        except Exception as exc:  # a failing box is reported, never hidden
            row["error"] = f"{type(exc).__name__}: {exc}"[:200]
        rows[place["id"]] = row
        brief = {k: row[k]["overall_accuracy"] for k in ("live", "unet") if k in row}
        print(
            place["id"], row.get("clear_share"), brief or row.get("skipped") or row.get("error"), flush=True
        )
        OUT.write_text(json.dumps(done, indent=1))
        time.sleep(3)
    used = [r for r in rows.values() if "live" in r]
    for key in ("live", "unet"):
        cm = np.sum([r[key]["confusion"] for r in used], axis=0)
        done["landcover"][f"pooled_{key}"] = scores(cm) | {
            "places": len(used),
            "countries": sorted({r["country"] for r in used}),
            "per_place_accuracy_range": [
                min(r[key]["overall_accuracy"] for r in used),
                max(r[key]["overall_accuracy"] for r in used),
            ],
        }
    done["landcover"]["truth"] = "ESA WorldCover 2021 v200 (10 m), mapped to the app's four classes"
    done["landcover"]["run_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    OUT.write_text(json.dumps(done, indent=1))
    print(json.dumps({k: done["landcover"][f"pooled_{k}"]["overall_accuracy"] for k in ("live", "unet")}))


def roc_auc(score, label):
    order = np.argsort(score, kind="mergesort")
    s, y = score[order], label[order].astype(bool)
    ranks = np.empty(len(s))
    _, first, counts = np.unique(s, return_index=True, return_counts=True)
    for f, c in zip(first, counts):
        ranks[f : f + c] = f + (c + 1) / 2
    pos = y.sum()
    return float((ranks[y].sum() - pos * (pos + 1) / 2) / (pos * (len(y) - pos)))


# The app's five graded levels (backend/app/flood_risk_levels.py), fixed before any evaluation.
LEVELS = [("very_low", 0.0), ("low", 0.1), ("medium", 0.2), ("high", 0.5), ("very_high", 0.8)]


def graded(p, y):
    out = {}
    for i, (name, lo) in enumerate(LEVELS):
        hi = LEVELS[i + 1][1] if i + 1 < len(LEVELS) else 1.01
        m = (p >= lo) & (p < hi)
        out[f"{name}_share"] = round(float(m.mean()), 3)
        out[f"{name}_seen_wet"] = round(float(y[m].mean()), 3) if m.any() else None
    vh = p >= 0.8
    out["very_high_precision"] = round(float(y[vh].mean()), 3) if vh.any() else None
    out["very_high_recall"] = round(float(vh[y].mean()), 3) if y.any() else None
    return out


def flood():
    import rasterio
    from rasterio.enums import Resampling
    from rasterio.transform import from_bounds
    from rasterio.warp import reproject

    from app import providers as P

    grid = dict(np.load(BACKEND / "models/flood_risk/grid.npz"))
    k = 10  # read JRC at 10 x 10 sub-pixels per ~1 km cell (~110 m), then count shares
    done = json.loads(OUT.read_text()) if OUT.exists() else {}
    out = {
        "truth": "JRC Global Surface Water v1.3 seasonality (Landsat 1984-2020): a cell counts as "
        "'gets flooded' when at least 10% of it is seasonal water (water for 1-11 months a year)",
        "per_region": {},
    }
    all_p, all_y = [], []
    for region in [str(r) for r in grid["regions"]]:
        prob = grid[f"{region}_prob"]
        t = grid[f"{region}_transform"]
        h, w = prob.shape
        bbox = (float(t[2]), float(t[5] + h * t[4]), float(t[2] + w * t[0]), float(t[5]))
        items = P._stac_search(P.PC_STAC, {"collections": ["jrc-gsw"], "bbox": list(bbox), "limit": 10})
        season = np.zeros((h * k, w * k), dtype="uint8")
        for item in items:
            href = item["assets"]["seasonality"]["href"] + "?" + P.SAS.get("jrc-gsw")
            with rasterio.Env(**P.GDAL_ENV), rasterio.open(href) as src:
                win = rasterio.windows.from_bounds(*bbox, src.transform).round_offsets().round_lengths()
                data = src.read(
                    1,
                    window=win,
                    boundless=True,
                    fill_value=0,
                    out_shape=(h * k * 3, w * k * 3),
                    resampling=Resampling.nearest,
                )
                dst = np.zeros_like(season)
                transform = src.window_transform(win) * rasterio.Affine.scale(
                    win.width / data.shape[1], win.height / data.shape[0]
                )
                reproject(
                    data,
                    dst,
                    src_transform=transform,
                    src_crs=src.crs,
                    dst_transform=from_bounds(*bbox, w * k, h * k),
                    dst_crs="EPSG:4326",
                    resampling=Resampling.nearest,
                )
                season = np.maximum(season, np.where(dst <= 12, dst, 0))
        blocks = season.reshape(h, k, w, k)
        seasonal = ((blocks >= 1) & (blocks <= 11)).mean(axis=(1, 3))
        permanent = (blocks == 12).mean(axis=(1, 3))
        valid = (prob != 255) & (permanent < 0.5)  # same rule as training: drop mostly-river cells
        p = prob[valid] / 250.0
        y = seasonal[valid] >= 0.10
        high = p >= 0.5
        row = {
            "cells": int(valid.sum()),
            "jrc_flooded_share": round(float(y.mean()), 3),
            "roc_auc": round(roc_auc(p, y), 3),
            "high_risk_precision": round(float(y[high].mean()), 3) if high.any() else None,
            "high_risk_recall": round(float(high[y].mean()), 3) if y.any() else None,
            "medium_or_high_recall": round(float((p >= 0.2)[y].mean()), 3) if y.any() else None,
            "share_flagged_high": round(float(high.mean()), 3),
            **graded(p, y),
        }
        out["per_region"][region] = row
        all_p.append(p)
        all_y.append(y)
        print(region, row, flush=True)
    p, y = np.concatenate(all_p), np.concatenate(all_y)
    high = p >= 0.5
    out["pooled"] = {
        "cells": int(len(p)),
        "jrc_flooded_share": round(float(y.mean()), 3),
        "roc_auc": round(roc_auc(p, y), 3),
        "high_risk_precision": round(float(y[high].mean()), 3),
        "high_risk_recall": round(float(high[y].mean()), 3),
        "medium_or_high_recall": round(float((p >= 0.2)[y].mean()), 3),
        **graded(p, y),
    }
    out["run_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    done["flood"] = out
    OUT.write_text(json.dumps(done, indent=1))
    print(json.dumps(out["pooled"]))


def jrc_shares(bbox, h, w, k=10):
    """Seasonal and permanent water share of each cell from JRC Global Surface Water (Landsat 1984-2020)."""
    import rasterio
    from rasterio.enums import Resampling
    from rasterio.transform import from_bounds
    from rasterio.warp import reproject

    from app import providers as P

    items = P._stac_search(P.PC_STAC, {"collections": ["jrc-gsw"], "bbox": list(bbox), "limit": 10})
    season = np.zeros((h * k, w * k), dtype="uint8")
    for item in items:
        href = item["assets"]["seasonality"]["href"] + "?" + P.SAS.get("jrc-gsw")
        with rasterio.Env(**P.GDAL_ENV), rasterio.open(href) as src:
            win = rasterio.windows.from_bounds(*bbox, src.transform).round_offsets().round_lengths()
            data = src.read(
                1,
                window=win,
                boundless=True,
                fill_value=0,
                out_shape=(h * k * 3, w * k * 3),
                resampling=Resampling.nearest,
            )
            dst = np.zeros_like(season)
            transform = src.window_transform(win) * rasterio.Affine.scale(
                win.width / data.shape[1], win.height / data.shape[0]
            )
            reproject(
                data,
                dst,
                src_transform=transform,
                src_crs=src.crs,
                dst_transform=from_bounds(*bbox, w * k, h * k),
                dst_crs="EPSG:4326",
                resampling=Resampling.nearest,
            )
            season = np.maximum(season, np.where(dst <= 12, dst, 0))
    blocks = season.reshape(h, k, w, k)
    return ((blocks >= 1) & (blocks <= 11)).mean(axis=(1, 3)), (blocks == 12).mean(axis=(1, 3))


def flood_global():
    """Worldwide model (v3) on its held-out TEST regions vs JRC seasonal water (never used in training).

    Inputs come from the cached build (FLOOD_DATA_DIR) - the same arrays the app computes."""
    import os

    import lightgbm as lgb

    from ml.flood_global.regions import TEST

    data = Path(os.environ.get("FLOOD_DATA_DIR", "flood-data")).resolve()
    mdir = BACKEND / "models/flood_global"
    booster = lgb.Booster(model_file=str(mdir / "model.txt"))
    cal = json.loads((mdir / "calibration.json").read_text())
    done = json.loads(OUT.read_text()) if OUT.exists() else {}
    out = {
        "truth": "JRC Global Surface Water seasonality (Landsat 1984-2020), >= 10% seasonal water in a ~1 km cell",
        "regions": "held-out TEST regions of backend/ml/flood_global/regions.py (never trained on)",
        "per_region": {},
    }
    all_p, all_y = [], []
    for region, (name, bbox) in TEST.items():
        z = np.load(data / f"{region}.npz")
        h, w = z["valid"].shape
        seasonal, permanent = jrc_shares(bbox, h, w)
        valid = z["valid"] & (permanent < 0.5)
        p = np.interp(booster.predict(z["X"][:, valid].T.astype("float64")), cal["x"], cal["y"])
        y = seasonal[valid] >= 0.10
        high = p >= 0.5
        row = {
            "name": name,
            "cells": int(valid.sum()),
            "jrc_flooded_share": round(float(y.mean()), 3),
            "roc_auc": round(roc_auc(p, y), 3) if 0 < y.sum() < len(y) else None,
            "high_risk_precision": round(float(y[high].mean()), 3) if high.any() else None,
            "high_risk_recall": round(float(high[y].mean()), 3) if y.any() else None,
            **graded(p, y),
        }
        out["per_region"][region] = row
        all_p.append(p)
        all_y.append(y)
        print(region, row, flush=True)
    p, y = np.concatenate(all_p), np.concatenate(all_y)
    high = p >= 0.5
    out["pooled"] = {
        "cells": int(len(p)),
        "jrc_flooded_share": round(float(y.mean()), 3),
        "roc_auc": round(roc_auc(p, y), 3),
        "high_risk_precision": round(float(y[high].mean()), 3),
        "high_risk_recall": round(float(high[y].mean()), 3),
        **graded(p, y),
    }
    out["run_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    done["flood_global"] = out
    OUT.write_text(json.dumps(done, indent=1))
    print(json.dumps(out["pooled"]))


def summary():
    """Frozen held-out results already in the repo (copied, not re-scored)."""
    v = BACKEND / "validation"
    crop = (
        json.loads((BACKEND / "models/crop_type/model_card.json").read_text())
        if (BACKEND / "models/crop_type/model_card.json").exists()
        else {}
    )
    flood = (
        json.loads((BACKEND / "models/flood_risk/metrics.json").read_text())
        if (BACKEND / "models/flood_risk/metrics.json").exists()
        else {}
    )
    cd = json.loads((v / "cdvqa-final-v1/results.json").read_text())
    done = json.loads(OUT.read_text()) if OUT.exists() else {}
    done["frozen"] = {
        "rsvqa_lr": json.loads((v / "rsvqa-lr-final-v2/results.json").read_text())["accuracy"],
        "cdvqa_test": cd["Test"].get("accuracy") if isinstance(cd.get("Test"), dict) else None,
        "cdvqa_test2": cd["Test2"].get("accuracy") if isinstance(cd.get("Test2"), dict) else None,
        "vrsbench_vqa": json.loads((v / "vrs-vqa-final-v1/results.json").read_text())["exact_match_accuracy"],
        "vrsbench_caption": json.loads((v / "vrs-caption-final-v2-deduplicated/results.json").read_text())[
            "metrics"
        ],
        "crop_type_holdout": (crop.get("metrics") or {}).get("model"),
        "flood_cv_calibrated": flood.get("lightgbm_calibrated"),
    }
    OUT.write_text(json.dumps(done, indent=1))
    print(json.dumps(done["frozen"], indent=1)[:3000])


if __name__ == "__main__":
    sys.path.insert(0, str(BACKEND))
    {"landcover": landcover, "flood": flood, "flood_global": flood_global, "summary": summary}[
        sys.argv[1] if len(sys.argv) > 1 else "summary"
    ]()
