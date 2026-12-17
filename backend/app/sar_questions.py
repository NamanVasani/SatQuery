"""Which radar questions SatQuery can honestly answer from Sentinel-1 VV/VH backscatter.

Supported measurements (shares of valid pixels, values in dB):

* surface_water: VV below -17 dB, or VH below -21 dB (smooth water reflects the pulse away, so it looks
  dark; wind-roughened rivers and harbours stay darker in VH than in VV), measured after a ~30 m speckle
  filter (despeckle). VV alone missed most of the Rotterdam rivers (2.8% vs about 11% open water);
* open_water: VV below -17 dB and VH below -24 dB (dark in both polarisations: a
  stricter, calm-open-water reading with fewer false hits from roads and dry sand);
* vegetation: VH between -18 and -12 dB with VV below -6 dB (volume scattering
  from leaves and stems, as in crops, scrub and forest);
* rough_surface: VV above -8 dB (buildings, rocks, rough ground and some tree
  canopies send much of the pulse back).

Refused, because one radar date cannot support them reliably: soil moisture
(no dry reference), forest vs crops from strong VH alone (buildings return the
same strong VH), and "urban" from the VV/VH ratio (coconut and palm canopies
showed the same ratio in a real Kerala check). Comparisons, counts and generic
"analyse radar" requests are refused with HTTP 422 too.
"""

import re
from typing import Literal

import numpy as np
from fastapi import HTTPException

from .sar_change import LABELS as CHANGE_LABELS
from .sar_change import LIMITATIONS as CHANGE_LIMITATIONS

LOW_VV_DB = -17.0
LOW_VH_DB = (
    -21.0
)  # rough water: VV can reach -15 dB in wind, VH stays near -22 dB (land 5th percentile -19.5)
DESPECKLE_M = 30.0
STRONG_VV_DB = -8.0
OPEN_WATER_VH_DB = -24.0
VEGETATION_VH_DB = (-18.0, -12.0)
VEGETATION_VV_MAX_DB = -6.0
VERY_BRIGHT_VV_DB = -3.0

SarTarget = Literal[
    "surface_water",
    "open_water",
    "vegetation",
    "rough_surface",
    "flood_change",
    "forest_loss",
    "new_construction",
    "crop_activity",
    "surface_change",
    "ships",
    "dark_slick",
]
LABELS: dict[str, str] = {
    "surface_water": "Possible surface water or flood",
    "open_water": "Calm open water",
    "vegetation": "Vegetation-like radar signal",
    "rough_surface": "Rough or bright surfaces",
    **CHANGE_LABELS,
}
INTENTS = {
    **{
        name: "radar_change"
        for name in ("flood_change", "forest_loss", "new_construction", "crop_activity", "surface_change")
    },
    "ships": "sea",
    "dark_slick": "sea",
    "surface_water": "surface_water",
    "open_water": "open_water",
    "vegetation": "vegetation",
    "rough_surface": "infrastructure",
}

UNSUPPORTED_SAR = (
    "Radar can answer: surface water / flood signal, calm open water, vegetation-like signal, rough surfaces; "
    "between your start and end dates: flood extent change, forest loss, new construction, crop field activity, "
    "ground surface change; and at sea: ships or boats, oil-slick-like calm patches. Soil moisture and crop "
    "types cannot be measured honestly from radar alone. For leaf moisture, bare soil or built-up share use "
    "Optical Analysis."
)

# Checked before the single-date words (they contain words such as "change" and "count").
_NEW_QUESTIONS = (
    ("dark_slick", re.compile(r"\b(oil\w*|slicks?|spills?)\b")),
    ("ships", re.compile(r"\b(ships?|boats?|vessels?|shipping|tankers?)\b")),
    (
        "forest_loss",
        re.compile(r"\b(deforest\w*|forest\s+loss|tree\s+loss|clear[- ]?cut\w*|logging|felling)\b"),
    ),
    (
        "new_construction",
        re.compile(
            r"\b(new\s+(construction|buildings?|structures?)|construction\s+change|urban\s+(growth|change|expansion))\b"
        ),
    ),
    (
        "crop_activity",
        re.compile(
            r"\b(harvest\w*|plough\w*|plow\w*|crop\s+(activity|growth|change)|sowing|field\s+activity)\b"
        ),
    ),
    (
        "surface_change",
        re.compile(
            r"\b(landslides?|mudslides?|earthworks?|surface\s+change|ground\s+change|quarry\w*|mining)\b"
        ),
    ),
    (
        "flood_change",
        re.compile(
            r"\b(flood\w*\s+(extent\s+)?change|change\w*\s+in\s+(flood|water)\w*|flood\w*\s+(spread|grow|extent)\w*|water\s+extent\s+change)\b"
        ),
    ),
)

_OPEN = re.compile(r"\b(open\s+water|calm\s+water|both\s+polari[sz]ations?)\b")
_WATER = re.compile(r"\b(water\w*|flood\w*|river\w*|lakes?|ponds?|reservoi\w*|wetland\w*|inundat\w*)\b")
_ROUGH = re.compile(
    r"\b(build\w*|urban\w*|infrastructure|construction|structures?|rough\w*|rocks?|rocky|settlement\w*|built[ -]?up)\b"
)
_VEGETATION = re.compile(
    r"\b(vegetat\w*|green\w*|plants?|crops?|cropland\w*|farm\w*|forest\w*|trees?|grass\w*|scrub\w*|canopy|jungle\w*)\b"
)
_OTHER = re.compile(
    r"\b(moisture|soil|compar\w*|change\w*|count\w*|how\s+many|number\s+of|double[ -]?bounce|ratio)\b"
)


def sar_target(question: str, analysis_index: str | None = None, question_id: str | None = None) -> SarTarget:
    """Pick the supported radar measurement for a request, or refuse with 422.

    A picked question card (question_id) wins. Otherwise clear question words
    decide; when the words name nothing, analysis_index is the planner hint:
    ndwi = water, ndbi = rough surfaces, ndvi = vegetation. Anything else is refused.
    """
    if question_id is not None:
        if question_id not in LABELS:
            raise HTTPException(422, UNSUPPORTED_SAR)
        return question_id  # type: ignore[return-value]
    text = question.casefold()
    for name, pattern in _NEW_QUESTIONS:
        if pattern.search(text):
            return name  # type: ignore[return-value]
    if _OTHER.search(text):
        raise HTTPException(422, UNSUPPORTED_SAR)
    found = [
        name
        for name, pattern in (("water", _WATER), ("rough", _ROUGH), ("vegetation", _VEGETATION))
        if pattern.search(text)
    ]
    if len(found) > 1:
        raise HTTPException(422, UNSUPPORTED_SAR)
    if found == ["water"]:
        return "open_water" if _OPEN.search(text) else "surface_water"
    if found == ["rough"]:
        return "rough_surface"
    if found == ["vegetation"]:
        return "vegetation"
    hint = {"ndwi": "surface_water", "ndbi": "rough_surface", "ndvi": "vegetation"}.get(analysis_index or "")
    if hint:
        return hint  # type: ignore[return-value]
    raise HTTPException(422, UNSUPPORTED_SAR)


def despeckle(db: np.ndarray, pixel_m: float = 10.0) -> np.ndarray:
    """Radar values in dB averaged (in power) over about DESPECKLE_M metres.

    Single radar pixels flicker ("speckle"), so a calm river is never dark in every pixel; averaging a
    small window keeps rivers and lakes whole without blurring them away."""
    from .optical_questions import _box_mean, _radius

    power = np.power(10.0, np.nan_to_num(db, nan=-30.0) / 10.0).astype("float32")
    mean = _box_mean(power, _radius(DESPECKLE_M, pixel_m))
    out = 10.0 * np.log10(np.maximum(mean, 1e-6))
    return np.where(np.isfinite(db), out, db).astype("float32")


def water_like(vv: np.ndarray, vh: np.ndarray) -> np.ndarray:
    """Dark radar that looks like water: VV below LOW_VV_DB or VH below LOW_VH_DB."""
    return (vv < LOW_VV_DB) | (vh < LOW_VH_DB)


def sar_fractions(vv: np.ndarray, vh: np.ndarray) -> dict[str, float]:
    """Shares of the given (valid) pixels for every supported measurement."""
    low = water_like(vv, vh)
    return {
        "surface_water": float(np.mean(low)),
        "open_water": float(np.mean(low & (vh < OPEN_WATER_VH_DB))),
        "vegetation": float(
            np.mean((vh >= VEGETATION_VH_DB[0]) & (vh <= VEGETATION_VH_DB[1]) & (vv < VEGETATION_VV_MAX_DB))
        ),
        "rough_surface": float(np.mean(vv > STRONG_VV_DB)),
        "very_bright": float(np.mean(vv > VERY_BRIGHT_VV_DB)),
    }


def sar_answer(
    target: SarTarget, low_fraction: float, strong_fraction: float, fractions: dict | None = None
) -> tuple[str, str]:
    """Return (intent, plain answer) for a supported radar measurement."""
    if target == "surface_water":
        return "surface_water", f"About {low_fraction * 100:.1f}% of this area is water."
    if target == "rough_surface":
        return (
            "infrastructure",
            f"Rough surfaces such as buildings, rocks, rough ground or tree canopy (bright radar, VV above "
            f"{STRONG_VV_DB:.0f} dB) cover {strong_fraction * 100:.1f}% of valid pixels.",
        )
    if fractions is None:
        raise HTTPException(422, UNSUPPORTED_SAR)
    if target == "open_water":
        return "open_water", f"About {fractions['open_water'] * 100:.1f}% of this area is calm open water."
    answer = (
        f"A vegetation-like radar signal (VH between {VEGETATION_VH_DB[0]:.0f} and {VEGETATION_VH_DB[1]:.0f} dB "
        f"with VV below {VEGETATION_VV_MAX_DB:.0f} dB, typical of crops, scrub and trees) covers "
        f"{fractions['vegetation'] * 100:.1f}% of valid pixels."
    )
    if fractions["very_bright"] >= 0.10:
        answer += (
            f" Caution: {fractions['very_bright'] * 100:.0f}% of this area is very bright (likely buildings), and "
            "buildings can give the same signal, so part of this share may be built-up. Check Optical Analysis."
        )
    return "vegetation", answer


def sar_measure(target: SarTarget, vv: np.ndarray, vh: np.ndarray) -> tuple[str, str, dict[str, float]]:
    """Measure a radar question on valid pixels; return (intent, answer, fractions)."""
    fractions = sar_fractions(vv, vh)
    intent, answer = sar_answer(target, fractions["surface_water"], fractions["rough_surface"], fractions)
    return intent, answer, fractions


# Dry sand is smooth to radar and can be as dark as water (VV below -17 dB).
LARGE_DARK_SHARE = 0.30


def dry_land_check(vv: np.ndarray, vh: np.ndarray, mndwi: np.ndarray, bsi: np.ndarray) -> dict[str, float]:
    """Split dark radar pixels using a same-area optical picture (all arrays are the same valid pixels).

    Dark radar plus MNDWI above 0 is water; dark radar with MNDWI below 0 and BSI above 0.1 is dry bare
    ground (sand or soil), not water.
    """
    dark = water_like(vv, vh)
    dry = dark & (mndwi <= 0) & (bsi > 0.10)
    water = dark & ~dry
    return {
        "dark": float(np.mean(dark)),
        "dry_ground": float(np.mean(dry)),
        "water_checked": float(np.mean(water)),
        "open_water_checked": float(np.mean(water & (vh < OPEN_WATER_VH_DB))),
    }


def vegetation_check(vv: np.ndarray, vh: np.ndarray, ndvi: np.ndarray) -> dict[str, float]:
    """Split vegetation-like radar pixels with a same-area optical picture: NDVI below 0.2 is not plants
    (rough rock and gravel give the same VH, e.g. 40% "vegetation" over the Sahara)."""
    radar = (vh >= VEGETATION_VH_DB[0]) & (vh <= VEGETATION_VH_DB[1]) & (vv < VEGETATION_VV_MAX_DB)
    return {
        "kind": "vegetation",
        "radar": float(np.mean(radar)),
        "not_plants": float(np.mean(radar & (ndvi < 0.20))),
        "checked": float(np.mean(radar & (ndvi >= 0.20))),
    }


def apply_dry_land_check(
    target: SarTarget, answer: str, fractions: dict, check: dict | None
) -> tuple[str, float]:
    """Rewrite a water answer with the dry-ground check; return (answer, share to report as the target)."""
    if target == "vegetation":
        if check is None:
            answer += (
                " Not cross-checked: no cloud-free optical picture of the same weeks was available, and rough rock "
                "or gravel can give the same radar signal as plants."
            )
            return answer, fractions[target]
        share = check["checked"]
        if check["not_plants"] > 0.005:
            answer = (
                f"{LABELS[target]} covers {share * 100:.1f}% of valid pixels after an optical check. Radar alone "
                f"showed {check['radar'] * 100:.1f}%, but a same-period optical picture shows "
                f"{check['not_plants'] * 100:.1f}% of the area has no plants (NDVI below 0.2: rock, gravel or bare "
                "ground), so that part is not counted."
            )
        else:
            answer += " A same-period optical picture confirms plants on these pixels."
        return answer, share
    if target not in ("surface_water", "open_water"):
        return answer, fractions[target]
    kind = "water" if target == "surface_water" else "calm open water"
    if check is None:
        share = fractions[target]
        answer = f"About {share * 100:.1f}% of this area is {kind}."
        if fractions["surface_water"] >= LARGE_DARK_SHARE:
            answer += (
                " Note: dry sand, smooth bare ground or mountain shadow can look the same to radar, and no clear "
                "optical picture was available to check, so look at the picture before calling it a flood."
            )
        elif fractions["surface_water"] >= 0.05:
            answer += (
                " Note: not checked against an optical picture, so dry sand or smooth ground may be included."
            )
        return answer, share
    share = check["water_checked"] if target == "surface_water" else check["open_water_checked"]
    answer = f"About {share * 100:.1f}% of this area is {kind}."
    if check["dry_ground"] >= 0.005:
        answer += (
            f" Note: another {check['dry_ground'] * 100:.1f}% looked dark on radar but is dry sand or bare soil in "
            "the optical picture, so it is not counted."
        )
    return answer, share


def sar_limitations(target: SarTarget) -> list[str]:
    """Plain limitation lines for a radar question."""
    if target in CHANGE_LIMITATIONS:
        return [CHANGE_LIMITATIONS[target], "Check conclusions against optical imagery when you can."]
    first = {
        "surface_water": "Radar brightness is not an object label: smooth roads, runways, wet soil, dry sand, "
        "slopes and radar noise can look like water. When a cloud-free optical picture of the same weeks exists, "
        "dark spots that look like dry sand or bare soil in it are removed.",
        "open_water": "Very calm water is dark in both channels; wind-roughened water or flooded fields with plants "
        "sticking out can be missed.",
        "vegetation": "Radar sees the structure of plants, not their greenness: buildings at an angle to the satellite "
        "can look the same, and very dense forest or flooded fields can fall outside these limits.",
        "rough_surface": "Radar brightness is not an object label: buildings, rocks, rough ground and dense tree canopy "
        "can all look bright.",
    }[target]
    return [first, "Check conclusions against optical imagery and more than one date when you can."]
