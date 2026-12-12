"""Two-date and sea radar questions on realistic Sentinel-1 backscatter (dB)."""
from datetime import datetime, timezone

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.main import app, service
from app.models import ProcessingProvenance, Scene
from app.sar_change import change_answer, change_masks, label_blobs, sea_answer, sea_masks
from app.sar_questions import sar_target

RNG = np.random.default_rng(7)
N = 80


def speckled(mean_db, shape=(N, N)):
    """Realistic single-look-ish speckle: exponential intensity around the mean (linear power)."""
    linear = 10 ** (np.asarray(mean_db, dtype="float64") / 10) * RNG.gamma(4.4, 1 / 4.4, shape)
    return (10 * np.log10(linear)).astype("float32")


def test_flood_spreading_is_measured_and_dry_land_is_not():
    farmland = np.full((N, N), -10.0)  # VV of moist fields
    after = farmland.copy(); after[:, :40] = -22.0  # left half flooded (smooth water)
    vh0, vh1 = farmland - 7, after - 7
    valid = np.ones((N, N), bool)
    masks = change_masks(speckled(farmland), speckled(vh0), speckled(after), speckled(vh1), valid)
    text, share, extra = change_answer("flood_change", masks, "01 Jul 2025", "20 Jul 2025")
    assert 0.40 < share < 0.55  # about half of the area (edges lose a little to despeckling)
    assert extra["decrease_fraction"] < 0.01
    assert text.startswith("Water spread between 01 Jul 2025 and 20 Jul 2025")


def test_unchanged_area_reports_almost_no_change_despite_speckle():
    vv = np.full((N, N), -9.0); vh = np.full((N, N), -15.0); valid = np.ones((N, N), bool)
    masks = change_masks(speckled(vv), speckled(vh), speckled(vv), speckled(vh), valid)
    for target in ("flood_change", "forest_loss", "new_construction", "crop_activity", "surface_change"):
        _, share, _ = change_answer(target, masks, "a", "b")
        assert share < 0.02, target


def test_forest_clearing_shows_as_vh_drop():
    vh0 = np.full((N, N), -13.0); vv0 = np.full((N, N), -7.5)  # forest: strong volume scattering
    vh1 = vh0.copy(); vv1 = vv0.copy(); vh1[20:60, 20:60] = -19.0; vv1[20:60, 20:60] = -10.0  # cleared to bare soil
    masks = change_masks(speckled(vv0), speckled(vh0), speckled(vv1), speckled(vh1), np.ones((N, N), bool))
    text, share, _ = change_answer("forest_loss", masks, "a", "b")
    assert 0.18 < share < 0.30  # 1600 / 6400 = 25%
    assert "clearing" in text


def test_new_buildings_need_a_big_rise_to_very_bright():
    vv0 = np.full((N, N), -12.0); vv1 = vv0.copy(); vv1[:10, :10] = 2.0  # new block: double bounce
    vv1[40:, :] = -10.0  # mild 2 dB brightening (wet soil) must NOT count
    vh0, vh1 = vv0 - 7, vv1 - 7
    masks = change_masks(speckled(vv0), speckled(vh0), speckled(vv1), speckled(vh1), np.ones((N, N), bool))
    _, share, _ = change_answer("new_construction", masks, "a", "b")
    assert 0.01 < share < 0.025  # 100 / 6400 = 1.6%


def test_crop_growth_and_harvest_are_split():
    vv0 = np.full((N, N), -12.0); vh0 = np.full((N, N), -20.0)
    vv1 = vv0.copy(); vh1 = vh0.copy()
    vh1[:, :30] = -14.0  # crops grew (VH +6 dB)
    vh0[:, 50:] = -14.0; vh1[:, 50:] = -21.0  # harvested (VH -7 dB)
    masks = change_masks(speckled(vv0), speckled(vh0), speckled(vv1), speckled(vh1), np.ones((N, N), bool))
    _, _, extra = change_answer("crop_activity", masks, "a", "b")
    assert 0.30 < extra["increase_fraction"] < 0.40 and 0.30 < extra["decrease_fraction"] < 0.40


def ship_scene():
    vv = speckled(np.full((N, N), -18.0))  # wind-roughened sea
    for y, x in ((10, 10), (30, 50), (60, 20)):
        vv[y:y + 2, x:x + 3] = 3.0  # steel hulls: very bright point targets
    return vv


def test_ships_are_counted_on_sea():
    vv = ship_scene(); valid = np.ones((N, N), bool)
    text, _, extra = sea_answer("ships", sea_masks(vv, valid), valid, 10.0)
    assert extra["object_count"] == 3 and text.startswith("About 3 bright objects")


def test_ships_refused_over_land():
    vv = speckled(np.full((N, N), -8.0)); valid = np.ones((N, N), bool)  # city/fields: no dark sea
    text, share, _ = sea_answer("ships", sea_masks(vv, valid), valid, 10.0)
    assert share == 0 and text.startswith("Not enough open sea")


def test_calm_patch_on_windy_sea_and_windless_sea_refused():
    sea = np.full((N, N), -16.0); sea[30:50, 30:60] = -24.0  # slick dampens capillary waves
    vv = speckled(sea); valid = np.ones((N, N), bool)
    text, share, _ = sea_answer("dark_slick", sea_masks(vv, valid), valid, 10.0)
    assert 0.05 < share < 0.12 and "oil films" in text
    calm = speckled(np.full((N, N), -24.0))
    text, share, _ = sea_answer("dark_slick", sea_masks(calm, valid), valid, 10.0)
    assert share == 0 and "almost windless" in text


def test_blob_labelling():
    mask = np.zeros((6, 6), bool); mask[0, 0] = mask[1, 1] = True; mask[4, 4] = True
    assert sorted(label_blobs(mask)) == [1, 2]


@pytest.mark.parametrize("question,expected", [
    ("How did the flood extent change?", "flood_change"),
    ("Count the ships in this port", "ships"),
    ("Any oil spill near the coast?", "dark_slick"),
    ("Is there deforestation?", "forest_loss"),
    ("Any new buildings or new construction?", "new_construction"),
    ("Has the harvest started?", "crop_activity"),
    ("Was there a landslide?", "surface_change"),
])
def test_questions_route(question, expected):
    assert sar_target(question) == expected


def prov(scene):
    return ProcessingProvenance(collection=scene.collection, time_from=scene.datetime, time_to=scene.datetime,
                                mosaicking_order="fixture", sources=[], raster_sha256="a" * 64)


class TwoDateCDSE:
    def __init__(self): self.windows = []
    async def search_sar(self, params):
        self.windows.append((params.date_from, params.date_to))
        day = params.date_to
        return [Scene(id=f"S1_{day}", datetime=datetime(day.year, day.month, day.day, tzinfo=timezone.utc), cloud_cover=0,
                      bbox=params.bbox, collection="sentinel-1-grd", relative_orbit=12)]
    async def sar_data(self, request, scene):
        vv = np.full((40, 40), -10.0, "float32")
        if scene.datetime.month == 3: vv[:, :20] = -23.0
        return vv, vv - 7, np.ones((40, 40), bool), prov(scene)


def test_two_date_api_compares_start_and_end_windows():
    fake = TwoDateCDSE(); app.dependency_overrides[service] = lambda: fake
    try:
        client = TestClient(app)
        body = {"west": 72.5, "south": 22.9, "east": 72.7, "north": 23.1, "date_from": "2025-01-01", "date_to": "2025-03-01",
                "width": 256, "height": 256, "question": "flood change", "question_id": "flood_change"}
        r = client.post("/api/analysis/sar", json=body)
        assert r.status_code == 200, r.text
        data = r.json()
        assert data["before_scene"]["id"] != data["scene"]["id"] and data["intent"] == "radar_change"
        assert data["map_png"].startswith("data:image/png;base64,") and data["map_legend"]
        assert 0.4 < data["statistics"]["target_fraction"] < 0.55
        short = client.post("/api/analysis/sar", json={**body, "date_to": "2025-01-10"})
        assert short.status_code == 422 and "at least 24 days" in short.json()["detail"]
    finally:
        app.dependency_overrides.pop(service, None)


def test_coastline_and_piers_are_not_counted_as_ships():
    """Deep QA P09: Mumbai harbour counted 205 'ships' because shoreline/pier pixels passed the test."""
    big = 160
    sea = np.full((big, big), -18.0)
    sea[:, :70] = -6.0  # land (city) on the left
    rng = np.random.default_rng(3)
    vv = sea + rng.normal(0, 1.0, sea.shape)
    for y in range(5, big, 9):  # bright pier/dock pixels sticking out of the shore
        vv[y : y + 2, 70:73] = 4.0
    for y, x in ((30, 120), (80, 140), (130, 115)):  # three real boats far offshore
        vv[y : y + 2, x : x + 3] = 3.0
    valid = np.ones_like(vv, dtype=bool)
    _, _, extra = sea_answer("ships", sea_masks(vv, valid), valid, 10.0)
    assert extra["object_count"] == 3


def test_rough_sea_counts_as_water_with_vh():
    """Regression: Rotterdam Maasvlakte, half sea, wind-roughened (VV about -10 dB) was refused as 7% water."""
    vv = np.full((N, N), -7.0); vh = np.full((N, N), -13.0)  # port land: bright in both channels
    vv[:, N // 2:] = -10.0; vh[:, N // 2:] = -25.0  # rough sea: VV medium, VH very dark
    vv = speckled(vv); vh = speckled(vh); valid = np.ones((N, N), bool)
    vv[20:22, 70:73] = 3.0  # one ship on the rough sea
    without_vh = sea_answer("ships", sea_masks(vv, valid), valid, 10.0)[0]
    assert without_vh.startswith("Not enough open sea")
    text, _, extra = sea_answer("ships", sea_masks(vv, valid, vh), valid, 10.0)
    assert 0.40 < extra["sea_fraction"] < 0.60
    assert extra["object_count"] == 1


def test_bright_land_is_not_rough_sea():
    vv = speckled(np.full((N, N), -9.0)); vh = speckled(np.full((N, N), -15.0)); valid = np.ones((N, N), bool)
    text, share, _ = sea_answer("ships", sea_masks(vv, valid, vh), valid, 10.0)
    assert share == 0 and text.startswith("Not enough open sea")


def test_sar_pass_covering_whole_box_is_used_first():
    """Regression: two radar dates joined across the box left a visible seam."""
    from app.providers import rank_sar_items

    def item(name, day, ring):
        return {"id": name, "properties": {"datetime": f"2026-11-{day:02d}T06:00:00Z"},
                "geometry": {"type": "Polygon", "coordinates": [ring]}}

    box = [4.0, 51.9, 4.1, 52.0]
    whole = [[3.0, 51.0], [5.0, 51.0], [5.0, 53.0], [3.0, 53.0], [3.0, 51.0]]
    half = [[4.05, 51.0], [5.0, 51.0], [5.0, 53.0], [4.05, 53.0], [4.05, 51.0]]
    items = [item("partial-new", 20, half), item("whole-older", 17, whole), item("old", 1, whole)]
    assert [i["id"] for i in rank_sar_items(items, box)] == ["whole-older", "partial-new", "old"]
