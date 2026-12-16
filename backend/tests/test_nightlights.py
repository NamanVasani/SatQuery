"""Night lights: tile maths, HDF5 reading, blackout detection and the API (no network)."""

import json

import h5py
import httpx
import numpy as np
import pytest
from fastapi.testclient import TestClient

from app import nightlights as nl
from app.main import app


def test_tiles_and_window_follow_black_marble_grid():
    # Ahmedabad (72.6 E, 23.0 N) sits in tile h25v06.
    assert nl.tiles_for((72.5, 22.9, 72.7, 23.1)) == [(25, 6)]
    # A box across 80 E and 20 N needs four tiles.
    assert sorted(nl.tiles_for((79.5, 19.5, 80.5, 20.5))) == [(25, 6), (25, 7), (26, 6), (26, 7)]
    row0, row1, col0, col1 = nl.grid_window((0.0, 0.0, 1.0, 1.0))
    assert (row1 - row0, col1 - col0) == (240, 240)


def _write_tile(path, values, quality=None):
    with h5py.File(path, "w") as h5:
        group = h5.create_group("HDFEOS/GRIDS/VIIRS_Grid_DNB_2d/Data Fields")
        data = group.create_dataset(nl.RADIANCE, data=values.astype("uint16"))
        data.attrs["_FillValue"] = np.uint16(65535)
        data.attrs["scale_factor"] = np.float32(0.1)
        data.attrs["add_offset"] = np.float32(0.0)
        if quality is not None:
            group.create_dataset(nl.QUALITY, data=quality.astype("uint8"))


def test_reads_scaled_radiance_and_masks_fill(tmp_path):
    raw = np.full((10, 10), 250, dtype="uint16")
    raw[0, 0] = 65535
    quality = np.zeros((10, 10), dtype="uint8")
    quality[1, 1] = 255
    path = tmp_path / "tile.h5"
    _write_tile(path, raw, quality)
    out = nl.read_tile_window(path, slice(0, 3), slice(0, 3))
    assert np.isnan(out[0, 0]) and np.isnan(out[1, 1])
    assert out[2, 2] == pytest.approx(25.0)


def test_blackout_detector_flags_sudden_drop_and_recovery():
    series = [{"period": f"m{i}", "mean": v} for i, v in enumerate([10, 10.5, 9.8, 4.0, 9.9, 10.2])]
    found = nl.find_blackouts(series)
    assert [b["period"] for b in found] == ["m3"]
    assert found[0]["drop_pct"] < -50 and found[0]["recovered_by"] == "m4"
    assert nl.find_blackouts([{"period": "a", "mean": 10}, {"period": "b", "mean": 9}, {"period": "c", "mean": 8}]) == []


def test_sample_analysis_has_everything_and_says_it_is_sample():
    report = nl.analyse((72.5, 22.9, 72.8, 23.2), 2015, 2024, monthly_year=2023, place="Ahmedabad", source=nl.SampleSource())
    assert report["sample"] and "Sample data" in report["summary"]
    assert len(report["series"]) == 10 and len(report["monthly"]) == 12
    assert report["change_pct"] > 0
    assert report["brightest"][0]["mean"] >= report["darkest"][0]["mean"]
    assert any(b["period"] == "Jun 2023" for b in report["blackouts"])
    assert "not GDP" in report["summary"] and any("moonlight" in c for c in report["caveats"])
    assert report["maps"]["last"]["png"]


class FakeLAADS:
    """Stands in for NASA LAADS: one listing and one tile file; counts downloads."""

    def __init__(self, tile_path, token="good"):
        self.tile = tile_path.read_bytes()
        self.token = token
        self.downloads = 0

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith(".json"):
            name = "VNP46A4.A2020001.h25v06.002.2025000000000.h5"
            return httpx.Response(200, json={"content": [{"name": name}]})
        if request.headers.get("authorization") != f"Bearer {self.token}":
            return httpx.Response(401)
        self.downloads += 1
        return httpx.Response(200, content=self.tile, headers={"content-type": "application/x-hdf5"})


def test_nasa_source_downloads_once_then_uses_cache(tmp_path):
    raw = np.full((nl.TILE_PIXELS, nl.TILE_PIXELS), 65535, dtype="uint16")
    raw[1600:1700, 600:700] = 400  # around 72.5-72.9 E, 23.0-23.3 N
    tile = tmp_path / "src.h5"
    _write_tile(tile, raw)
    fake = FakeLAADS(tile)
    client = httpx.Client(transport=httpx.MockTransport(fake.handler))
    source = nl.BlackMarbleSource("good", tmp_path / "cache", client=client)
    bbox = (72.55, 22.95, 72.85, 23.25)
    grid = source.grid(nl.ANNUAL, (2020, None), bbox)
    assert np.nanmax(grid) == pytest.approx(40.0)
    source.grid(nl.ANNUAL, (2020, None), bbox)
    source.grid(nl.ANNUAL, (2020, None), (72.6, 23.0, 72.7, 23.1))  # new area, same tile
    assert fake.downloads == 1


def test_bad_token_gives_plain_message(tmp_path):
    tile = tmp_path / "src.h5"
    _write_tile(tile, np.zeros((4, 4)))
    client = httpx.Client(transport=httpx.MockTransport(FakeLAADS(tile, token="other").handler))
    source = nl.BlackMarbleSource("wrong", tmp_path / "cache", client=client)
    with pytest.raises(nl.NightLightsError) as err:
        source.grid(nl.ANNUAL, (2020, None), (72.6, 23.0, 72.7, 23.1))
    assert err.value.status == 401 and "NASA_EARTHDATA_TOKEN" in str(err.value)


def test_no_token_means_free_real_source_and_status_never_leaks_token(monkeypatch):
    from pydantic import SecretStr

    from app.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "nasa_earthdata_token", None)
    monkeypatch.setattr(settings, "nightlights_sample", False)
    assert isinstance(nl.get_source(), nl.GibsSource)
    monkeypatch.setattr(settings, "nightlights_sample", True)
    assert isinstance(nl.get_source(), nl.SampleSource)
    monkeypatch.setattr(settings, "nightlights_sample", False)
    monkeypatch.setattr(settings, "nasa_earthdata_token", SecretStr("secret-token-value"))
    assert isinstance(nl.get_source(), nl.BlackMarbleSource)
    body = TestClient(app).get("/api/nightlights/status").json()
    assert body["token_configured"] is True and "secret-token-value" not in json.dumps(body)


def test_api_returns_sample_report_and_validates(monkeypatch):
    monkeypatch.setattr(nl, "get_source", lambda settings=None: nl.SampleSource())
    client = TestClient(app)
    ok = client.post("/api/nightlights/analyze", json={"bbox": [72.5, 22.9, 72.8, 23.2], "start_year": 2018, "end_year": 2022})
    assert ok.status_code == 200 and ok.json()["series"][0]["period"] == "2018"
    too_big = client.post("/api/nightlights/analyze", json={"bbox": [70, 20, 75, 25]})
    assert too_big.status_code == 422
    backwards = client.post("/api/nightlights/analyze", json={"bbox": [72.5, 22.9, 72.8, 23.2], "start_year": 2022, "end_year": 2018})
    assert backwards.status_code == 422


def test_never_touches_copernicus(monkeypatch):
    from app import cdse

    def boom(*args, **kwargs):
        raise AssertionError("Copernicus must not be called")

    monkeypatch.setattr(cdse.CDSEClient, "__init__", boom)
    report = nl.analyse((72.5, 22.9, 72.8, 23.2), 2020, 2021, source=nl.SampleSource())
    assert report["series"]


def test_status_offers_free_real_night_map_without_token():
    """No token: a real NASA Black Marble map (GIBS, no key) must still be offered for the map."""
    from fastapi.testclient import TestClient

    from app.main import app

    body = TestClient(app).get("/api/nightlights/status").json()
    free = body["free_map"]
    assert free["template"].startswith("https://gibs.earthdata.nasa.gov/")
    assert "VIIRS_Black_Marble" in free["template"]
    for part in ("{year}", "{z}", "{y}", "{x}"):
        assert part in free["template"]
    assert free["years"] == [2012, 2016] and free["max_native_zoom"] == 8


def test_report_carries_free_map_and_box(tmp_path):
    from app import nightlights

    report = nightlights.analyse((72.4, 22.9, 72.8, 23.2), 2015, 2016, source=nightlights.SampleSource())
    assert report["sample"] is True and report["bbox"] == [72.4, 22.9, 72.8, 23.2]
    assert report["free_map"] == nightlights.FREE_MAP


def test_brightest_darkest_labels_are_unique_and_pictures_are_square():
    """Final test bug 9: the table repeated 'north part'; pictures were 1920x1840."""
    import base64
    import io

    from PIL import Image

    report = nl.analyse((72.45, 22.9, 72.8, 23.2), 2020, 2024, place="Ahmedabad", source=nl.SampleSource())
    names = [p["name"] for p in report["brightest"] + report["darkest"]]
    assert len(names) == len(set(names)) == 6
    names16 = [p["name"] for p in nl.sub_areas(np.ones((40, 37)), (72.45, 22.9, 72.8, 23.2))]
    assert len(set(names16)) == 16 and "Far north, far west part" in names16
    for key in ("first", "last", "growth"):
        img = Image.open(io.BytesIO(base64.b64decode(report["maps"][key]["png"])))
        assert img.size == (1920, 1920)


def test_part_names_read_well_inside_a_sentence():
    from app.nightlights import _where

    assert _where("Far south, west of centre part") == "far south, west of centre"
    assert _where("Row 1, column 2 part") == "row 1, column 2"
