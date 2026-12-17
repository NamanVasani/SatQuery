"""Two-date and sea radar questions from Sentinel-1 VV/VH backscatter (values in dB).

Every rule here is a standard, published-style threshold reading, not a trained
classifier. Radar speckle is reduced first with a 5 x 5 mean in linear power.

Two-date questions compare a picture near the start of the chosen dates with one
near the end (same orbit track when available, so the viewing angle matches):

* flood_change: newly dark water (VV after below -17 dB, at least 3 dB darker,
  and not already water before) and water that went away (the reverse).
* forest_loss: places that looked like forest/tall vegetation before (VH above
  -16 dB) whose VH dropped by 3 dB or more.
* new_construction: VV rose by 5 dB or more and is now very bright (above -5 dB):
  the "double bounce" of new walls and metal roofs.
* crop_activity: in field-like pixels (VH between -24 and -12 dB on either date,
  VV below -5 dB) VH rose (crops growing) or fell (harvest/ploughing) by 3 dB or more.
* surface_change: any land pixel whose VV changed by 3 dB or more (landslides,
  quarrying, flattening, also wetting and drying).

One-date sea questions (need a sea or large-lake area):

* ships: small bright objects on dark sea (pixel VV above -8 dB and at least
  10 dB brighter than the surrounding water), counted as separate objects.
* dark_slick: unusually calm patches on wind-roughened sea (at least 4 dB darker
  than the surrounding sea and VV below -21 dB), the look of oil films, but also
  of natural calm zones, algae and rain cells.
"""

from __future__ import annotations

import base64
import io

import numpy as np
from PIL import Image

LOW_VV_DB = -17.0
CHANGE_DB = 3.0
CONSTRUCTION_RISE_DB = 5.0
CONSTRUCTION_BRIGHT_DB = -5.0
FOREST_VH_DB = -16.0
FIELD_VH_DB = (-24.0, -12.0)
FIELD_VV_MAX_DB = -5.0
SHIP_VV_DB = -8.0
SHIP_CONTRAST_DB = 10.0
SEA_VV_DB = -15.0
# Wind-roughened sea is brighter in VV (often -14 to -6 dB) but stays very dark in VH, and much darker in VH
# than in VV. Land with that VV (towns, crops, trees) is brighter in VH.
ROUGH_SEA_VH_DB = -22.0
ROUGH_SEA_VV_MAX_DB = -4.0
ROUGH_SEA_RATIO_DB = 6.0
SLICK_CONTRAST_DB = 4.0
SLICK_VV_DB = -21.0
CALM_SEA_DB = -20.0
MIN_SEA_SHARE = 0.20
MAX_SHIP_PIXELS = 400  # larger bright blobs are islands, platforms or coast, not boats
# A boat is a few bright pixels in open water; along a coast, pier or dock wall most of the window around
# the "object" is land. Bright points whose 31 x 31 neighbourhood is more than this share land are coast.
SHIP_MAX_LAND_SHARE = 0.25

TWO_DATE = ("flood_change", "forest_loss", "new_construction", "crop_activity", "surface_change")
SEA = ("ships", "dark_slick")

LABELS = {
    "flood_change": "Change in water / flood extent",
    "forest_loss": "Possible forest or tall-vegetation loss",
    "new_construction": "Possible new construction",
    "crop_activity": "Crop field activity (growth or harvest)",
    "surface_change": "Ground surface change",
    "ships": "Possible ships or boats",
    "dark_slick": "Oil-slick-like calm patches at sea",
}


def to_db(linear: np.ndarray) -> np.ndarray:
    return 10 * np.log10(np.maximum(linear, 1e-6))


def to_linear(db: np.ndarray) -> np.ndarray:
    return np.power(10.0, np.asarray(db, dtype="float64") / 10.0)


def box_mean(values: np.ndarray, valid: np.ndarray, size: int) -> np.ndarray:
    """Mean of valid pixels in a size x size window (NaN where the window has none)."""
    pad = size // 2
    data = np.where(valid, values, 0.0)
    weight = valid.astype("float64")

    def window_sum(array):
        padded = np.pad(array, pad, mode="constant")
        total = padded.cumsum(0).cumsum(1)
        total = np.pad(total, ((1, 0), (1, 0)))
        return total[size:, size:] - total[:-size, size:] - total[size:, :-size] + total[:-size, :-size]

    sums, counts = window_sum(data), window_sum(weight)
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(counts > 0, sums / np.maximum(counts, 1), np.nan)


def despeckle(db: np.ndarray, valid: np.ndarray, size: int = 5) -> np.ndarray:
    """5 x 5 mean in linear power, back in dB (standard speckle reduction before change detection)."""
    return to_db(box_mean(to_linear(db), valid, size))


def change_masks(
    vv0: np.ndarray, vh0: np.ndarray, vv1: np.ndarray, vh1: np.ndarray, valid: np.ndarray
) -> dict[str, np.ndarray]:
    """Boolean maps for every two-date measurement (inputs are dB on the same grid)."""
    vv0, vh0 = despeckle(vv0, valid), despeckle(vh0, valid)
    vv1, vh1 = despeckle(vv1, valid), despeckle(vh1, valid)
    dvv, dvh = vv1 - vv0, vh1 - vh0
    ok = valid & np.isfinite(dvv) & np.isfinite(dvh)
    water0, water1 = vv0 < LOW_VV_DB, vv1 < LOW_VV_DB
    field = ((vh0 >= FIELD_VH_DB[0]) & (vh0 <= FIELD_VH_DB[1]) & (vv0 < FIELD_VV_MAX_DB)) | (
        (vh1 >= FIELD_VH_DB[0]) & (vh1 <= FIELD_VH_DB[1]) & (vv1 < FIELD_VV_MAX_DB)
    )
    land = ok & ~(water0 & water1)
    return {
        "new_water": ok & water1 & ~water0 & (dvv <= -CHANGE_DB),
        "water_gone": ok & water0 & ~water1 & (dvv >= CHANGE_DB),
        "forest_loss": ok & (vh0 > FOREST_VH_DB) & (dvh <= -CHANGE_DB) & ~water1,
        "new_construction": ok & (dvv >= CONSTRUCTION_RISE_DB) & (vv1 > CONSTRUCTION_BRIGHT_DB),
        "crop_growth": ok & field & ~water0 & ~water1 & (dvh >= CHANGE_DB),
        "crop_cut": ok & field & ~water0 & ~water1 & (dvh <= -CHANGE_DB),
        "surface_change": land & (np.abs(dvv) >= CHANGE_DB),
        "_valid": ok,
        "_field": ok & field,
    }


def _pct(value: float) -> str:
    return f"{value * 100:.1f}%"


def change_answer(
    target: str, masks: dict[str, np.ndarray], before: str, after: str
) -> tuple[str, float, dict]:
    """Plain answer, the headline share and extra numbers for a two-date question."""
    valid = masks["_valid"]
    n = max(int(valid.sum()), 1)
    share = {key: float(masks[key].sum()) / n for key in masks if not key.startswith("_")}
    between = f"between {before} and {after}"
    if target == "flood_change":
        gained, lost = share["new_water"], share["water_gone"]
        net = gained - lost
        trend = (
            "Water spread"
            if net > 0.002
            else "Water shrank"
            if net < -0.002
            else "Water extent hardly changed"
        )
        text = (
            f"{trend} {between}: newly flooded or newly wet ground (radar turned very dark) covers {_pct(gained)} "
            f"of the area, and water that went away covers {_pct(lost)}."
        )
        return text, gained, {"increase_fraction": gained, "decrease_fraction": lost}
    if target == "forest_loss":
        value = share["forest_loss"]
        text = (
            f"Radar from tall vegetation dropped sharply (VH down 3 dB or more where it looked like forest) on "
            f"{_pct(value)} of the area {between}. This is the typical signal of clearing or felling."
        )
        return text, value, {"decrease_fraction": value}
    if target == "new_construction":
        value = share["new_construction"]
        text = (
            f"Possible new construction: {_pct(value)} of the area became much brighter to radar (VV up 5 dB or more, "
            f"now very bright) {between}, the signal of new walls, roofs or metal structures."
        )
        return text, value, {"increase_fraction": value}
    if target == "crop_activity":
        grow, cut = share["crop_growth"], share["crop_cut"]
        fields = max(float(masks["_field"].sum()) / n, 1e-9)
        text = (
            f"Field activity {between}: crops growing (VH up 3 dB or more) on {_pct(grow)} of the area and harvest, "
            f"cutting or ploughing (VH down 3 dB or more) on {_pct(cut)}. Field-like ground makes up "
            f"{_pct(fields)} of the area."
        )
        return text, grow + cut, {"increase_fraction": grow, "decrease_fraction": cut}
    value = share["surface_change"]
    text = (
        f"The ground surface changed clearly to radar (VV up or down 3 dB or more) on {_pct(value)} of the land "
        f"{between}. Landslides, quarrying, earthworks and flattening show like this, but so do soil wetting and drying."
    )
    return text, value, {"change_fraction": value}


def label_blobs(mask: np.ndarray) -> list[int]:
    """Sizes of 8-connected groups of True pixels (simple flood fill; masks here are sparse)."""
    seen = np.zeros_like(mask, dtype=bool)
    sizes = []
    height, width = mask.shape
    for y, x in zip(*np.nonzero(mask)):
        if seen[y, x]:
            continue
        stack, size = [(y, x)], 0
        seen[y, x] = True
        while stack:
            cy, cx = stack.pop()
            size += 1
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    ny, nx = cy + dy, cx + dx
                    if 0 <= ny < height and 0 <= nx < width and mask[ny, nx] and not seen[ny, nx]:
                        seen[ny, nx] = True
                        stack.append((ny, nx))
        sizes.append(size)
    return sizes


def sea_masks(
    vv: np.ndarray, valid: np.ndarray, vh: np.ndarray | None = None
) -> dict[str, np.ndarray | float]:
    """Sea background, bright objects on it and calm dark patches (vv, vh in dB).

    With VH given, wind-roughened sea (bright in VV, dark in VH) also counts as water."""
    # Background from ordinary pixels only, so a big bright ship does not hide the sea around it.
    ordinary = valid & (vv <= SHIP_VV_DB)
    background = to_db(box_mean(to_linear(vv), ordinary, 31))
    calm = valid & (background < SEA_VV_DB) & np.isfinite(background)
    smooth = despeckle(vv, valid)
    water_px = smooth < SEA_VV_DB
    sea = calm
    candidates = calm
    if vh is not None:
        vh_smooth = despeckle(vh, valid)
        with np.errstate(invalid="ignore"):
            rough = (
                valid
                & (smooth < ROUGH_SEA_VV_MAX_DB)
                & (vh_smooth < ROUGH_SEA_VH_DB)
                & (smooth - vh_smooth >= ROUGH_SEA_RATIO_DB)
            )
        water_px = water_px | rough
        sea = calm | rough
        # A ship hull is bright in both channels, so it is not "rough sea" itself; the coast check below
        # (most of the 31 x 31 window must be water) keeps only bright points surrounded by sea.
        candidates = sea | (valid & (vv > SHIP_VV_DB))
    bright = candidates & (vv > SHIP_VV_DB) & (vv - background >= SHIP_CONTRAST_DB)
    landish = valid & ~water_px
    land_share = box_mean(landish.astype("float64"), valid, 31)
    bright &= np.nan_to_num(land_share, nan=1.0) <= SHIP_MAX_LAND_SHARE
    sea_level = float(np.median(background[sea])) if sea.any() else float("nan")
    slick = sea & (smooth < SLICK_VV_DB) & (smooth <= sea_level - SLICK_CONTRAST_DB)
    return {"sea": sea, "bright": bright, "slick": slick, "sea_level": sea_level}


def sea_answer(
    target: str, masks: dict, valid: np.ndarray, metres_per_pixel: float
) -> tuple[str, float, dict]:
    """Plain answer for the one-date sea questions; refuses honestly when there is not enough sea."""
    n = max(int(valid.sum()), 1)
    sea = masks["sea"]
    sea_share = float(sea.sum()) / n
    if sea_share < MIN_SEA_SHARE:
        return (
            f"Not enough open sea or large lake in this area to answer (only {_pct(sea_share)} of the pixels are "
            "open water). Move the box over a port, a coast or open sea.",
            0.0,
            {"sea_fraction": sea_share},
        )
    if target == "ships":
        sizes = [size for size in label_blobs(masks["bright"]) if size <= MAX_SHIP_PIXELS]
        count = len(sizes)
        hint = (
            " Pixels here are about "
            f"{metres_per_pixel:.0f} m wide, so boats much smaller than that are likely missed."
            if metres_per_pixel > 15
            else ""
        )
        text = (
            f"About {count} bright object{'s' if count != 1 else ''} on the water look like ships or boats "
            f"(sea and lake water make up {_pct(sea_share)} of the area).{hint}"
        )
        return text, float(sum(sizes)) / n, {"object_count": count, "sea_fraction": sea_share}
    slick_share = float(masks["slick"].sum()) / max(int(sea.sum()), 1)
    if masks["sea_level"] < CALM_SEA_DB:
        return (
            f"The sea here is almost windless (average {masks['sea_level']:.0f} dB), so calm oil-like patches cannot "
            "be told apart from the rest of the water on this date. Try another date.",
            0.0,
            {"sea_fraction": sea_share},
        )
    text = (
        f"Unusually calm, dark patches (at least {SLICK_CONTRAST_DB:.0f} dB darker than the surrounding sea) cover "
        f"{_pct(slick_share)} of the water. They look like oil films, but natural calm zones, algae and rain can look "
        "the same."
    )
    return text, slick_share, {"sea_fraction": sea_share}


CHANGE_COLOURS = {
    "flood_change": [
        ("new_water", (30, 110, 255), "Newly flooded / wet"),
        ("water_gone", (255, 170, 0), "Water gone"),
    ],
    "forest_loss": [("forest_loss", (230, 40, 40), "Vegetation radar dropped")],
    "new_construction": [("new_construction", (255, 60, 200), "Became very bright (new structures)")],
    "crop_activity": [
        ("crop_growth", (40, 200, 60), "Crops growing"),
        ("crop_cut", (230, 140, 20), "Harvest / ploughing"),
    ],
    "surface_change": [("surface_change", (255, 220, 0), "Surface changed")],
    "ships": [("bright", (255, 40, 40), "Possible ship / boat")],
    "dark_slick": [("slick", (255, 0, 220), "Calm dark patch")],
}


def findings_png(
    background_vv: np.ndarray, valid: np.ndarray, masks: dict, target: str
) -> tuple[str, list[dict]]:
    """Grey radar picture with the findings painted on top; returns (data URL, legend)."""
    grey = np.clip((np.nan_to_num(background_vv, nan=-25.0) + 25.0) / 25.0, 0, 1) ** 0.8
    rgb = np.repeat((grey * 200 + 20)[..., None], 3, axis=2)
    legend = []
    for key, colour, label in CHANGE_COLOURS[target]:
        mask = np.asarray(masks[key], dtype=bool)
        if target == "ships":  # make single-pixel boats visible
            grown = mask.copy()
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    grown |= np.roll(np.roll(mask, dy, 0), dx, 1)
            mask = grown
        rgb[mask] = colour
        legend.append({"label": label, "color": "#%02x%02x%02x" % colour})
    rgb[~valid] = 0
    image = Image.fromarray(rgb.astype("uint8"), "RGB")
    alpha = Image.fromarray(np.where(valid, 255, 0).astype("uint8"), "L")
    image.putalpha(alpha)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", optimize=True)
    return "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode(), legend


LIMITATIONS = {
    "flood_change": "Wet soil, freshly ploughed or smooth fields and wind changes on lakes can also darken or brighten "
    "radar; check the picture and local news before calling it a flood.",
    "forest_loss": "Crop harvest, storm damage, leaf fall and drier weather can also lower VH. Confirm clearing with "
    "optical pictures (Historical Change).",
    "new_construction": "Parked ships, cars, metal sheds, crops lodged by wind and different viewing angles can also "
    "turn bright. Only large changes are counted.",
    "crop_activity": "Rain and soil moisture also change radar brightness; this shows activity, not crop type or yield.",
    "surface_change": "Rain, irrigation and snow change radar brightness too; a landslide needs a matching shape on a "
    "slope and an optical check.",
    "ships": "Oil rigs, buoys, wind turbines, rocks and breaking waves can look like boats; boats smaller than a pixel "
    "or made of wood/fibreglass can be missed. Moving ships may look shifted.",
    "dark_slick": "Low wind, natural surface films, algae, rain cells, upwelling and land shadow look the same as oil. "
    "This is a lead for checking, never proof of pollution.",
}
