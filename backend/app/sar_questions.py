"""Which radar questions SatQuery can honestly answer from Sentinel-1 VV/VH backscatter.

Supported measurements (shares of valid pixels, values in dB):

* surface_water: VV below -17 dB (smooth water reflects the pulse away, so it looks dark);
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

LOW_VV_DB = -17.0
STRONG_VV_DB = -8.0
OPEN_WATER_VH_DB = -24.0
VEGETATION_VH_DB = (-18.0, -12.0)
VEGETATION_VV_MAX_DB = -6.0
VERY_BRIGHT_VV_DB = -3.0

SarTarget = Literal["surface_water", "open_water", "vegetation", "rough_surface"]
LABELS: dict[str, str] = {
    "surface_water": "Possible surface water or flood",
    "open_water": "Calm open water",
    "vegetation": "Vegetation-like radar signal",
    "rough_surface": "Rough or bright surfaces",
}
INTENTS = {
    "surface_water": "surface_water",
    "open_water": "open_water",
    "vegetation": "vegetation",
    "rough_surface": "infrastructure",
}

UNSUPPORTED_SAR = (
    "Radar can answer four questions here: surface water / flood signal, calm open water, vegetation-like "
    "radar signal, or rough surfaces (buildings, rocks, rough ground). For leaf moisture, bare soil or "
    "built-up share use Optical Analysis; for comparisons between years use Historical Change."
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


def sar_fractions(vv: np.ndarray, vh: np.ndarray) -> dict[str, float]:
    """Shares of the given (valid) pixels for every supported measurement."""
    low = vv < LOW_VV_DB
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
        return (
            "surface_water",
            f"Possible surface water or flood signal (very dark radar, VV below {LOW_VV_DB:.0f} dB) "
            f"covers {low_fraction * 100:.1f}% of valid pixels.",
        )
    if target == "rough_surface":
        return (
            "infrastructure",
            f"Rough surfaces such as buildings, rocks, rough ground or tree canopy (bright radar, VV above "
            f"{STRONG_VV_DB:.0f} dB) cover {strong_fraction * 100:.1f}% of valid pixels.",
        )
    if fractions is None:
        raise HTTPException(422, UNSUPPORTED_SAR)
    if target == "open_water":
        return (
            "open_water",
            f"Calm open water (dark in both radar channels: VV below {LOW_VV_DB:.0f} dB and VH below "
            f"{OPEN_WATER_VH_DB:.0f} dB) covers {fractions['open_water'] * 100:.1f}% of valid pixels.",
        )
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


def sar_limitations(target: SarTarget) -> list[str]:
    """Plain limitation lines for a radar question."""
    first = {
        "surface_water": "Radar brightness is not an object label: smooth roads, runways, wet soil, sand, slopes and "
        "radar speckle can look like water.",
        "open_water": "Very calm water is dark in both channels; wind-roughened water or flooded fields with plants "
        "sticking out can be missed.",
        "vegetation": "Radar sees the structure of plants, not their greenness: buildings at an angle to the satellite "
        "can look the same, and very dense forest or flooded fields can fall outside these limits.",
        "rough_surface": "Radar brightness is not an object label: buildings, rocks, rough ground and dense tree canopy "
        "can all look bright.",
    }[target]
    return [first, "Check conclusions against optical imagery and more than one date when you can."]
