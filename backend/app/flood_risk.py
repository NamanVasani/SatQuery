"""Flood risk anywhere on land: how likely each ~1 km cell is to flood in a big flood year, and why.

Worldwide model (v3, backend/ml/flood_global): LightGBM trained on Global Flood Database flood maps
(MODIS, 2000-2018) in ten regions on six continents, with inputs read on the fly from free global maps
(backend/app/flood_features.py). Accuracy is measured on held-out regions the model never saw
(backend/models/flood_global/metrics.json and docs/MODEL_ACCURACY.md).
"""

import base64
import contextlib
import io
import json
import logging
from functools import lru_cache
from pathlib import Path

import numpy as np
from fastapi import APIRouter, HTTPException
from PIL import Image
from pydantic import BaseModel, field_validator

from . import flood_features as F
from . import box_limits, heavy_work, light_server
from .flood_risk_levels import LEVELS, level_index

log = logging.getLogger(__name__)
MODEL_DIR = Path(__file__).resolve().parents[1] / "models" / "flood_global"
MAX_AREA_DEG = 1.05  # about 110 km a side (a 100 km box at any latitude fits)

FEATURE_TEXT = {
    "slope_deg": ("Ground slope", "°"),
    "relief_5km_m": ("Height above the lowest ground within 2 km", "m"),
    "relief_15km_m": ("Height above the lowest ground within 15 km", "m"),
    "below_mean_15km_m": ("Height compared with the land around it (15 km)", "m"),
    "hand_mean_m": ("Height above the nearest stream or river", "m"),
    "hand_low_share": ("Share of ground less than 5 m above a stream or river", "%"),
    "drainage_distance_km": ("Distance to the nearest stream or river channel", "km"),
    "wet_season_rain_mm": ("Usual rain in the three wettest months", "mm"),
    "annual_rain_mm": ("Usual rain in a year", "mm"),
    "cropland_share": ("Cropland share", "%"),
    "built_share": ("Built-up share", "%"),
    "tree_share": ("Tree cover share", "%"),
    "wetland_share": ("Wetland and mangrove share", "%"),
}
PERCENT_FEATURES = {"hand_low_share", "cropland_share", "built_share", "tree_share", "wetland_share"}

CAVEATS = [
    "This is a statistical risk learnt from where big floods happened in satellite flood maps from 2000 to 2018. It is not a forecast for this year.",
    "Not for insurance, legal, property or evacuation decisions. Follow your national weather and disaster authority for warnings.",
    "The flood maps it learnt from (MODIS, 250 m) miss floods under cloud, in towns and under forest, and short flash floods, so risk in cities, forests and steep valleys is understated.",
    "Each cell is about 1 km. Local drains, embankments, dams and new construction are not taken into account.",
    "It learnt from big river floodplains on six continents. It is weakest for coastal storm surge, flash floods in mountains, big tropical wetland plains and very dry regions.",
]


class FloodAreaRequest(BaseModel):
    bbox: list[float]

    @field_validator("bbox")
    @classmethod
    def check_bbox(cls, value: list[float]) -> list[float]:
        if len(value) != 4 or not all(np.isfinite(value)):
            raise ValueError("bbox must be [west, south, east, north]")
        w, s, e, n = value
        if not (-180 <= w < e <= 180 and -60 <= s < n <= 75):
            raise ValueError(
                "Pick an area on land between 60° south and 75° north (west < east, south < north)."
            )
        # The light server measures the box on the ground, as the page does, so 100 km works far from the equator too.
        too_wide = box_limits.too_big(w, s, e, n, MAX_AREA_DEG) if light_server.on() else e - w > MAX_AREA_DEG
        if too_wide or n - s > MAX_AREA_DEG:
            raise ValueError("Pick a smaller area (at most about 100 km on each side).")
        return value


@lru_cache(maxsize=1)
def load_model():
    import lightgbm as lgb

    path = MODEL_DIR / "model.txt"
    if not path.exists():
        raise HTTPException(503, "The flood-risk model is not installed on this server.")
    cal = json.loads((MODEL_DIR / "calibration.json").read_text())
    return lgb.Booster(model_file=str(path)), np.array(cal["x"]), np.array(cal["y"])


@lru_cache(maxsize=1)
def load_metrics() -> dict:
    path = MODEL_DIR / "metrics.json"
    return json.loads(path.read_text()) if path.exists() else {}


def model_summary() -> dict:
    m = load_metrics()
    if not m:
        return {}
    test = m.get("held_out_test", {})
    aucs = sorted(v["roc_auc"] for v in test.values() if v.get("roc_auc") is not None)
    return {
        "model": "LightGBM (gradient boosting), calibrated with isotonic regression, trained on 10 regions on 6 continents",
        "roc_auc_median": aucs[len(aucs) // 2] if aucs else None,
        "roc_auc_range": [aucs[0], aucs[-1]] if aucs else None,
        "held_out_regions": [
            {
                "id": r,
                "name": v["name"],
                "roc_auc": v.get("roc_auc"),
                "baseline_roc_auc": v.get("baseline_hand_roc_auc"),
            }
            for r, v in test.items()
        ],
    }


def overlay_png(level: np.ndarray, data: np.ndarray) -> str:
    """Raw base64 PNG: one colour per level, transparent where there is no data (sea, permanent water)."""
    rgba = np.zeros((*level.shape, 4), "uint8")
    for i, lv in enumerate(LEVELS):
        rgba[data & (level == i)] = lv["colour"]
    # Full HD on the longest side, each 1 km cell a crisp block (nearest neighbour, no blur).
    scale = 1920 / max(level.shape)
    size = (max(1, round(level.shape[1] * scale)), max(1, round(level.shape[0] * scale)))
    img = Image.fromarray(rgba, "RGBA").resize(size, Image.NEAREST)
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return base64.b64encode(buf.getvalue()).decode()


def show_value(feature: str, value: float) -> str:
    _, unit = FEATURE_TEXT[feature]
    if feature in PERCENT_FEATURES:
        return f"{value * 100:.0f}%"
    if feature == "drainage_distance_km" and value >= F.MAX_DRAIN_KM - 0.5:
        return f"over {F.MAX_DRAIN_KM:.0f} km"
    return f"{value:,.0f} {unit}" if abs(value) >= 10 else f"{value:.1f} {unit}"


def reasons(contrib: np.ndarray, X: np.ndarray, typical: dict) -> list[dict]:
    """Average contribution of each input over the area (SHAP values from LightGBM)."""
    out = []
    for j, f in enumerate(F.FEATURES):
        col = X[:, j]
        if not np.isfinite(col).any():
            continue
        c = float(contrib[:, j].mean())
        ref = typical.get(f)
        out.append(
            {
                "feature": f,
                "label": FEATURE_TEXT[f][0],
                "effect": round(c, 3),
                "direction": "raises" if c > 0 else "lowers",
                "area_value": show_value(f, float(np.nanmean(col))),
                "region_value": show_value(f, ref) if ref is not None else "",
            }
        )
    out.sort(key=lambda x: -abs(x["effect"]))
    return out[:5]


MEANING = {
    "very_high": "Large parts of this area are low, flat land next to rivers that flooded in past big floods. "
    "Expect water here in a big flood year.",
    "high": "A good part of this area is low ground near rivers. It is likely to get water in a big flood year, "
    "though not every year.",
    "medium": "Some low-lying parts could flood in a big flood year; most of the area usually stays dry.",
    "low": "Mostly raised or well-drained ground. Small low spots near streams can still get water.",
    "very_low": "Mostly high, sloping or dry ground. River flooding is unlikely here (flash floods and blocked "
    "drains are not covered).",
}


def area_level(shares: dict) -> str:
    """The highest level that, together with the levels above it, covers a quarter of the land."""
    cum = 0.0
    for lv in reversed(LEVELS):
        cum += shares[lv["id"]]
        if cum >= 0.25:
            return lv["id"]
    return "very_low"


def area_title(level: str, shares: dict) -> str:
    """Headline for the whole area. Names a significant high-risk share even when most land is safe
    (e.g. "Mostly very low risk, but 14% is very high"), so the headline never hides a dangerous part."""
    label = next(lv["label"] for lv in LEVELS if lv["id"] == level)
    if level in ("high", "very_high"):
        return f"{label} flood risk"
    very_high = shares.get("very_high", 0.0)
    high_or_more = very_high + shares.get("high", 0.0)
    if very_high >= 0.05:
        return f"Mostly {label.lower()} risk, but {very_high * 100:.0f}% is very high"
    if high_or_more >= 0.10:
        return f"Mostly {label.lower()} risk, but {high_or_more * 100:.0f}% is high or very high"
    return f"{label} flood risk"


def _analyze(bbox: tuple) -> dict:
    booster, cx, cy = load_model()
    feats = F.build(bbox)
    X3, land = feats["X"], feats["land"]
    if land.sum() == 0:
        raise HTTPException(
            404, "No land with data in this area (it may be sea, or outside the free maps' coverage)."
        )
    rows = X3[:, land].T.astype("float64")
    prob = np.interp(booster.predict(rows), cx, cy)
    # The reasons are an average over the area; on the light server over evenly spread cells (it is the slow part).
    step = max(1, len(rows) // light_server.REASON_CELLS) if light_server.on() else 1
    contrib = booster.predict(rows[::step], pred_contrib=True)[:, :-1]
    idx = level_index(prob)
    level_map = np.full(land.shape, -1)
    level_map[land] = idx
    shares = {lv["id"]: round(float((idx == i).mean()), 4) for i, lv in enumerate(LEVELS)}
    level = area_level(shares)
    typical = dict(zip(F.FEATURES, load_metrics().get("train_feature_median", [])))
    t = feats["transform"]
    h, w = land.shape
    return {
        "bounds": [float(t[2]), float(t[5] + h * t[4]), float(t[2] + w * t[0]), float(t[5])],
        "cells": int(land.sum()),
        "cell_km": round(float(t[0]) * 111.32, 2),
        "level": level,
        "level_label": next(lv["label"] for lv in LEVELS if lv["id"] == level),
        "title": area_title(level, shares),
        "levels": [
            {
                "id": lv["id"],
                "label": lv["label"],
                "from": lv["from"],
                "share": shares[lv["id"]],
                "colour": "#%02x%02x%02x" % lv["colour"][:3],
            }
            for lv in LEVELS
        ],
        "headline": f"{(shares['high'] + shares['very_high']) * 100:.0f}% of the land is high or very high risk.",
        "meaning": MEANING[level],
        "mean_probability": round(float(prob.mean()), 4),
        "overlay_png": overlay_png(level_map, level_map >= 0),
        "reasons": reasons(contrib, rows, typical),
        "model": model_summary(),
        "caveats": CAVEATS,
    }


_ANSWERS = heavy_work.KeptAnswers(40)


def _cached(key: tuple) -> dict:
    kept = _ANSWERS.get(key)
    if kept is None:
        kept = _analyze(key)
        heavy_work.check_whole()
        _ANSWERS.put(key, kept)
    return kept


def analyze_area(bbox: list[float]) -> dict:
    try:
        return _cached(F.snap(bbox))
    except HTTPException:
        raise
    except Exception as exc:  # network trouble reading the free maps
        log.exception("Flood risk failed for %s", bbox)
        raise HTTPException(
            503, "The free elevation and land maps could not be read just now. Please try again in a minute."
        ) from exc


router = APIRouter(prefix="/api/flood-risk", tags=["flood risk"])


@router.get("/model")
def flood_model():
    """The model's honest test scores and limits."""
    return {
        "model": model_summary(),
        "caveats": CAVEATS,
        "levels": [{"id": lv["id"], "label": lv["label"], "from": lv["from"]} for lv in LEVELS],
    }


@router.post("/area")
async def flood_area(request: FloodAreaRequest):
    """Risk map overlay, share of land per risk level and top reasons for one area anywhere on land."""
    with contextlib.suppress(Exception):  # a wrong box gets its message from analyze_area below
        if (kept := _ANSWERS.get(F.snap(request.bbox))) is not None:
            return kept
    async with heavy_work.slot(queue=heavy_work.LIGHT):
        return await heavy_work.in_thread(analyze_area, request.bbox)


@router.get("/season")
def rainy_season(lon: float, lat: float):
    """The place's usual rain per month (WorldClim 1970-2000), its wettest and driest three months."""
    if not (-180 <= lon <= 180 and -90 <= lat <= 90):
        raise HTTPException(422, "Give a longitude between -180 and 180 and a latitude between -90 and 90.")
    rain = F.monthly_rain(lon, lat)
    if rain is None:
        raise HTTPException(404, "No rain record for this point (it may be open sea).")
    wet, dry = F.wettest_months(rain), F.driest_months(rain)
    total = sum(rain)
    wet_share = sum(rain[m - 1] for m in wet) / total if total > 0 else 0
    return {
        "monthly_rain_mm": [round(v) for v in rain],
        "wet_months": wet,
        "dry_months": dry,
        "annual_rain_mm": round(total),
        "wet_share": round(wet_share, 3),
        "seasonal": total >= 100 and wet_share >= 0.4,
        "source": "WorldClim 2.1 monthly rain, 1970-2000 average (about 18 km cells)",
    }
