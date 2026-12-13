"""Flood risk: statistical flood susceptibility from past flood events (seven India sample regions, model v2).

The risk grid was made by backend/ml/flood_risk (LightGBM, spatially blocked
cross-validation). Each cell holds an out-of-fold probability: it was scored by a
model that never saw the ~55 km block the cell is in. Nothing here downloads data
or runs at request time beyond cropping and summarising that grid.
"""

import base64
import io
import json
from functools import lru_cache
from pathlib import Path

import numpy as np
from fastapi import APIRouter, HTTPException
from PIL import Image
from pydantic import BaseModel, field_validator

MODEL_DIR = Path(__file__).resolve().parents[1] / "models" / "flood_risk"
RISK_MEDIUM = 0.20
RISK_HIGH = 0.50
MAX_AREA_DEG = 3.0

REGION_NAMES = {
    "assam": "Assam (Brahmaputra valley)",
    "bihar": "Bihar (Ganga and Kosi plains)",
    "kerala": "Kerala (Western Ghats coast)",
    "gujarat": "Gujarat (Saurashtra, Kutch, mainland)",
    "east_up": "Eastern Uttar Pradesh (Ghaghara and Rapti plains)",
    "west_bengal": "West Bengal (lower Ganga plain and delta)",
    "odisha": "Odisha (Mahanadi delta and coast)",
}

# Plain words for every model input: (name, unit, what a HIGH value means).
FEATURE_TEXT = {
    "elevation_m": ("Height above sea level", "m"),
    "slope_deg": ("Ground slope", "°"),
    "relief_5km_m": ("Height above the lowest ground nearby (5 km)", "m"),
    "hand_mean_m": ("Height above the nearest stream or river channel", "m"),
    "hand_low_share": ("Share of ground less than 5 m above a channel", "%"),
    "river_distance_km": ("Distance to the nearest river", "km"),
    "big_river_distance_km": ("Distance to a big river (one with very high river flow)", "km"),
    "river_upstream_area_log10_km2": ("Size of the nearby river (upstream area)", "log km²"),
    "monsoon_rain_mm": ("Usual June–September rain", "mm"),
    "cropland_share": ("Cropland share", "%"),
    "built_share": ("Built-up share", "%"),
    "tree_share": ("Tree cover share", "%"),
    "wetland_share": ("Wetland and mangrove share", "%"),
    "relief_27km_m": ("Height above the lowest ground within about 27 km", "m"),
    "below_mean_27km_m": ("Height compared with the average ground within about 27 km", "m"),
    "relief_55km_m": ("Height above the lowest ground within about 55 km", "m"),
    "below_mean_55km_m": ("Height compared with the average ground within about 55 km", "m"),
}
PERCENT_FEATURES = {"hand_low_share", "cropland_share", "built_share", "tree_share", "wetland_share"}

CAVEATS = [
    "This is a statistical risk based on where floods happened in past satellite-mapped events (2000–2018). It is not a forecast for this year.",
    "Not for insurance, legal, property or evacuation decisions. Follow IMD, CWC and your state disaster authority for warnings.",
    "Past flood maps come from MODIS satellites (250 m) and miss floods hidden by clouds or lasting under a day, so some risky places may show as low.",
    "Each cell is about 1 km. Local drains, embankments and new construction are not taken into account.",
    "Only seven sample regions of India are covered so far (Assam, Bihar, Kerala, Gujarat, eastern Uttar Pradesh, West Bengal, Odisha).",
]


class FloodAreaRequest(BaseModel):
    bbox: list[float]

    @field_validator("bbox")
    @classmethod
    def check_bbox(cls, value: list[float]) -> list[float]:
        if len(value) != 4 or not all(np.isfinite(value)):
            raise ValueError("bbox must be [west, south, east, north]")
        w, s, e, n = value
        if not (-180 <= w < e <= 180 and -90 <= s < n <= 90):
            raise ValueError("bbox must be [west, south, east, north] with west < east and south < north")
        if e - w > MAX_AREA_DEG or n - s > MAX_AREA_DEG:
            raise ValueError(f"Pick a smaller area (at most {MAX_AREA_DEG:g} degrees on each side)")
        return value


@lru_cache(maxsize=1)
def load_grid() -> dict:
    path = MODEL_DIR / "grid.npz"
    if not path.exists():
        raise HTTPException(503, "The flood-risk grid is not installed on this server.")
    with np.load(path) as z:
        return {k: z[k] for k in z.files}


@lru_cache(maxsize=1)
def load_metrics() -> dict:
    path = MODEL_DIR / "metrics.json"
    return json.loads(path.read_text()) if path.exists() else {}


def region_bbox(grid: dict, region: str) -> tuple[float, float, float, float]:
    t = grid[f"{region}_transform"]
    h, w = grid[f"{region}_prob"].shape
    return (float(t[2]), float(t[5] + h * t[4]), float(t[2] + w * t[0]), float(t[5]))


def regions() -> list[dict]:
    grid = load_grid()
    metrics = load_metrics()
    out = []
    for r in grid["regions"]:
        r = str(r)
        m = metrics.get("per_region", {}).get(r, {})
        out.append(
            {
                "id": r,
                "name": REGION_NAMES.get(r, r),
                "bbox": region_bbox(grid, r),
                "flood_events_used": m.get("flood_events_used"),
                "roc_auc": m.get("lightgbm_calibrated", {}).get("roc_auc"),
            }
        )
    return out


def model_summary() -> dict:
    m = load_metrics()
    if not m:
        return {}
    cal, base = m["lightgbm_calibrated"], m["baseline_hand_rule"]
    return {
        "model": "LightGBM (gradient boosting), calibrated with isotonic regression",
        "test": m["split"],
        "roc_auc": cal.get("roc_auc"),
        "pr_auc": cal.get("pr_auc"),
        "recall_high": cal.get("recall_high"),
        "precision_high": cal.get("precision_high"),
        "baseline_roc_auc": base.get("roc_auc"),
        "baseline_pr_auc": base.get("pr_auc"),
        "flooded_share": m.get("flooded_share"),
        # Whole regions held out (train on the others, test on this one): the honest test for new places.
        "held_out_regions": [
            {
                "id": r,
                "name": REGION_NAMES.get(r, r),
                "roc_auc": v["roc_auc"],
                "baseline_roc_auc": v["baseline_hand_auc"],
            }
            for r, v in m.get("region_transfer", {}).items()
        ],
    }


def pick_region(grid: dict, bbox: list[float]) -> tuple[str, tuple]:
    w, s, e, n = bbox
    best, best_area = None, 0.0
    for r in grid["regions"]:
        rw, rs, re_, rn = region_bbox(grid, str(r))
        area = max(0.0, min(e, re_) - max(w, rw)) * max(0.0, min(n, rn) - max(s, rs))
        if area > best_area:
            best, best_area = (str(r), (max(w, rw), max(s, rs), min(e, re_), min(n, rn))), area
    if best is None:
        names = ", ".join(REGION_NAMES.get(str(r), str(r)) for r in grid["regions"])
        raise HTTPException(404, f"Flood risk is only available for these sample regions so far: {names}.")
    return best


def overlay_png(prob: np.ndarray) -> str:
    """Colour each cell: green low, amber medium, red high, transparent where there is no data."""
    rgba = np.zeros((*prob.shape, 4), "uint8")
    p = prob.astype("float32") / 250.0
    data = prob != 255
    low, med, high = (
        data & (p < RISK_MEDIUM),
        data & (p >= RISK_MEDIUM) & (p < RISK_HIGH),
        data & (p >= RISK_HIGH),
    )
    rgba[low] = (46, 160, 67, 90)
    rgba[med] = (245, 159, 0, 170)
    rgba[high] = (220, 38, 38, 200)
    buf = io.BytesIO()
    Image.fromarray(rgba, "RGBA").save(buf, "PNG", optimize=True)
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def show_value(feature: str, value: float) -> str:
    _, unit = FEATURE_TEXT[feature]
    if feature in PERCENT_FEATURES:
        return f"{value * 100:.0f}%"
    if feature == "river_upstream_area_log10_km2":
        return f"{10 ** value:,.0f} km²" if value > 0 else "no big river"
    if feature.endswith("distance_km") and value >= 150:
        return "far away"
    return f"{value:,.0f} {unit}" if abs(value) >= 10 else f"{value:.1f} {unit}"


def reasons(grid: dict, region: str, r0: int, r1: int, c0: int, c1: int) -> list[dict]:
    """Average SHAP contribution per input over the area (stored per ~5 km block)."""
    k = int(grid["coarse"])
    contrib, fmean, count = grid[f"{region}_contrib"], grid[f"{region}_feature_mean"], grid[f"{region}_count"]
    cs = (slice(r0 // k, -(-r1 // k)), slice(c0 // k, -(-c1 // k)))
    wgt = count[cs].astype("float64")
    if wgt.sum() == 0:
        return []
    allw = count.astype("float64")
    feats = [str(f) for f in grid["features"]]
    out = []
    for j, f in enumerate(feats):
        c = np.nan_to_num(contrib[j][cs].astype("float64"))
        v = np.nan_to_num(fmean[j][cs].astype("float64"))
        area_c = float((c * wgt).sum() / wgt.sum())
        area_v = float((v * wgt).sum() / wgt.sum())
        region_v = float((np.nan_to_num(fmean[j].astype("float64")) * allw).sum() / allw.sum())
        name, _ = FEATURE_TEXT.get(f, (f, ""))
        out.append(
            {
                "feature": f,
                "label": name,
                "effect": round(area_c, 3),
                "direction": "raises" if area_c > 0 else "lowers",
                "area_value": show_value(f, area_v),
                "region_value": show_value(f, region_v),
                "text": f"{name}: {show_value(f, area_v)} here vs {show_value(f, region_v)} across the region — {'raises' if area_c > 0 else 'lowers'} risk.",
            }
        )
    out.sort(key=lambda x: -abs(x["effect"]))
    return out[:5]


def analyze_area(bbox: list[float]) -> dict:
    grid = load_grid()
    region, (w, s, e, n) = pick_region(grid, bbox)
    t = grid[f"{region}_transform"]
    prob_all = grid[f"{region}_prob"]
    h, wd = prob_all.shape
    c0 = max(0, int(np.floor((w - t[2]) / t[0])))
    c1 = min(wd, int(np.ceil((e - t[2]) / t[0])))
    r0 = max(0, int(np.floor((n - t[5]) / t[4])))
    r1 = min(h, int(np.ceil((s - t[5]) / t[4])))
    if c1 <= c0 or r1 <= r0:
        raise HTTPException(404, "The chosen area is too small. Pick a bigger area.")
    prob = prob_all[r0:r1, c0:c1]
    past = grid[f"{region}_past"][r0:r1, c0:c1]
    data = prob != 255
    n_cells = int(data.sum())
    bounds = [
        float(t[2] + c0 * t[0]),
        float(t[5] + r1 * t[4]),
        float(t[2] + c1 * t[0]),
        float(t[5] + r0 * t[4]),
    ]
    if n_cells == 0:
        raise HTTPException(
            404, "No land cells with data in this area (it may be sea or a permanent river or lake)."
        )
    p = prob[data].astype("float32") / 250.0
    high, med = p >= RISK_HIGH, (p >= RISK_MEDIUM) & (p < RISK_HIGH)
    share_high = float(high.mean())
    level = "high" if share_high >= 0.25 else "medium" if (share_high + med.mean()) >= 0.25 else "low"
    return {
        "region": region,
        "region_name": REGION_NAMES.get(region, region),
        "bounds": bounds,
        "cells": n_cells,
        "cell_km": round(float(t[0]) * 111.32, 2),
        "level": level,
        "share_high": round(share_high, 4),
        "share_medium": round(float(med.mean()), 4),
        "share_low": round(float(1 - high.mean() - med.mean()), 4),
        "mean_probability": round(float(p.mean()), 4),
        "past_flooded_share": round(float((past[data] > 0).mean()), 4),
        "overlay_png": overlay_png(prob),
        "reasons": reasons(grid, region, r0, r1, c0, c1),
        "thresholds": {"medium": RISK_MEDIUM, "high": RISK_HIGH},
        "model": model_summary(),
        "caveats": CAVEATS,
    }


router = APIRouter(prefix="/api/flood-risk", tags=["flood risk"])


@router.get("/regions")
def flood_regions():
    """Regions covered by the flood-risk grid and the model's test scores."""
    return {"regions": regions(), "model": model_summary(), "caveats": CAVEATS}


@router.post("/area")
def flood_area(request: FloodAreaRequest):
    """Risk map overlay, share of high-risk land and top reasons for one area."""
    return analyze_area(request.bbox)
