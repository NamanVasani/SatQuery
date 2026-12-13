"""Fixes from the final real-use run (13 Dec 2026): night lights, built-up change, vegetation water,
land cover sand, scene choice and radar water."""

import json
from datetime import datetime, timezone

import httpx
import numpy as np

from app import nightlights
from app.cdse import CDSEClient
from app.models import Scene
from app.optical_questions import built_change_masks, measure_bands
from app.sar_questions import apply_dry_land_check, despeckle, dry_land_check, sar_measure
from app.satellite_model import sand_is_not_built

BANDS = ("B02", "B03", "B04", "B08", "B11")
ROOF = (0.10, 0.11, 0.13, 0.17, 0.21)
SHADOW = (0.04, 0.045, 0.05, 0.07, 0.08)
TREE = (0.03, 0.06, 0.04, 0.35, 0.16)
SAND = (0.12, 0.17, 0.22, 0.27, 0.35)
WATER = (0.06, 0.07, 0.05, 0.03, 0.02)


def city(size=60, block=2, a=ROOF, b=SHADOW):
    rows, cols = np.indices((size, size))
    first = (rows // block + cols // block) % 2 == 0
    return {band: np.where(first, a[i], b[i]).astype("float32") for i, band in enumerate(BANDS)}


def flat(values, size=60):
    return {band: np.full((size, size), values[i], dtype="float32") for i, band in enumerate(BANDS)}


# ---------------------------------------------------------------- night lights


def test_lit_area_never_exceeds_the_box():
    # Ahmedabad 10 km: the grid snaps outward to NASA's 15" pixels, so counting pixels gave 109 km² of
    # lit ground inside a 100 km² box.
    bbox = (72.5226, 22.9776, 72.6202, 23.0674)  # about 10 x 10 km
    grid = np.full((24, 25), 30.0)  # every pixel lit, grid a bit bigger than the box
    lit = nightlights.lit_area_km2(grid, bbox)
    assert lit <= nightlights.box_area_km2(bbox) + 0.1
    assert 95 < lit < 105


def test_night_lights_summary_uses_plain_words_and_one_decimal():
    series = [{"period": "2016", "mean": 20.123}, {"period": "2025", "mean": 26.994}]
    text = nightlights.summary_text("Ahmedabad", series, 34.1, [], [], [], False)
    assert "nW" not in text and "26.994" not in text and "27.0" in text


# ---------------------------------------------------------------- built-up change


def test_same_city_twice_shows_no_built_up_loss():
    # Haze and light differences between years must not read as "built-up land lost".
    before = city()
    after = {k: v * 1.12 for k, v in city().items()}
    _, _, gained, lost = built_change_masks(before, after)
    assert lost.mean() == 0 and gained.mean() == 0


def test_city_growing_into_open_land_is_a_gain_and_trees_are_not_a_loss():
    open_land = flat(SAND)
    built = city()
    _, _, gained, lost = built_change_masks(open_land, built)
    assert gained.mean() > 0.5 and lost.mean() == 0
    # Built-looking ground that turned green (trees grown) is not "buildings removed".
    _, _, _, lost = built_change_masks(city(a=ROOF, b=SHADOW), flat(TREE))
    assert lost.mean() == 0


def test_change_picks_the_before_picture_from_the_same_time_of_year():
    from app.main import same_season_scene

    def scene(day, cloud):
        return Scene(id=day, datetime=datetime.fromisoformat(day).replace(tzinfo=timezone.utc), cloud_cover=cloud, bbox=[0, 0, 1, 1])

    before = [scene("2017-07-10", 1), scene("2017-12-14", 4), scene("2017-12-20", 40)]
    assert same_season_scene(before, scene("2026-12-07", 0)).id == "2017-12-14"


# ---------------------------------------------------------------- vegetation never counts water


def test_water_is_never_vegetation_even_under_floating_plants():
    bands = flat(TREE)
    mask = np.ones((60, 60), dtype=bool)
    reference = np.zeros((60, 60), dtype=bool)
    reference[:, :30] = True  # official river: plants floating on it (Tapi, Surat)
    stats, answer = measure_bands("vegetation", bands, mask, water_reference=reference)
    assert abs(stats.target_fraction - 0.5) < 1e-6
    assert answer == "Vegetation covers 50.0% of this area."
    open_water = flat(WATER)
    stats, _ = measure_bands("vegetation", open_water, mask)
    assert stats.target_fraction == 0


def test_vegetation_highlight_leaves_water_unpainted():
    from app.providers import highlight_rgba

    bands = flat(TREE)
    reference = np.zeros((60, 60), dtype=bool)
    reference[:, :30] = True
    rgba = highlight_rgba("ndvi", bands, np.ones((60, 60), dtype=bool), 10.0, reference)
    painted = rgba[..., 1] >= 0.75
    assert not painted[:, :30].any() and painted[:, 30:].all()


# ---------------------------------------------------------------- built-up meaning and false built-up


def test_ploughed_bare_field_with_busy_texture_is_not_built_up():
    # Punjab after harvest: fields reflect far more short-wave infrared than visible light.
    field = city(a=(0.06, 0.08, 0.10, 0.18, 0.26), b=(0.05, 0.07, 0.09, 0.16, 0.24), block=3)
    stats, _ = measure_bands("built_up", field, np.ones((60, 60), dtype=bool))
    assert stats.target_fraction == 0


# ---------------------------------------------------------------- land cover


def test_land_cover_moves_sand_from_built_up_to_other_land():
    refl = np.stack([flat(SAND)[b] for b in BANDS] + [np.full((60, 60), 0.3, dtype="float32")])
    labels = np.ones((60, 60), dtype="uint8")  # model said built-up everywhere
    out = sand_is_not_built(labels, refl, (55.2, 25.2, 55.21, 25.21))
    assert (out == 0).all()
    roofs = np.stack([city()[b] for b in BANDS] + [np.full((60, 60), 0.2, dtype="float32")])
    assert (sand_is_not_built(labels, roofs, (55.2, 25.2, 55.21, 25.21)) == 1).all()


def test_scene_search_prefers_the_newest_clear_picture():
    # Dubai: the catalogue sorted by exact cloud % and handed back 19 Oct (0.02%) before 13 Dec (0.15%).
    def feature(day, cloud):
        return {
            "id": day, "bbox": [55, 25, 56, 26], "collection": "sentinel-2-l2a",
            "geometry": {"type": "Polygon", "coordinates": [[[54, 24], [57, 24], [57, 27], [54, 27], [54, 24]]]},
            "properties": {"datetime": f"{day}T06:50:00Z", "eo:cloud_cover": cloud},
        }

    body = {"features": [feature("2026-10-19", 0.02), feature("2026-09-29", 0.02), feature("2026-12-13", 0.15)]}
    response = httpx.Response(200, content=json.dumps(body).encode())
    client = CDSEClient.__new__(CDSEClient)
    client._scene_cache = {}
    scenes = client._catalogue_scenes(response, "sentinel-2-l2a", rank_bbox=[55.2, 25.2, 55.3, 25.3])
    assert scenes[0].id == "2026-12-13"


# ---------------------------------------------------------------- radar water


def test_wind_roughened_river_counts_as_water_and_answer_is_one_sentence():
    # Rotterdam: river VV about -15 dB (wind) but VH about -22 dB; land VH about -14 dB.
    vv = np.full((100, 100), -8.0, dtype="float32")
    vh = np.full((100, 100), -14.0, dtype="float32")
    vv[:, :20], vh[:, :20] = -15.0, -22.5
    vv, vh = despeckle(vv, 10.0), despeckle(vh, 10.0)
    _, answer, fractions = sar_measure("surface_water", vv.ravel(), vh.ravel())
    assert 0.17 < fractions["surface_water"] < 0.23
    check = dry_land_check(vv.ravel(), vh.ravel(), np.full(vv.size, 0.3), np.zeros(vv.size))
    answer, share = apply_dry_land_check("surface_water", answer, fractions, check)
    assert answer == f"About {share * 100:.1f}% of this area is water."


def test_despeckle_keeps_a_noisy_lake_whole():
    rng = np.random.default_rng(1)
    lake = -20 + rng.normal(0, 3.5, (80, 80)).astype("float32")  # speckle pushes single pixels above -17
    raw = float(np.mean(lake < -17))
    smooth = float(np.mean(despeckle(lake, 10.0) < -17))
    assert smooth > raw and smooth > 0.95
