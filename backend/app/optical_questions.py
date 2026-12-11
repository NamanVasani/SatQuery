"""The optical (Sentinel-2 L2A) questions SatQuery can honestly answer.

Every question is one published spectral index with a fixed threshold, measured
on clear pixels only (the scene classification mask already removes cloud,
shadow, snow and no-data). Thresholds:

* vegetation        NDVI  = (B08-B04)/(B08+B04) above 0.3
* dense_vegetation  NDVI above 0.6 (dense) and 0.2-0.6 (sparse or patchy)
* leaf_moisture     NDMI  = (B08-B11)/(B08+B11) below 0, among vegetated pixels (NDVI above 0.3); needs at
                    least MIN_VEGETATION_PIXELS vegetated pixels and 0.5% of the clear area
* surface_water     NDWI  = (B03-B08)/(B03+B08) above 0.2 (McFeeters)
* open_water        MNDWI = (B03-B11)/(B03+B11) above 0 (Xu 2006; fewer false hits on roofs)
* built_up          NDBI  = (B11-B08)/(B11+B08) above 0.1 with NDVI below 0.3, minus bright reddish bare
                    ground (BSI above 0.1, NDVI below 0.2, red/blue B04/B02 at least 1.5): dry sand and
                    soil reflect short-wave infrared like roofs, so NDBI alone calls deserts "built-up"
* bare_soil         BSI   = ((B11+B04)-(B08+B02))/((B11+B04)+(B08+B02)) above 0.1 with NDVI below 0.2

Questions that are not reliable from one clear Sentinel-2 image (snow with the
snow pixels masked out, burned area without a before image, cloud share of a
scene picked for being cloud-free, chlorophyll "health" without crop-specific
thresholds, crop green-up without a time series, soil moisture) are refused.
"""

import re
from dataclasses import dataclass

import numpy as np
from fastapi import HTTPException

from .models import IndexStatistics


@dataclass(frozen=True)
class OpticalQuestion:
    id: str
    intent: str
    index: str
    threshold: float
    direction: str  # "above" or "below"
    target_label: str
    limitation: str


DIRECT = "This is a direct measurement from the satellite image's colour bands, not a guess."
QUESTIONS: dict[str, OpticalQuestion] = {
    item.id: item
    for item in (
        OpticalQuestion(
            "vegetation",
            "vegetation",
            "ndvi",
            0.30,
            "above",
            "Vegetation",
            "Cloud, shadow, season, mixed pixels, and the 10 m Sentinel-2 resolution can affect the measurement.",
        ),
        OpticalQuestion(
            "dense_vegetation",
            "dense_vegetation",
            "ndvi",
            0.60,
            "above",
            "Dense vegetation",
            "Seasonal leaf fall (winter or the dry season) lowers NDVI, so the same forest can look sparse in one season and dense in the growing season.",
        ),
        OpticalQuestion(
            "leaf_moisture",
            "leaf_moisture",
            "ndmi",
            0.0,
            "below",
            "Low leaf moisture",
            "Low leaf moisture is a single-date signal, not a drought index: dry-season leaf fall, harvest and soil "
            "showing between plants also lower it. Compare with another date before calling it stress.",
        ),
        OpticalQuestion(
            "surface_water",
            "water",
            "ndwi",
            0.20,
            "above",
            "Surface water",
            "Cloud, shadow, season, mixed pixels, and the 10 m Sentinel-2 resolution can affect the measurement.",
        ),
        OpticalQuestion(
            "open_water",
            "open_water",
            "mndwi",
            0.0,
            "above",
            "Open water",
            "Uses the 20 m short-wave infrared band, so narrow canals and small ponds can be missed; dark shadows "
            "can occasionally look like water.",
        ),
        OpticalQuestion(
            "built_up",
            "built_up",
            "ndbi",
            0.10,
            "above",
            "Built-up",
            "Bare soil and sand reflect like roofs in NDBI. SatQuery removes bright reddish bare ground (BSI and "
            "red/blue colour test) and reports it separately, but grey gravel, rock and red-brick roofs can still be "
            "mixed up; use higher-resolution building data for individual structures.",
        ),
        OpticalQuestion(
            "bare_soil",
            "bare_soil",
            "bsi",
            0.10,
            "above",
            "Bare soil",
            "Concrete, roofs and roads reflect much like dry soil, so in towns part of this share is built-up ground.",
        ),
    )
}
LEGACY_INDEX = {"ndvi": "vegetation", "ndwi": "surface_water", "ndbi": "built_up"}
# Answered with the original single-index rasters; the rest need several bands
# (built-up needs BSI, NDVI and colour to keep deserts from counting as towns).
INDEX_ONLY = frozenset({"vegetation", "surface_water"})
# Leaf moisture is only reported over a real patch of vegetation, not a handful of pixels.
MIN_VEGETATION_PIXELS = 200
MIN_VEGETATION_SHARE = 0.005
# Bare ground that NDBI would call built-up: BSI above 0.1, NDVI below 0.2 and reddish (B04/B02 at least 1.5;
# dry sand and soil are about 1.7-2.0, concrete and asphalt about 1.1-1.4).
BARE_RED_BLUE_MIN = 1.5
# Open water: water absorbs near-infrared; snow and ice are bright in blue and green.
WATER_NIR_MAX = 0.15
SNOW_VISIBLE_MIN = 0.20
SOIL_CAUTION_RED_BLUE = 1.35

UNSUPPORTED_OPTICAL = (
    "This question is not supported by a verified analysis tool yet. Optical Analysis measures vegetation, "
    "dense vs sparse vegetation, leaf moisture, surface water, open water, built-up ground and bare soil."
)
_REFUSED = re.compile(
    r"\b(snow\w*|ice|glacier\w*|burn\w*|fires?|wildfire\w*|cloud\w*|chlorophyll|health\w*|yield\w*|soil\s+moisture|"
    r"green[ -]?up|how\s+many|counts?|number\s+of)\b"
)
_CUES = (
    (
        "dense_vegetation",
        re.compile(
            r"(?=.*\b(?:dense\w*|sparse\w*|thick\w*|patchy|lush)\b)"
            r"(?=.*\b(?:vegetat\w*|forest\w*|trees?|canopy|green\w*|plants?|crops?|grass\w*|scrub\w*|jungle\w*))"
        ),
    ),
    (
        "leaf_moisture",
        re.compile(
            r"\b(moisture|drought\w*|dry\s+(?:vegetation|plants?|crops?|trees?|forest)|water\s+stress\w*|wilt\w*|ndmi)\b"
        ),
    ),
    ("bare_soil", re.compile(r"\b(bare\s+(?:soil|ground|land|earth)|barren|exposed\s+soil|soil|bsi)\b")),
    ("open_water", re.compile(r"\b(open\s+water|mndwi)\b")),
)


def optical_question_id(
    question: str, question_id: str | None = None, analysis_index: str | None = None
) -> str:
    """Pick the optical question to answer, or refuse with 422.

    A picked question card wins. Otherwise specific words (dense, moisture, bare
    soil, open water) pick a newer question, then analysis_index / the original
    vegetation-water-built-up words decide.
    """
    if question_id is not None:
        if question_id not in QUESTIONS:
            raise HTTPException(422, UNSUPPORTED_OPTICAL)
        return question_id
    text = question.casefold()
    if _REFUSED.search(text):
        raise HTTPException(422, UNSUPPORTED_OPTICAL)
    matches = [name for name, cue in _CUES if cue.search(text)]
    if len(matches) > 1:
        raise HTTPException(422, "This question mixes measurements. Ask one question at a time.")
    if matches:
        return matches[0]
    from .main import route_question  # the original routing (index first, then words)

    try:
        _, index, _, _ = route_question(question, analysis_index)
    except HTTPException as exc:
        raise HTTPException(422, UNSUPPORTED_OPTICAL) from exc
    return LEGACY_INDEX[index]


def _nd(a: np.ndarray, b: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    total = a + b
    ok = total != 0
    return np.where(ok, (a - b) / np.where(ok, total, 1), 0.0).astype("float32"), ok


def measure_bands(
    question_id: str, bands: dict[str, np.ndarray], mask: np.ndarray
) -> tuple[IndexStatistics, str]:
    """Measure a multi-band optical question on clear pixels; return statistics and the plain answer.

    bands holds surface reflectance arrays B02, B03, B04, B08 and B11.
    """
    question = QUESTIONS[question_id]
    ndvi, ndvi_ok = _nd(bands["B08"], bands["B04"])
    if question.index == "ndvi":
        values, ok = ndvi, ndvi_ok
    elif question.index == "ndmi":
        values, ok = _nd(bands["B08"], bands["B11"])
    elif question.index == "mndwi":
        values, ok = _nd(bands["B03"], bands["B11"])
    elif question.index == "bsi":
        values, ok = _nd(bands["B11"] + bands["B04"], bands["B08"] + bands["B02"])
    elif question.index == "ndbi":
        values, ok = _nd(bands["B11"], bands["B08"])
    else:
        raise HTTPException(422, UNSUPPORTED_OPTICAL)
    clear = mask & ok & ndvi_ok & np.isfinite(values) & np.isfinite(ndvi)
    if not clear.any():
        raise HTTPException(422, "No valid pixels were available for analysis")
    region = clear & (ndvi > 0.30) if question_id == "leaf_moisture" else clear
    if not region.any():
        raise HTTPException(
            422,
            "No vegetation (NDVI above 0.3) was found in the clear part of this area, so leaf moisture cannot be measured.",
        )
    if question_id == "leaf_moisture" and (
        region.sum() < MIN_VEGETATION_PIXELS or region.sum() < MIN_VEGETATION_SHARE * clear.sum()
    ):
        raise HTTPException(
            422,
            f"Only {int(region.sum())} vegetated pixels ({region.sum() / clear.sum() * 100:.2f}% of the clear area) "
            "were found, which is too few for a fair leaf-moisture percentage. Pick an area with more plants, "
            "farms or trees.",
        )
    target = values < question.threshold if question.direction == "below" else values > question.threshold
    not_water = None
    if question_id == "open_water":
        # MNDWI is also high on snow/ice and on some dark roofs and shadows. Water absorbs near-infrared
        # (B08 below 0.15) and is not bright in blue and green (snow/ice is, B02 and B03 above 0.2).
        not_water = target & (
            (bands["B08"] >= WATER_NIR_MAX)
            | ((bands["B02"] > SNOW_VISIBLE_MIN) & (bands["B03"] > SNOW_VISIBLE_MIN))
        )
        target = target & ~not_water
    if question_id == "bare_soil":
        target &= ndvi < 0.20
    bare_like = None
    if question_id == "built_up":
        bsi, _ = _nd(bands["B11"] + bands["B04"], bands["B08"] + bands["B02"])
        red_blue = np.where(bands["B02"] > 0, bands["B04"] / np.where(bands["B02"] > 0, bands["B02"], 1), 0)
        bare_like = (bsi > 0.10) & (ndvi < 0.20) & (red_blue >= BARE_RED_BLUE_MIN)
        ndbi_hit = target & (ndvi < 0.30)
        target = ndbi_hit & ~bare_like
        bare_like = ndbi_hit & bare_like
    share = float(np.mean(target[region]))
    picked = values[region]
    extra: dict = {}
    mean = float(np.mean(picked))
    percent = share * 100
    if question_id == "dense_vegetation":
        sparse = float(np.mean(((ndvi > 0.20) & (ndvi <= 0.60))[region]))
        extra = {"secondary_label": "Sparse or patchy vegetation", "secondary_fraction": round(sparse, 4)}
        answer = (
            f"Dense vegetation (NDVI above 0.6) covers {percent:.1f}% of clear pixels; sparse or patchy "
            f"vegetation (NDVI 0.2 to 0.6) covers {sparse * 100:.1f}%. The NDVI mean is {mean:.3f}."
        )
    elif question_id == "leaf_moisture":
        region_share = float(region.sum() / clear.sum())
        extra = {
            "region_label": "Vegetated pixels (NDVI above 0.3)",
            "region_fraction": round(region_share, 4),
        }
        answer = (
            f"Vegetation covers {region_share * 100:.1f}% of clear pixels. Of that vegetation, {percent:.1f}% has "
            f"low leaf moisture (NDMI below 0), which points to dry or moisture-stressed plants. "
            f"The NDMI mean over vegetation is {mean:.3f}."
        )
    elif question_id == "built_up":
        bare = float(np.mean(bare_like[region]))
        extra = {
            "secondary_label": "Bare sand or soil (not counted as built-up)",
            "secondary_fraction": round(bare, 4),
        }
        answer = (
            f"Built-up surfaces (NDBI above 0.1, low vegetation) cover {percent:.1f}% of clear pixels. "
            f"Another {bare * 100:.1f}% looks like bare sand or soil, which NDBI alone would wrongly count as "
            f"built-up, so it is left out. The NDBI mean is {mean:.3f}."
        )
        bsi_all, _ = _nd(bands["B11"] + bands["B04"], bands["B08"] + bands["B02"])
        # Caution only (nothing removed): ploughed or harvested soil is a little reddish (B04/B02 above
        # about 1.35); concrete and asphalt are greyer (1.1-1.3).
        soil_like = (bsi_all > 0.10) & (ndvi < 0.20) & (red_blue > SOIL_CAUTION_RED_BLUE)
        bare_any = float(np.mean(soil_like[region]))
        if bare >= 0.20 or bare_any >= 0.20:
            answer += (
                f" Caution: about {max(bare, bare_any) * 100:.0f}% of this area is bare ground (desert, rock, "
                "ploughed or harvested fields, quarries), which reflects like roofs, so treat the built-up share as "
                "rough and check the picture."
            )
        answer += (
            " This measures the roof-and-pavement signal in the colour bands; mixed or very bright roofs are often "
            "missed in cities. SAR Radar's rough-surfaces question gives a second opinion."
        )
    elif question_id == "open_water":
        answer = (
            f"Open water (MNDWI above 0) covers {percent:.1f}% of clear pixels. The MNDWI mean is {mean:.3f}."
        )
        removed = float(np.mean(not_water[region]))
        if removed >= 0.005:
            extra = {
                "secondary_label": "Water-like but not water (snow, ice, roofs)",
                "secondary_fraction": round(removed, 4),
            }
            answer += (
                f" Another {removed * 100:.1f}% has a water-like MNDWI but reflects near-infrared or is very bright "
                "(snow, ice, roofs or shadows), so it is not counted."
            )
    else:  # bare_soil
        answer = (
            f"Bare soil or dry open ground (BSI above 0.1 and NDVI below 0.2) covers {percent:.1f}% of clear "
            f"pixels. The BSI mean is {mean:.3f}."
        )
    statistics = IndexStatistics(
        index=question.index,
        mean=round(mean, 4),
        median=round(float(np.median(picked)), 4),
        p10=round(float(np.percentile(picked, 10)), 4),
        p90=round(float(np.percentile(picked, 90)), 4),
        target_fraction=round(share, 4),
        valid_fraction=round(float(clear.mean()), 4),
        target_threshold=question.threshold,
        target_direction=question.direction,
        target_label=question.target_label,
        valid_pixels=int(clear.sum()),
        total_pixels=int(clear.size),
        **extra,
    )
    return statistics, answer


def limitations(question_id: str) -> list[str]:
    """Plain limitation lines for a question."""
    return [DIRECT, QUESTIONS[question_id].limitation]
