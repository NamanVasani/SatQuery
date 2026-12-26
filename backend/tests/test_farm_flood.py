"""Farm health and Flood check with recorded-style values (no live Copernicus calls)."""

import asyncio
import base64
import io
from datetime import date, datetime, timezone

import numpy as np
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from PIL import Image
from rasterio.io import MemoryFile
from rasterio.transform import from_bounds

from app import farm_health as fh
from app import flood_check as fc
from app.farm_flood_routes import shared_client
from app.main import app
from app.models import Scene

FIELD = dict(west=72.5000, south=23.0000, east=72.5060, north=23.0050)  # ~600 m x 550 m near Ahmedabad
TODAY = date(2026, 12, 10)


def scene(day: str, cloud=5.0, collection="sentinel-2-l2a", sid=None):
    return Scene(
        id=sid or f"S-{day}",
        datetime=datetime.fromisoformat(day).replace(hour=5, tzinfo=timezone.utc),
        cloud_cover=cloud,
        bbox=[72.0, 22.5, 73.0, 23.5],
        collection=collection,
    )


def tiff(bands: list[np.ndarray], bbox) -> bytes:
    rows, cols = bands[0].shape
    with MemoryFile() as memory:
        with memory.open(
            driver="GTiff", height=rows, width=cols, count=len(bands), dtype="float32",
            crs="EPSG:4326", transform=from_bounds(*bbox, cols, rows),
        ) as dataset:  # fmt: skip
            for index, band in enumerate(bands, start=1):
                dataset.write(band.astype("float32"), index)
        return memory.read()


def field_values(shape, ndvi, ndmi, weak_ne=0.0, dry_ne=0.0, clear=1.0):
    """Typical surface values: uniform crop with an optional weak/dry north-east corner."""
    rng = np.random.default_rng(7)
    v = ndvi + rng.normal(0, 0.02, shape)
    m = ndmi + rng.normal(0, 0.015, shape)
    rows, cols = shape
    ne = (slice(0, rows // 3), slice(2 * cols // 3, cols))
    v[ne] *= 1 - weak_ne
    m[ne] -= dry_ne
    mask = np.ones(shape)
    if clear < 1:
        mask[: int(rows * (1 - clear)), :] = 0  # cloud over the northern part
    return v, m, mask


class FakeFarmClient:
    """Catalogue gives one scene per month; each scene date maps to field values."""

    def __init__(self, season: dict, quota_after=None):
        self.season = season  # "YYYY-MM" -> (date, ndvi, ndmi, weak_ne, dry_ne, clear) or None
        self.process_calls = 0
        self.quota_after = quota_after

    async def search(self, params):
        month = params.date_from.strftime("%Y-%m")
        item = self.season.get(month)
        return [scene(item[0])] if item else []

    async def _process(self, request, scene_, evalscript, media_type):
        assert "B11" in evalscript and request.date_from == request.date_to == scene_.datetime.date()
        self.process_calls += 1
        if self.quota_after is not None and self.process_calls > self.quota_after:
            raise HTTPException(502, "Sentinel Hub image processing failed (403)")
        item = self.season[scene_.datetime.strftime("%Y-%m")]
        v, m, mask = field_values((request.height, request.width), *item[1:])
        return tiff([v, m, mask], request.bbox), None


SEASON = {
    "2026-07": ("2026-07-20", 0.30, -0.02, 0.0, 0.0, 0.2),  # monsoon cloud: mostly hidden
    "2026-08": None,  # no scene under the cloud limit
    "2026-09": ("2026-09-14", 0.55, 0.15, 0.0, 0.0, 1.0),
    "2026-10": ("2026-10-09", 0.72, 0.25, 0.25, 0.0, 1.0),
    "2026-11": ("2026-11-13", 0.78, 0.28, 0.26, 0.12, 1.0),
    "2026-12": ("2026-12-03", 0.80, 0.30, 0.27, 0.12, 0.95),
}


def run_farm(client, **extra):
    request = fh.FarmHealthRequest(**FIELD, **extra)
    return asyncio.run(fh.run_farm_health(client, request, today=TODAY))


def test_field_grid_is_native_10m():
    assert fh.field_grid([72.5, 23.0, 72.506, 23.005]) == (61, 55)
    assert fh.field_grid([72.5, 23.0, 72.52, 23.02]) == (205, 221)  # 2 km field: still 10 m
    assert max(fh.field_grid([72.5, 23.0, 72.8, 23.3])) == 300  # 30 km: coarser (~110 m) pixels, capped side


def test_month_windows_cross_year():
    windows = fh.month_windows(date(2026, 2, 10), 3)
    assert windows == [
        (date(2025, 12, 1), date(2025, 12, 31)),
        (date(2026, 1, 1), date(2026, 1, 31)),
        (date(2026, 2, 1), date(2026, 2, 10)),
    ]


def test_health_score_bands():
    assert fh.health_score(0.80, 0.30) >= 85
    assert fh.score_label(fh.health_score(0.80, 0.30)) == "Good"
    assert fh.score_label(fh.health_score(0.15, -0.10)) == "Low"
    assert fh.health_score(0.15, -0.10) == 0


def test_farm_health_season_curve_patches_and_notes():
    client = FakeFarmClient(SEASON)
    result = run_farm(client)
    statuses = [p["status"] for p in result["timeline"]]
    assert statuses == ["too_cloudy", "no_scene", "ok", "ok", "ok", "ok"]
    assert client.process_calls == 5  # one processing call per month with a scene, none for empty months
    assert result["latest_date"] == "2026-12-03"
    assert result["score_label"] == "Good"
    assert 0.75 < result["latest_ndvi"] < 0.82
    assert 0.05 < result["patch_shares"]["weak"] < 0.2  # north-east corner is about 1/9 of the field
    # The weak corner is also drier: it is counted once, so the groups add up to the whole field.
    assert sum(result["patch_shares"].values()) == pytest.approx(1, abs=0.001)
    groups = {g["id"]: g["percent"] for g in result["patch_groups"]}
    assert sum(groups.values()) == 100 and groups["weak_and_dry"] >= 5
    assert result["season_state"] == "growing"
    notes = " ".join(result["notes"])
    assert "north-east part of the field is" in notes and "since October 2026" in notes
    assert "irrigation" in notes and "drier leaves" in notes
    assert "Not agronomic advice" in result["limitations"][0]
    image = Image.open(io.BytesIO(base64.b64decode(result["patch_map_png"])))
    w, h = fh.field_grid(result["bbox"])
    assert image.mode == "RGBA" and image.size == (1920, round(1920 * h / w))  # Full HD, sharp squares
    # The weak corner is red, the rest light green.
    pixels = np.array(image)
    assert tuple(pixels[120, -20][:3]) in {(220, 38, 38), (127, 29, 29)}
    assert tuple(pixels[-20, 20][:3]) == (34, 160, 80)


def test_source_switch_mid_run_does_not_mix_result_shapes(monkeypatch):
    # Live bug (Brazil, 22 Dec): Copernicus became unusable during a run (quota -> backup source).
    # The path was chosen twice, so the processing rows were never unwrapped: a 500.
    answers = iter([False, True, True, True])
    monkeypatch.setattr(fh, "use_direct_reads", lambda client: next(answers))
    result = run_farm(FakeFarmClient(SEASON))
    assert [p["status"] for p in result["timeline"]][-1] == "ok"


def test_even_field_gets_even_growth_note():
    season = {
        "2026-11": ("2026-11-13", 0.6, 0.2, 0.0, 0.0, 1.0),
        "2026-12": ("2026-12-03", 0.75, 0.25, 0.0, 0.0, 1.0),
    }
    result = run_farm(FakeFarmClient(season), months=2)
    notes = " ".join(result["notes"])
    assert "growth looks even" in notes and "the crop is growing" in notes


def test_bare_field_skips_patch_checks():
    season = {
        "2026-11": ("2026-11-13", 0.7, 0.2, 0.0, 0.0, 1.0),
        "2026-12": ("2026-12-03", 0.16, -0.08, 0.3, 0.0, 1.0),
    }
    result = run_farm(FakeFarmClient(season), months=2)
    assert result["patch_shares"]["weak"] == 0
    # Regression (Ludhiana): score 6/100 "mostly bare" must not also say "Healthy 100% of the field".
    assert result["patch_shares"]["healthy"] == 0 and result["patch_shares"]["bare"] == 1.0
    notes = " ".join(result["notes"])
    assert "harvest" in notes and "bare or fallow" in notes
    assert result["score_label"] == "Bare"  # between crops: not "Low" health


def test_field_after_the_season_is_not_called_low():
    """Punjab in the gap between crops scored 20 "Low" as if the crop were sick."""
    def points(*rows):
        return [{"ndvi_mean": n, "score": fh.health_score(n, w)} for n, w in rows]

    assert fh.season_state(points((0.75, 0.3), (0.6, 0.1), (0.34, -0.05))) == "off_season"
    assert fh.score_label(20, False, True) == "Outside the growing season"
    assert fh.season_state(points((0.4, 0.1), (0.6, 0.2), (0.75, 0.3))) == "growing"
    assert fh.season_state(points((0.7, 0.2), (0.5, 0.0), (0.14, -0.1))) == "bare"
    # A thin crop that never was much greener is still a low score, not "no season".
    assert fh.season_state(points((0.42, 0.0), (0.4, 0.0), (0.38, 0.0))) == "growing"


def test_patch_groups_always_add_to_100():
    rng = np.random.default_rng(3)
    for _ in range(50):
        classes = rng.integers(0, 6, (7, 9)).astype("uint8")
        assert sum(g["percent"] for g in fh.patch_groups(classes)) == 100
    assert fh.patch_groups(np.zeros((3, 3), "uint8")) == []


def test_quota_exhausted_mid_season_keeps_processed_points():
    result = run_farm(FakeFarmClient(SEASON, quota_after=2))
    statuses = [p["status"] for p in result["timeline"]]
    assert statuses.count("not_processed") == 3 and result["quota_limited"]


def test_quota_exhausted_from_start_is_friendly_503():
    with pytest.raises(HTTPException) as caught:
        run_farm(FakeFarmClient(SEASON, quota_after=0))
    assert caught.value.status_code == 503 and "allowance" in caught.value.detail


def test_all_cloudy_is_404_with_worldwide_hint():
    with pytest.raises(HTTPException) as caught:
        run_farm(FakeFarmClient({"2026-12": ("2026-12-03", 0.7, 0.2, 0, 0, 0.1)}))
    assert caught.value.status_code == 404 and "rainy or cloudy season" in caught.value.detail
    assert "monsoon" not in caught.value.detail


@pytest.mark.parametrize(
    "box",
    [
        dict(west=72.5, south=23.0, east=72.9, north=23.01),  # too wide (over 30 km)
        dict(west=72.5, south=23.0, east=72.5005, north=23.01),  # too narrow
    ],
)
def test_field_size_limits(box):
    with pytest.raises(ValueError):
        fh.FarmHealthRequest(**box)


# ---------- Flood check ----------

AREA = dict(west=72.40, south=22.90, east=72.60, north=23.10)


@pytest.fixture(autouse=True)
def flood_grid_512(monkeypatch):
    """The fake radar scenes below are drawn on a 512-pixel grid; the flood maths scales with GRID."""
    monkeypatch.setattr(fc, "GRID", 512)


def backscatter(flood=False, desert=False, river=True, seed=1):
    """Gamma0 VV in dB: farmland about -11 dB, calm water about -21 dB, dry sand about -19 dB."""
    rng = np.random.default_rng(seed)
    vv = -11 + rng.normal(0, 1.2, (fc.GRID, fc.GRID))
    if river:
        vv[:, 20:40] = -21 + rng.normal(0, 1.0, (fc.GRID, 20))
    if desert:
        vv[400:, :] = -19 + rng.normal(0, 1.0, (112, fc.GRID))
    if flood:
        vv[100:228, 100:356] = -20 + rng.normal(0, 1.0, (128, 256))  # 1/8 of the box flooded
    return vv.astype("float32")


class FakeRadarClient:
    def __init__(self, recent=True, quota=False, flood=True, desert=False, optical=False):
        self.recent, self.quota, self.flood, self.desert, self.optical = recent, quota, flood, desert, optical
        self.sar_calls = 0

    async def search_sar(self, params):
        if params.date_to.month in (2, 3, 4):
            return [scene("2026-04-12", 0, "sentinel-1-grd", "S1-REF")]
        return [scene("2026-12-05", 0, "sentinel-1-grd", "S1-NOW")] if self.recent else []

    async def search(self, params):
        return [scene("2026-12-06", 3)] if self.optical else []

    async def band_data(self, request, scene_):
        shape = (fc.GRID, fc.GRID)
        ones = np.ones(shape, dtype="float32")
        # Bare dry soil where the "flood" patch is: MNDWI < 0, BSI > 0.1.
        bands = {
            "B02": ones * 0.08,
            "B03": ones * 0.10,
            "B04": ones * 0.20,
            "B08": ones * 0.22,
            "B11": ones * 0.35,
        }
        clear = np.ones(shape, dtype=bool)
        for name in bands:
            bands[name][:100, :] = {"B02": 0.04, "B03": 0.06, "B04": 0.05, "B08": 0.30, "B11": 0.15}[
                name
            ]  # crops
        return bands, clear, None

    async def sar_data(self, request, scene_):
        self.sar_calls += 1
        if self.quota:
            raise HTTPException(502, "Sentinel-1 processing failed (403)")
        now = scene_.id == "S1-NOW"
        vv = backscatter(flood=now and self.flood, desert=self.desert, seed=2 if now else 3)
        return vv, vv - 6, np.ones(vv.shape, dtype=bool), None


@pytest.fixture
def no_dem(monkeypatch):
    async def none(client, bbox):
        return None

    monkeypatch.setattr(fc, "fetch_dem", none)


def run_flood(client, **extra):
    return asyncio.run(fc.run_flood_check(client, fc.FloodCheckRequest(**AREA, **extra), today=TODAY))


def test_dry_season_window_india_and_south():
    assert fc.dry_season_window(date(2026, 8, 20), 23.0) == (date(2026, 2, 1), date(2026, 4, 30))
    assert fc.dry_season_window(date(2026, 3, 10), 23.0) == (date(2025, 2, 1), date(2025, 4, 30))
    assert fc.dry_season_window(date(2026, 12, 1), -8.0) == (date(2026, 8, 1), date(2026, 10, 31))


def test_flood_detected_with_area_and_dates(no_dem):
    result = run_flood(FakeRadarClient())
    assert result["flooded"] and result["answer"].startswith("Yes")
    assert 0.11 < result["flooded_share"] < 0.14  # 1/8 of the box, river excluded
    total = fc.area_km2(result["bbox"])
    assert result["flooded_km2"] == pytest.approx(total / 8, rel=0.08)
    assert result["permanent_water_km2"] > 0  # river is shown but not counted
    assert (
        result["latest_scene"]["date"] == "2026-12-05" and result["reference_scene"]["date"] == "2026-04-12"
    )
    assert not result["terrain_masked"] and any("DEM" in note for note in result["notes"])
    image = np.array(Image.open(io.BytesIO(base64.b64decode(result["flood_map_png"]))))
    assert tuple(image[160, 200][:3]) == (6, 182, 212)  # new water
    assert tuple(image[160, 30][:3]) == (30, 58, 138)  # river


def test_no_flood_and_desert_is_not_flood(no_dem):
    result = run_flood(FakeRadarClient(flood=False, desert=True))
    assert not result["flooded"] and result["flooded_share"] < 0.005
    assert result["answer"].startswith("No clear flooding")
    assert any("already dark in the dry season" in note for note in result["notes"])


def test_steep_terrain_is_masked(monkeypatch):
    async def hills(client, bbox):
        dem = np.zeros((fc.GRID, fc.GRID), dtype="float32")
        dem[:, 256:] = np.arange(fc.GRID - 256) * 10.0  # ~25 deg slope on the eastern half
        return dem

    monkeypatch.setattr(fc, "fetch_dem", hills)
    result = run_flood(FakeRadarClient())
    assert result["terrain_masked"]
    # Flood block spans x 100-356: the part on the slope is left out.
    assert result["flooded_km2"] < fc.area_km2(result["bbox"]) / 8 * 0.7


def test_dry_ground_check_removes_bare_soil(no_dem):
    result = run_flood(FakeRadarClient(optical=True))
    assert result["dry_ground_checked"]
    assert result["flooded_share"] < 0.01
    assert any("dry bare soil" in note for note in result["notes"])


def test_no_recent_scene_message(no_dem):
    with pytest.raises(HTTPException) as caught:
        run_flood(FakeRadarClient(recent=False))
    assert caught.value.status_code == 404 and "No Sentinel-1 radar pass" in caught.value.detail


def test_flood_quota_is_friendly(no_dem):
    with pytest.raises(HTTPException) as caught:
        run_flood(FakeRadarClient(quota=True))
    assert caught.value.status_code == 503 and "allowance" in caught.value.detail


def test_slope_degrees_flat_and_ramp():
    flat = fc.slope_degrees(np.zeros((10, 10)), [72.0, 23.0, 72.01, 23.01])
    assert float(flat.max()) == 0
    ramp = np.tile(np.arange(10) * 11.0, (10, 1))  # ~11 m rise per ~102 m pixel ≈ 6 degrees
    assert 5 < float(fc.slope_degrees(ramp, [72.0, 23.0, 72.01, 23.01]).mean()) < 7


def test_box_smooth_reduces_speckle():
    rng = np.random.default_rng(0)
    noisy = (-11 + rng.normal(0, 2, (64, 64))).astype("float32")
    smooth = fc.box_smooth(noisy, np.ones_like(noisy, dtype=bool))
    assert smooth.std() < noisy.std() * 0.6


def test_routes_wired(no_dem):
    app.dependency_overrides[shared_client] = lambda: FakeRadarClient()
    try:
        api = TestClient(app)
        response = api.post("/api/analysis/flood-check", json=AREA)
        assert response.status_code == 200, response.text
        assert response.json()["flooded"]
        app.dependency_overrides[shared_client] = lambda: FakeFarmClient(SEASON)
        too_big = api.post(
            "/api/analysis/farm-health", json=dict(west=72.0, south=23.0, east=72.4, north=23.4)
        )
        assert too_big.status_code == 422
    finally:
        app.dependency_overrides.pop(shared_client, None)


def test_flat_delta_with_rounded_30m_dem_is_not_steep():
    """Regression: Kendrapara delta (Odisha) showed 8.8% "steep terrain" from 1 m DEM steps on a fine grid."""
    rng = np.random.default_rng(3)
    coarse = np.round(3 + rng.normal(0, 0.7, (40, 40)))  # 30 m cells, heights rounded to whole metres
    dem = np.kron(coarse, np.ones((5, 5)))  # stretched (nearest) onto a ~6 m grid
    bbox = [86.40, 20.40, 86.40 + 200 * 6 / 104_000, 20.40 + 200 * 6 / 110_574]
    steep = fc.slope_degrees(dem, bbox) > fc.MAX_SLOPE_DEG
    assert steep.mean() < 0.01
    hill = np.add.outer(np.arange(200) * 6 * 0.2, np.zeros(200))  # real 11 degree hillside still steep
    assert (fc.slope_degrees(hill, bbox) > fc.MAX_SLOPE_DEG).mean() > 0.9
