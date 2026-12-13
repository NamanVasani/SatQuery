"""The optical (Sentinel-2 L2A) questions SatQuery can honestly answer.

Every question is one published spectral index with a fixed threshold, measured
on clear pixels only (the scene classification mask already removes cloud,
shadow, snow and no-data). Thresholds:

* vegetation        NDVI  = (B08-B04)/(B08+B04) above 0.3
* dense_vegetation  NDVI above 0.6 (dense) and 0.2-0.6 (sparse or patchy, built-up pixels left out)
* leaf_moisture     NDMI  = (B08-B11)/(B08+B11) below 0, among vegetated pixels (NDVI above 0.3); needs at
                    least MIN_VEGETATION_PIXELS vegetated pixels and 0.5% of the clear area
* surface_water     NDWI  = (B03-B08)/(B03+B08) above 0.2 (McFeeters)
* open_water        MNDWI = (B03-B11)/(B03+B11) above 0 (Xu 2006; fewer false hits on roofs)
* built_up          built_up_mask(): low plants (NDVI below 0.3), not water (MNDWI below 0), not reddish
                    or smooth bright bare ground, and a busy texture (local brightness variation) typical of
                    roofs, streets and shadows; then a 100 m neighbourhood fill so dense blocks count whole.
                    NDBI above 0.1 alone missed most Indian cities (their median NDBI is about 0.05) and its
                    bare-soil exclusion removed reddish roofs; validated against ESA WorldCover 2021 built-up
                    share on 25 boxes (see tests/test_builtup_accuracy.py and the PR notes)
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


DIRECT = "This is a direct measurement from the satellite image, not a guess."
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
            "Cloud, shadow, season, mixed land, and the 10 m Sentinel-2 resolution can affect the measurement.",
        ),
        OpticalQuestion(
            "dense_vegetation",
            "dense_vegetation",
            "ndvi",
            0.60,
            "above",
            "Dense vegetation",
            "Seasonal leaf fall (winter or the dry season) makes plants look less green, so the same forest can look sparse in one season and dense in the growing season.",
        ),
        OpticalQuestion(
            "leaf_moisture",
            "leaf_moisture",
            "ndmi",
            0.0,
            "below",
            "Low leaf moisture",
            "Low leaf moisture is a single-date signal, not a drought measure: dry-season leaf fall, harvest and soil "
            "showing between plants also lower it. Compare with another date before calling it stress.",
        ),
        OpticalQuestion(
            "surface_water",
            "water",
            "ndwi",
            0.20,
            "above",
            "Surface water",
            "Cloud, shadow, season, mixed land, and the 10 m Sentinel-2 resolution can affect the measurement.",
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
            "Counts buildings, roads and paved ground at 10 m detail. Grey rock, gravel pits and dry stony ground can "
            "look like a town, and small villages among fields can be missed; it does not count single buildings.",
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
INDEX_ONLY = frozenset({"surface_water"})
# Leaf moisture is only reported over a real patch of vegetation, not a handful of pixels.
MIN_VEGETATION_PIXELS = 200
MIN_VEGETATION_SHARE = 0.005
# Open water: water absorbs near-infrared; snow and ice are bright in blue and green.
WATER_NIR_MAX = 0.15
SNOW_VISIBLE_MIN = 0.20
# Built-up rule (built_up_mask), tuned on 15 boxes and checked on 10 held-out boxes against ESA WorldCover.
BUILT_NDVI_MAX = 0.30
BUILT_SOIL_RED_BLUE = 1.6  # desert sand and dry soil are redder (about 1.8-2.3); roofs and roads about 1.2-1.5
BUILT_SAND_RED_BLUE = 1.85  # this red is sand or soil even when busy
BUILT_SMOOTH_SWIR = 0.30  # bright short-wave infrared that is also smooth = open sand or rock
BUILT_SMOOTH_TEXTURE = 0.12
BUILT_TEXTURE_MIN = 0.08  # roofs, streets and shadows change brightness every few pixels; fields do not
BUILT_TEXTURE_WINDOW_M = 60
BUILT_FILL_WINDOW_M = 100
BUILT_FILL_SHARE = 0.4
# Added Dec 2026 after the Karachi / Punjab false built-up (runways, open bare ground, ploughed fields):
# rechecked against ESA WorldCover on 10 boxes, mean error 10.9 -> 10.0 points (Punjab field 14% -> 3%,
# Karachi 63% -> 59% vs 51%, Thar 15% -> 9% vs 10%; Pune 39% -> 34% vs 46% is the one box that got worse).
BUILT_SWIR_VISIBLE_MAX = 2.2
# Built-up change: only a clear move between open land and built-up ground counts (see built_change_masks).
CHANGE_BUILT_MIN = 0.6
CHANGE_OPEN_MAX = 0.2
CHANGE_GREENER = 0.10  # NDVI rise that means "got greener", not "buildings removed"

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


def _box_mean(values: np.ndarray, radius: int) -> np.ndarray:
    """Mean over a (2*radius+1) square window (edges padded), via a summed-area table."""
    size = 2 * radius + 1
    padded = np.pad(values.astype("float64"), radius, mode="edge")
    table = np.pad(padded.cumsum(0).cumsum(1), ((1, 0), (1, 0)))
    total = table[size:, size:] - table[:-size, size:] - table[size:, :-size] + table[:-size, :-size]
    return (total / (size * size)).astype("float32")


def _radius(metres: float, pixel_m: float) -> int:
    return max(1, round(metres / 2 / max(pixel_m, 0.1)))


def built_up_mask(bands: dict[str, np.ndarray], pixel_m: float = 10.0) -> tuple[np.ndarray, np.ndarray]:
    """Built-up pixels and bare sand/soil pixels (the second never counts as built-up).

    Indian and other dense cities have low NDBI and reddish roofs, so a single index misses them. Cities are
    "busy": brightness changes every few metres (roofs, lanes, shadows); deserts and ploughed fields are smooth.
    pixel_m is the ground size of one pixel, so the windows cover the same metres at any zoom.
    """
    b = {k: np.nan_to_num(np.asarray(v, dtype="float32")) for k, v in bands.items()}
    ndvi, _ = _nd(b["B08"], b["B04"])
    mndwi, _ = _nd(b["B03"], b["B11"])
    red_blue = b["B04"] / np.maximum(b["B02"], 1e-4)
    brightness = (b["B02"] + b["B03"] + b["B04"]) / 3
    radius = _radius(BUILT_TEXTURE_WINDOW_M, pixel_m)
    mean = _box_mean(brightness, radius)
    spread = np.sqrt(np.maximum(_box_mean(brightness * brightness, radius) - mean * mean, 0))
    texture = spread / np.maximum(mean, 1e-3)
    land = (mndwi < 0) & (b["B08"] > 0.05)
    smooth = texture < BUILT_SMOOTH_TEXTURE
    # Very red ground is sand or soil anywhere; reddish or bright-SWIR ground is sand only when it is smooth
    # (hazy winter scenes make busy city roofs read reddish too).
    soil = (red_blue >= BUILT_SAND_RED_BLUE) | (
        ((red_blue >= BUILT_SOIL_RED_BLUE) | (b["B11"] > BUILT_SMOOTH_SWIR)) & smooth
    )
    # Bare fields, dry riverbeds and open desert reflect much more short-wave infrared than visible
    # light; roofs and roads less (median 1.7-1.8 vs 2.0-2.5 in Karachi, Ahmedabad and Punjab). Such
    # pixels never start a built-up patch (they can still be filled in inside a dense block).
    swir_glow = b["B11"] / np.maximum(brightness, 1e-3) >= BUILT_SWIR_VISIBLE_MAX
    seed = (ndvi < BUILT_NDVI_MAX) & land & ~soil & ~swir_glow & (texture >= BUILT_TEXTURE_MIN)
    density = _box_mean(seed.astype("float32"), _radius(BUILT_FILL_WINDOW_M, pixel_m))
    built = (density >= BUILT_FILL_SHARE) & (ndvi < BUILT_NDVI_MAX + 0.15) & land & ~soil
    bare = soil & (ndvi < 0.20) & land & ~built
    return built, bare


def water_mask(bands: dict[str, np.ndarray], reference: np.ndarray | None = None) -> np.ndarray:
    """Water pixels: MNDWI or NDWI above 0, plus official permanent water when a reference map is given."""
    b = {k: np.nan_to_num(np.asarray(bands[k], dtype="float32")) for k in ("B03", "B08", "B11")}
    water = (_nd(b["B03"], b["B11"])[0] > 0) | (_nd(b["B03"], b["B08"])[0] > 0)
    if reference is not None and reference.shape == water.shape:
        water |= reference
    return water


def measure_bands(
    question_id: str,
    bands: dict[str, np.ndarray],
    mask: np.ndarray,
    pixel_m: float = 10.0,
    water_reference: np.ndarray | None = None,
) -> tuple[IndexStatistics, str]:
    """Measure a multi-band optical question on clear pixels; return statistics and the plain answer.

    bands holds surface reflectance arrays B02, B03, B04, B08 and B11; pixel_m is one pixel's ground size.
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
            "No plants were found in the clear part of this area, so leaf moisture cannot be measured. Pick an area with farms, trees or grass.",
        )
    if question_id == "leaf_moisture" and (
        region.sum() < MIN_VEGETATION_PIXELS or region.sum() < MIN_VEGETATION_SHARE * clear.sum()
    ):
        raise HTTPException(
            422,
            f"Plants cover only {region.sum() / clear.sum() * 100:.1f}% of the clear area, "
            "which is too few for a fair leaf-moisture percentage. Pick an area with more plants, "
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
    if question_id == "vegetation":
        # Water is never vegetation, not even a river under floating plants.
        target &= ~water_mask(bands, water_reference)
    bare_like = None
    if question_id == "built_up":
        target, bare_like = built_up_mask(bands, pixel_m)
    share = float(np.mean(target[region]))
    picked = values[region]
    extra: dict = {}
    mean = float(np.mean(picked))
    percent = share * 100
    if question_id == "vegetation":
        answer = f"Vegetation covers {percent:.1f}% of this area."
    elif question_id == "dense_vegetation":
        # Busy city pixels with street trees reach NDVI 0.2-0.3; they are town, not patchy vegetation.
        built, _ = built_up_mask(bands, pixel_m)
        sparse = float(np.mean(((ndvi > 0.20) & (ndvi <= 0.60) & ~built)[region]))
        extra = {"secondary_label": "Sparse or patchy vegetation", "secondary_fraction": round(sparse, 4)}
        answer = (
            f"Thick greenery covers {percent:.1f}% of this area, and thin or patchy greenery {sparse * 100:.1f}%."
        )
    elif question_id == "leaf_moisture":
        region_share = float(region.sum() / clear.sum())
        extra = {
            "region_label": "Vegetated part of the area",
            "region_fraction": round(region_share, 4),
        }
        answer = (
            f"Plants cover {region_share * 100:.1f}% of this area, and {percent:.1f}% of those plants look dry "
            "or short of water."
        )
    elif question_id == "built_up":
        bare = float(np.mean(bare_like[region]))
        extra = {"secondary_label": "Bare sand or soil", "secondary_fraction": round(bare, 4)}
        answer = f"About {percent:.1f}% of this area is built-up (buildings, roads and paved ground)."
        if bare >= 0.20:
            answer += f" Note: about {bare * 100:.0f}% is bare sand or soil, so check the picture."
    elif question_id == "open_water":
        answer = f"Open water covers {percent:.1f}% of this area."
        removed = float(np.mean(not_water[region]))
        if removed >= 0.005:
            extra = {
                "secondary_label": "Water-like but not water (snow, ice, roofs)",
                "secondary_fraction": round(removed, 4),
            }
            answer += f" Another {removed * 100:.1f}% looked like water but is snow, roofs or shadow, so it is not counted."
    else:  # bare_soil
        answer = f"Bare soil or dry open ground covers {percent:.1f}% of this area."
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


def _ndvi(bands: dict[str, np.ndarray]) -> np.ndarray:
    return _nd(np.nan_to_num(bands["B08"]), np.nan_to_num(bands["B04"]))[0]


def built_change_masks(
    before: dict[str, np.ndarray], after: dict[str, np.ndarray], pixel_m: float = 10.0
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Built-up in each picture (the Optical built-up rule) and the pixels that really changed.

    Two pictures years apart differ in haze, sun and sensor processing, so pixels near the built-up
    cut-off flip both ways. Only a clear change of a whole ~100 m block counts: from mostly open
    (built-up share below CHANGE_OPEN_MAX) to mostly built (at least CHANGE_BUILT_MIN), or back.
    """
    before_built, _ = built_up_mask(before, pixel_m)
    after_built, _ = built_up_mask(after, pixel_m)
    # Built-up share of each ~100 m block: single pixels flip with haze, whole blocks do not.
    radius = _radius(BUILT_FILL_WINDOW_M, pixel_m)
    before_sure = _box_mean(before_built.astype("float32"), radius)
    after_sure = _box_mean(after_built.astype("float32"), radius)
    # A river that was a dry sandy bed in one picture and full in the other is not built-up change.
    water = np.zeros(before_built.shape, dtype=bool)
    for bands in (before, after):
        mndwi, _ = _nd(np.nan_to_num(bands["B03"]), np.nan_to_num(bands["B11"]))
        water |= _box_mean((mndwi > 0).astype("float32"), radius) > 0.2
    # Ground that simply got greener (park trees grown, a wetter year) was never really built-up:
    # pulling down buildings leaves bare ground, not plants. Ahmedabad: the "lost" blocks went from
    # NDVI 0.22 to 0.41 - trees, not demolition.
    greener = _box_mean(_ndvi(after) - _ndvi(before), radius) > CHANGE_GREENER
    gained = (after_sure >= CHANGE_BUILT_MIN) & (before_sure < CHANGE_OPEN_MAX) & ~water
    lost = (before_sure >= CHANGE_BUILT_MIN) & (after_sure < CHANGE_OPEN_MAX) & ~water & ~greener
    return before_built, after_built, gained, lost
