"""Which radar questions SatQuery can honestly answer from Sentinel-1 VV backscatter.

Only two measurements are supported:

* surface water / flood signal: share of valid pixels with VV below -17 dB
  (smooth water reflects the radar pulse away, so it looks dark);
* rough surfaces: share of valid pixels with VV above -8 dB (buildings, rocks
  and rough ground send much of the pulse back, so they look bright).

Anything else (vegetation, crops, counts, generic "analyse radar") is refused
with HTTP 422, like the optical question tool does.
"""

import re
from typing import Literal

from fastapi import HTTPException

LOW_VV_DB = -17.0
STRONG_VV_DB = -8.0

SarTarget = Literal["surface_water", "rough_surface"]

UNSUPPORTED_SAR = (
    "Radar can answer two questions here: surface water / flood signal, or rough surfaces "
    "(buildings, rocks, rough ground). For vegetation use Optical Analysis; for comparisons "
    "between years use Historical Change."
)

_WATER = re.compile(r"\b(water\w*|flood\w*|river\w*|lakes?|ponds?|reservoi\w*|wetland\w*|inundat\w*)\b")
_ROUGH = re.compile(
    r"\b(build\w*|urban\w*|infrastructure|construction|structures?|rough\w*|rocks?|rocky|settlement\w*|built[ -]?up)\b"
)

_OTHER = re.compile(
    r"\b(vegetat\w*|green\w*|plants?|crops?|forest\w*|trees?|grass\w*|compar\w*|change\w*|count\w*|how\s+many)\b"
)


def sar_target(question: str, analysis_index: str | None = None) -> SarTarget:
    """Pick the supported radar measurement for a request, or refuse with 422.

    Clear question words win (water/flood vs buildings/rocks/rough ground). When
    the words name neither, analysis_index is the dropdown / planner hint:
    ndwi = water, ndbi = rough surfaces. Anything else is refused.
    """
    text = question.casefold()
    water, rough = bool(_WATER.search(text)), bool(_ROUGH.search(text))
    if (water and rough) or _OTHER.search(text):
        raise HTTPException(422, UNSUPPORTED_SAR)
    if water:
        return "surface_water"
    if rough:
        return "rough_surface"
    if analysis_index == "ndwi":
        return "surface_water"
    if analysis_index == "ndbi":
        return "rough_surface"
    raise HTTPException(422, UNSUPPORTED_SAR)


def sar_answer(target: SarTarget, low_fraction: float, strong_fraction: float) -> tuple[str, str]:
    """Return (intent, plain answer) for a supported radar measurement."""
    if target == "surface_water":
        return (
            "surface_water",
            f"Possible surface water or flood signal (very dark radar, VV below {LOW_VV_DB:.0f} dB) "
            f"covers {low_fraction * 100:.1f}% of valid pixels.",
        )
    return (
        "infrastructure",
        f"Rough surfaces such as buildings, rocks or rough ground (bright radar, VV above "
        f"{STRONG_VV_DB:.0f} dB) cover {strong_fraction * 100:.1f}% of valid pixels.",
    )
