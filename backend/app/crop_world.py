"""Which crop grows here? A worldwide crop-type map for a field or a farming area (up to ~30 km).

How it works (same code for training in eval/crop_world/ and for the live page, so they cannot drift):

1. Twelve monthly Sentinel-2 pictures of the box (app/farm_series: one clear scene per month, free archives).
2. Only cropland pixels are classified (ESA WorldCover 2021 cropland). A single field is classified as drawn.
3. Each pixel's 12 monthly greenness (NDVI) and leaf-moisture (NDMI) values are put in calendar order
   (shifted by 6 months south of the equator, so "summer" means the same thing everywhere), gaps filled
   between clear months, and summarised (peak month, season length, how green, how many seasons).
4. The local crop mix from the CROPGRIDS 2020 world crop maps (~28 km squares) is added as a hint: a maize
   curve in Iowa and a maize curve in Mali look different, but both places grow a lot of maize.
5. A LightGBM model trained on field labels from 26 countries on 5 continents gives each pixel crop probabilities;
   they are multiplied by the local crop mix (crops nobody grows nearby drop out) and calibrated on held-out tests,
   separately for places near the training fields and places far from them (model card "calibration").
6. Below the calibrated threshold, or with too few clear months, the answer is "not sure" plus the top 3 crops.

Accuracy is measured on whole countries the model never saw (docs/MODEL_ACCURACY.md).
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import math
import time
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path

import numpy as np

from . import heavy_work

MODEL_DIR = Path(__file__).resolve().parents[1] / "models" / "crop_world"
CLASSES = [
    "maize",
    "wheat_barley",
    "rice",
    "soybean",
    "cotton",
    "sugarcane",
    "rapeseed",
    "millet_sorghum",
    "other_crop",
    "grass_fallow",
]
LABELS = {
    "maize": "Maize (corn)",
    "wheat_barley": "Wheat, barley or other small grain",
    "rice": "Rice",
    "soybean": "Soybean",
    "cotton": "Cotton",
    "sugarcane": "Sugarcane",
    "rapeseed": "Rapeseed, canola or mustard",
    "millet_sorghum": "Millet or sorghum",
    "other_crop": "Other crop (vegetables, pulses, potatoes, sugar beet, sunflower, orchards ...)",
    "grass_fallow": "Grass, pasture or fallow (no field crop)",
}
SHORT = {
    "maize": "Maize",
    "wheat_barley": "Wheat / barley",
    "rice": "Rice",
    "soybean": "Soybean",
    "cotton": "Cotton",
    "sugarcane": "Sugarcane",
    "rapeseed": "Rapeseed / mustard",
    "millet_sorghum": "Millet / sorghum",
    "other_crop": "Other crop",
    "grass_fallow": "Grass / fallow",
}
COLOURS = {
    "maize": (232, 89, 12),
    "wheat_barley": (214, 170, 38),
    "rice": (28, 126, 214),
    "soybean": (47, 158, 68),
    "cotton": (190, 75, 219),
    "sugarcane": (12, 166, 120),
    "rapeseed": (250, 220, 40),
    "millet_sorghum": (156, 102, 68),
    "other_crop": (134, 142, 150),
    "grass_fallow": (196, 220, 170),
}
UNSURE_COLOUR = (60, 60, 60)
MIN_CONFIDENCE = 0.45
MIN_CLEAR_MONTHS = 4
# Crop groups of the local-mix hint: CROPGRIDS layers (crop atlas keys) per class.
PRIOR_GROUPS = {
    "maize": ["maize"],
    "wheat_barley": ["wheat", "barley", "oats", "rye"],
    "rice": ["rice"],
    "soybean": ["soybean"],
    "cotton": ["cotton"],
    "sugarcane": ["sugarcane"],
    "rapeseed": ["mustard"],
    "millet_sorghum": ["bajra_millets", "jowar"],
}
PRIOR_CELL = 0.25  # degrees (about 28 km): the local crop mix, not the field itself


# ------------------------------------------------------------------ features


def calendar_order(months: list[str], lat: float) -> np.ndarray:
    """Column order that puts the 12 monthly values in calendar order (Jan..Dec; Jul..Jun south of the equator)."""
    shift = 6 if lat < 0 else 0
    slot = [((int(m[5:7]) - 1 - shift) % 12) for m in months]
    order = np.argsort(slot)
    return order


def fill_gaps(values: np.ndarray) -> np.ndarray:
    """Fill cloudy months (NaN) by circular linear interpolation between clear months. values: (n, 12)."""
    out = values.copy()
    x = np.arange(12)
    for i in np.nonzero(~np.isfinite(values).all(axis=1))[0]:
        row = values[i]
        ok = np.isfinite(row)
        if ok.sum() == 0:
            continue
        xs = np.concatenate([x[ok] - 12, x[ok], x[ok] + 12])
        ys = np.tile(row[ok], 3)
        out[i] = np.interp(x, xs, ys)
    return out


FEATURE_NAMES = (
    [f"ndvi_m{m:02d}" for m in range(1, 13)]
    + [f"ndmi_m{m:02d}" for m in range(1, 13)]
    + [
        "ndvi_max",
        "ndvi_min",
        "ndvi_mean",
        "ndvi_amp",
        "peak_sin",
        "peak_cos",
        "green_months",
        "seasons",
        "ndmi_mean",
        "ndmi_at_peak",
        "rise",
        "fall",
        "clear_months",
        "abs_lat",
    ]
    + [f"prior_{c}" for c in PRIOR_GROUPS]
    + ["prior_total"]
)


def features(
    ndvi: np.ndarray, ndmi: np.ndarray, months: list[str], lat: np.ndarray, priors: np.ndarray
) -> np.ndarray:
    """Feature rows for n pixels. ndvi/ndmi: (n, 12) in the order of `months`; lat: (n,); priors: (n, 9)."""
    n = len(ndvi)
    lat = np.broadcast_to(np.asarray(lat, dtype="float32"), (n,))
    clear = np.isfinite(ndvi).sum(axis=1).astype("float32")
    north = calendar_order(months, 1.0)
    south = calendar_order(months, -1.0)
    v = np.where((lat < 0)[:, None], ndvi[:, south], ndvi[:, north])
    m = np.where((lat < 0)[:, None], ndmi[:, south], ndmi[:, north])
    v, m = fill_gaps(v), fill_gaps(m)
    v, m = np.nan_to_num(v, nan=0.0), np.nan_to_num(m, nan=0.0)
    peak = v.argmax(axis=1)
    vmax, vmin = v.max(axis=1), v.min(axis=1)
    half = vmin + 0.5 * (vmax - vmin)
    above = v >= half[:, None]
    # Seasons: number of separate runs of green months (circular).
    starts = above & ~np.roll(above, 1, axis=1)
    seasons = np.where(above.all(axis=1), 1, starts.sum(axis=1))
    steps = np.diff(np.concatenate([v, v[:, :1]], axis=1), axis=1)
    rows = np.arange(n)
    out = np.column_stack(
        [
            v,
            m,
            vmax,
            vmin,
            v.mean(axis=1),
            vmax - vmin,
            np.sin(2 * np.pi * peak / 12),
            np.cos(2 * np.pi * peak / 12),
            (v >= 0.5).sum(axis=1),
            seasons,
            m.mean(axis=1),
            m[rows, peak],
            steps.max(axis=1),
            -steps.min(axis=1),
            clear,
            np.abs(lat),
            priors,
        ]
    )
    return out.astype("float32")


# ------------------------------------------------------------------ local crop mix (CROPGRIDS)


@lru_cache(maxsize=1)
def prior_grids() -> np.ndarray:
    """(9, rows, cols) hectares per km² of each crop group on 0.25° squares, last layer = all crops of the groups."""
    data = np.load(MODEL_DIR / "priors.npz")
    return data["priors"].astype("float32") / 10.0


def priors_at(lon: np.ndarray, lat: np.ndarray) -> np.ndarray:
    grids = prior_grids()
    rows = np.clip(((90 - np.asarray(lat)) / PRIOR_CELL).astype(int), 0, grids.shape[1] - 1)
    cols = np.clip(((np.asarray(lon) + 180) / PRIOR_CELL).astype(int), 0, grids.shape[2] - 1)
    return np.log1p(grids[:, rows, cols].T)


def build_priors(out: Path) -> None:
    """Offline: the 0.25° crop-group grids from the crop atlas' 0.05° CROPGRIDS grids (scripts use only)."""
    from . import crop_atlas

    layers = []
    for group in PRIOR_GROUPS.values():
        total = None
        for key in group:
            grid = crop_atlas.fine_grid(key)
            total = grid if total is None else total + grid
        coarse = total.reshape(720, 5, 1440, 5).mean(axis=(1, 3))
        layers.append(coarse)
    layers.append(np.sum(layers, axis=0))
    stacked = np.clip(np.round(np.array(layers) * 10), 0, 65535).astype("uint16")
    out.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(out, priors=stacked)


# ------------------------------------------------------------------ model


class ModelMissing(RuntimeError):
    pass


@lru_cache(maxsize=1)
def load_model():
    card_path = MODEL_DIR / "model_card.json"
    if not card_path.is_file():
        raise ModelMissing("The worldwide crop model files are missing (backend/models/crop_world).")
    card = json.loads(card_path.read_text())
    raw = (MODEL_DIR / card["model_file"]).read_bytes()
    if hashlib.sha256(raw).hexdigest() != card["model_sha256"]:
        raise ModelMissing("The worldwide crop model failed its integrity check.")
    import lightgbm as lgb

    return lgb.Booster(model_str=raw.decode()), card


PREDICT_THREADS = 2


def predict(rows: np.ndarray) -> np.ndarray:
    booster, _ = load_model()
    return booster.predict(rows, num_threads=PREDICT_THREADS)


# ------------------------------------------------------------------ honesty: local crop mix, calibration, "not sure"

# Defaults; the trained values are stored in the model card (chosen on countries left out of training).
FUSION = {"power": 1.5, "other": 0.25, "eps": 0.05}
NEAR_KM = 300  # closer than this to a surveyed training field = "known area"; farther = "new area"
MIN_CLEAR_FOR_ANSWER = 6  # fewer clear months than this: never name one crop


def local_share(prior_rows: np.ndarray, other: float) -> np.ndarray:
    """(n, classes) share of each crop in the local crop mix (CROPGRIDS); other crop / grass get a fixed share."""
    ha = np.expm1(prior_rows[:, : len(PRIOR_GROUPS)])
    share = ha / (ha.sum(axis=1, keepdims=True) + 1e-6)
    out = np.zeros((len(prior_rows), len(CLASSES)), dtype="float64")
    for i, group in enumerate(PRIOR_GROUPS):
        out[:, CLASSES.index(group)] = share[:, i]
    out[:, CLASSES.index("other_crop")] = other
    out[:, CLASSES.index("grass_fallow")] = other
    return out


def fuse(probs: np.ndarray, prior_rows: np.ndarray, power: float, other: float, eps: float) -> np.ndarray:
    """Model probabilities times the local crop mix: crops almost nobody grows here become unlikely."""
    q = probs * (local_share(prior_rows, other) + eps) ** power
    return q / q.sum(axis=1, keepdims=True)


def temper(probs: np.ndarray, temperature: float) -> np.ndarray:
    """Temperature scaling: makes "70 % likely" right about 70 % of the time on held-out countries."""
    logits = np.log(np.clip(probs, 1e-9, 1.0)) / temperature
    logits -= logits.max(axis=1, keepdims=True)
    e = np.exp(logits)
    return e / e.sum(axis=1, keepdims=True)


def nearest_training(lon: float, lat: float, card: dict) -> tuple[float, str | None]:
    """(km to the nearest surveyed training box, its country code)."""
    best = (math.inf, None)
    for b in card.get("training_boxes") or []:
        d = distance_km((lon, lat), (b[0], b[1]))
        if d < best[0]:
            best = (d, b[2] if len(b) > 2 else None)
    return best


def near_training(lon: float, lat: float, card: dict) -> bool:
    return nearest_training(lon, lat, card)[0] <= card.get("near_km", NEAR_KM)


def reliability(lon: float, lat: float, card: dict) -> dict | None:
    """Held-out numbers that fit this place: the nearest training country's own new-area test when near,
    else the average over countries left out of training."""
    km, code = nearest_training(lon, lat, card)
    if km <= card.get("near_km", NEAR_KM) and code in (card.get("per_country") or {}):
        c = card["per_country"][code]["new_place_same_country"]
        return {
            "accuracy": c["accuracy"],
            "top3_accuracy": c["top3_accuracy"],
            "answered_share": c["answered_share"],
            "answered_accuracy": c["answered_accuracy"],
            "country": card["per_country"][code]["name"],
        }
    summary = ((card.get("calibration") or {}).get("far") or {}).get("summary")
    return {**summary, "country": None} if summary else None


def calibrated(
    raw: np.ndarray, prior_rows: np.ndarray, card: dict, near: bool, country: str | None = None
) -> tuple[np.ndarray, float]:
    """(calibrated probabilities, answer threshold) for this place's regime (known area / new area).

    Near a training country that has its own held-out threshold (model card, v3), that one is used: the model is
    sure more often where it has proved reliable, and less often where it has not."""
    fusion = card.get("fusion", FUSION)
    probs = fuse(raw, prior_rows, fusion["power"], fusion["other"], fusion["eps"])
    regime = (card.get("calibration") or {}).get("near" if near else "far") or {}
    threshold = regime.get("threshold", MIN_CONFIDENCE)
    if near and country:
        threshold = (regime.get("country_thresholds") or {}).get(country, threshold)
    return temper(probs, regime.get("temperature", 1.0)), threshold


# ------------------------------------------------------------------ pictures


def map_png(classes: np.ndarray, sure: np.ndarray, valid: np.ndarray, full_hd: int = 1920) -> str:
    """Full HD crop map (sharp squares): crop colours, dark grey = not sure, clear = not farmland / no data."""
    h, w = classes.shape
    rgba = np.zeros((h, w, 4), dtype="uint8")
    for k, name in enumerate(CLASSES):
        sel = valid & sure & (classes == k)
        rgba[sel] = (*COLOURS[name], 225)
    rgba[valid & ~sure] = (*UNSURE_COLOUR, 150)
    from PIL import Image

    image = Image.fromarray(rgba, "RGBA").resize((full_hd, max(1, round(full_hd * h / w))), Image.NEAREST)
    buf = io.BytesIO()
    image.save(buf, "PNG", optimize=True)
    return base64.b64encode(buf.getvalue()).decode()


def month_label(month: str) -> str:
    import calendar

    return f"{calendar.month_abbr[int(month[5:7])]} {month[:4]}"


def incomplete_note(late: list[str], no_land_map: bool) -> str:
    notes = []
    if late:
        names = ", ".join(month_label(m) for m in late)
        notes.append(
            f"The satellite service was slow, so {names} could not be read in time and was left out."
        )
    if no_land_map:
        notes.append("The farmland map could not be read, so towns and forest in the box were not left out.")
    return " ".join([*notes, "Try again in a few minutes for the full answer."]) if notes else ""


def season_text(curve: list[float], months: list[str]) -> str:
    """Plain words for when the median farmland of the box was green."""
    v = np.array(curve, dtype=float)
    if not np.isfinite(v).any():
        return ""
    peak = int(np.nanargmax(v))
    green = [months[i] for i in range(len(v)) if np.isfinite(v[i]) and v[i] >= max(0.45, np.nanmax(v) - 0.2)]
    if not green:
        return ""
    first, last = month_label(green[0]), month_label(green[-1])
    span = f"it was green only in {first}" if first == last else f"it was green from {first} to {last}"
    return f"The farmland here was greenest in {month_label(months[peak])} (greenness {v[peak]:.2f}); {span}."


def distance_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat = math.radians((a[1] + b[1]) / 2)
    return math.hypot((a[0] - b[0]) * 111.32 * math.cos(lat), (a[1] - b[1]) * 110.574)


# ------------------------------------------------------------------ the live answer for one box

FIELD_ONLY_BELOW_M = 2500
# Twelve months of pictures: a grid of at most 300 x 300 keeps a 30 km area at ~25 s on a ~1 MB/s link
# (10 km -> 33 m squares, 30 km -> 100 m squares; a field stays at 10 m).
# Months still downloading after this are left out (filled from their neighbours), so one slow archive tile
# cannot hold the answer for a minute (seen: 95 s for a 1 km farm in Argentina).
READ_BUDGET_S = 22
MAX_SIDE_PX = 300  # smaller boxes are one field / farm: classified as drawn, no farmland map needed


def box_side_m(bbox) -> float:
    west, south, east, north = bbox
    lat = math.radians((south + north) / 2)
    return max((east - west) * 111_320 * math.cos(lat), (north - south) * 110_574)


class SlowArchive(RuntimeError):
    """Too few months could be read in time to say anything about the crops: never "no crop"."""


SLOW_ARCHIVE = (
    "The free satellite service is slow right now: only {read} of 12 months arrived in time, too few to name a crop. "
    "This is not a result about your field. Please try again in a minute; the months already read are kept, so the "
    "next try is faster."
)


def classify_box(bbox, end, cropland_mask=None, pictures=None) -> dict:
    """Crop map, crop shares and the centre field's answer for a box. `end` is the last day of the 12 months.

    cropland_mask(bbox, w, h) -> bool array | None and pictures (from farm_series) can be injected by tests."""

    from . import farm_series

    booster, card = load_model()
    started = time.monotonic()
    area_mode = box_side_m(bbox) > FIELD_ONLY_BELOW_M
    farmland = None
    if pictures is None:
        # The farmland map is read at the same time as the twelve months (it was read after them: +2-4 s).
        gw, gh, _ = farm_series.grid_for(bbox, MAX_SIDE_PX)
        with ThreadPoolExecutor(max_workers=1) as side:
            mask_job = (
                side.submit(heavy_work.carry(cropland_mask), bbox, gw, gh)
                if (area_mode and cropland_mask)
                else None
            )
            pictures, w, h, pixel, provider = farm_series.monthly_pictures(
                bbox, end, 12, 80, 0.5, max_side=MAX_SIDE_PX, budget_s=READ_BUDGET_S
            )
            farmland = mask_job.result() if mask_job else None
    else:
        pictures, w, h, pixel, provider = pictures
        farmland = cropland_mask(bbox, w, h) if (area_mode and cropland_mask) else None
    fetched = time.monotonic()
    months = [p.month for p in pictures]
    ndvi = np.full((h, w, 12), np.nan, dtype="float32")
    ndmi = np.full((h, w, 12), np.nan, dtype="float32")
    for k, pic in enumerate(pictures):
        if pic.ndvi is None:
            continue
        ndvi[..., k] = np.where(pic.mask, pic.ndvi, np.nan)
        ndmi[..., k] = np.where(pic.mask, pic.ndmi, np.nan)
    clear = np.isfinite(ndvi).sum(axis=2)
    late = [p.month for p in pictures if p.late]
    # With months still unread, a field that has too few clear months to answer might have had enough.
    if late and float(np.median(clear)) < MIN_CLEAR_FOR_ANSWER:
        raise SlowArchive(SLOW_ARCHIVE.format(read=12 - len(late)))
    no_land_map = area_mode and cropland_mask is not None and farmland is None
    valid = clear >= MIN_CLEAR_MONTHS
    if farmland is not None:
        valid &= farmland
    west, south, east, north = bbox
    lons = west + (np.arange(w) + 0.5) * (east - west) / w
    lats = north - (np.arange(h) + 0.5) * (north - south) / h
    lon_grid, lat_grid = np.meshgrid(lons, lats)
    classes = np.full((h, w), -1, dtype="int16")
    conf = np.zeros((h, w), dtype="float32")
    probs_all = None
    km, near_country = nearest_training((west + east) / 2, (south + north) / 2, card)
    near = km <= card.get("near_km", NEAR_KM)
    threshold = MIN_CONFIDENCE
    if valid.any():
        idx = np.nonzero(valid)
        prior_rows = priors_at(lon_grid[idx], lat_grid[idx])
        rows = features(
            ndvi[idx].reshape(-1, 12), ndmi[idx].reshape(-1, 12), months, lat_grid[idx], prior_rows
        )
        probs_all, threshold = calibrated(predict(rows), prior_rows, card, near, near_country)
        classes[idx] = probs_all.argmax(axis=1)
        conf[idx] = probs_all.max(axis=1)
    sure = conf >= threshold
    weights = np.cos(np.radians(lat_grid))
    total = float((weights * valid).sum())
    shares = []
    if total > 0:
        for k, name in enumerate(CLASSES):
            share = float((weights * (valid & sure & (classes == k))).sum()) / total
            if share >= 0.005:  # under half a percent would show as "0%"
                shares.append(
                    {
                        "class": name,
                        "label": LABELS[name],
                        "short": SHORT[name],
                        "share": round(share, 4),
                        "colour": "#%02x%02x%02x" % COLOURS[name],
                    }
                )
        shares.sort(key=lambda s: -s["share"])
        unsure_share = float((weights * (valid & ~sure)).sum()) / total
    else:
        unsure_share = 0.0
    # The centre field: median probabilities of the 3 x 3 pixels around the centre (or the whole small box).
    centre = None
    if probs_all is not None:
        cy, cx = h // 2, w // 2
        r = 1 if area_mode else max(h, w)
        sel = np.zeros((h, w), bool)
        sel[max(0, cy - r) : cy + r + 1, max(0, cx - r) : cx + r + 1] = True
        flat = np.zeros((h, w), dtype=int) - 1
        flat[np.nonzero(valid)] = np.arange(valid.sum())
        picks = flat[sel & valid]
        if len(picks):
            p = probs_all[picks].mean(axis=0)
            order = np.argsort(-p)
            tested = set(card.get("tested_classes", CLASSES))
            centre_clear = int(np.median(clear[sel & valid]))
            reasons = []
            if p[order[0]] < threshold:
                reasons.append("low_confidence")
            if not near:
                reasons.append("far_from_training")
            if centre_clear < MIN_CLEAR_FOR_ANSWER:
                reasons.append("few_clear_months")
            answer = p[order[0]] >= threshold and centre_clear >= MIN_CLEAR_FOR_ANSWER
            centre = {
                "confidence": round(float(p[order[0]]), 4),
                "top3": [
                    {
                        "class": CLASSES[i],
                        "label": LABELS[CLASSES[i]],
                        "short": SHORT[CLASSES[i]],
                        "probability": round(float(p[i]), 4),
                    }
                    for i in order[:3]
                ],
                "top3_probability": round(float(p[order[:3]].sum()), 4),
                "reasons": [] if answer else reasons,
                "clear_months": centre_clear,
                "probabilities": [
                    {
                        "class": CLASSES[i],
                        "label": LABELS[CLASSES[i]],
                        "short": SHORT[CLASSES[i]],
                        "probability": round(float(p[i]), 4),
                        "tested": CLASSES[i] in tested,
                    }
                    for i in order
                ],
                "sure": bool(answer),
                "curve": [
                    round(float(np.nanmedian(ndvi[..., k][sel & valid])), 3)
                    if np.isfinite(ndvi[..., k][sel & valid]).any()
                    else None
                    for k in range(12)
                ],
            }
    curve = [
        round(float(np.nanmedian(ndvi[..., k][valid])), 3)
        if valid.any() and np.isfinite(ndvi[..., k][valid]).any()
        else None
        for k in range(12)
    ]
    mix = priors_at(np.array([(west + east) / 2]), np.array([(south + north) / 2]))[0]
    local = sorted(
        ((SHORT[c], float(np.expm1(mix[i]))) for i, c in enumerate(PRIOR_GROUPS)), key=lambda kv: -kv[1]
    )
    return {
        "bbox": list(bbox),
        "months": months,
        "month_labels": [month_label(m) for m in months],
        "pictures": [
            {
                "month": p.month,
                "date": p.day.isoformat() if p.day else None,
                "scene_id": p.scene_id,
                "clear_share": None if p.mask is None else round(float(p.mask.mean()), 3),
            }
            for p in pictures
        ],
        "pixel_size_m": round(pixel, 1),
        "area_mode": area_mode,
        "farmland_share": None if farmland is None else round(float(farmland.mean()), 3),
        "classified_share": round(float(valid.mean()), 3),
        "map_png": map_png(classes, sure, valid),
        "shares": shares,
        "unsure_share": round(unsure_share, 4),
        "centre": centre,
        "curve": curve,
        "season": season_text(curve, months),
        "local_mix": [{"crop": name, "ha_per_km2": round(v, 1)} for name, v in local if v >= 0.5][:4],
        "provider": provider,
        "model_version": card.get("version"),
        "near_training": near,
        "answer_threshold": round(float(threshold), 3),
        "reliability": reliability((west + east) / 2, (south + north) / 2, card),
        # Months the satellite service did not deliver in time, and whether anything is missing at all
        # (such an answer is shown with a note and is never saved for next time).
        "missing_months": [month_label(m) for m in late],
        "incomplete": bool(late or no_land_map),
        "note": incomplete_note(late, no_land_map),
        "timings": {
            "satellite_s": round(fetched - started, 1),
            "total_s": round(time.monotonic() - started, 1),
        },
    }


# ------------------------------------------------------------------ result cache (repeats are instant)

CACHE_DIR = Path(__file__).resolve().parents[1] / "data" / "cache" / "crop_map"


# Raise when saved answers must no longer be used. 2 = answers saved before 27 Dec 2026 could come from a slow
# satellite service and wrongly say "no crop".
CACHE_VERSION = 2


def cache_key(bbox, end) -> str:
    _, card = load_model()
    raw = json.dumps([[round(float(v), 5) for v in bbox], str(end), card.get("model_sha256"), CACHE_VERSION])
    return hashlib.sha256(raw.encode()).hexdigest()[:32]


def saved_answer(bbox, end) -> dict | None:
    """The answer saved for this box and year, or None."""
    path = CACHE_DIR / f"{cache_key(bbox, end)}.json"
    if not path.is_file():
        return None
    try:
        result = json.loads(path.read_text())
        result["timings"] = {**result.get("timings", {}), "from_cache": True}
        return result
    except (OSError, ValueError):
        return None


def classify_box_cached(bbox, end, cropland_mask=None) -> dict:
    """classify_box with an on-disk answer cache: the same box and year answer instantly the second time."""
    if (saved := saved_answer(bbox, end)) is not None:
        return saved
    path = CACHE_DIR / f"{cache_key(bbox, end)}.json"
    result = classify_box(bbox, end, cropland_mask)
    heavy_work.check_whole()
    if result.get("incomplete"):
        return result
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        heavy_work.save_whole(path, lambda file: file.write(json.dumps(result).encode()))
    except OSError:
        pass
    return result
