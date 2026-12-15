"""Every box size the maps offer is accepted by the server, and the whole-country night-lights view."""

import base64
import io
import math

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import nightlights as nl
from app.city_report import CityReportRequest
from app.farm_health import FarmHealthRequest
from app.flood_check import FloodCheckRequest
from app.main import app


def square(lon: float, lat: float, km: float) -> tuple[float, float, float, float]:
    """Same box as the browser's boxAround()."""
    d_lat = km * 1000 / 2 / 110_574
    d_lon = km * 1000 / 2 / (111_320 * max(0.1, math.cos(math.radians(lat))))
    return lon - d_lon, lat - d_lat, lon + d_lon, lat + d_lat


# Land spots from the equator to the far north: Kampala, Delhi, Rome, Oslo, Tromso.
SPOTS = [(32.58, 0.35), (77.2, 28.6), (12.5, 41.9), (10.75, 59.9), (18.95, 69.65)]


@pytest.mark.parametrize("lon,lat", SPOTS)
def test_every_listed_box_size_is_accepted(lon, lat):
    # Bug: limits in raw degrees refused the bigger listed sizes away from the equator.
    for km in (0.15, 0.3, 0.6, 1, 2, 5, 10, 20, 30):  # Farm health sizes
        w, s, e, n = square(lon, lat, km)
        FarmHealthRequest(west=w, south=s, east=e, north=n)
    for km in (2, 5, 10, 20, 30):  # Flood check sizes
        w, s, e, n = square(lon, lat, km)
        FloodCheckRequest(west=w, south=s, east=e, north=n)
    for km in (2, 5, 10, 20, 50):  # City report (and the other map modules) sizes
        CityReportRequest(bbox=list(square(lon, lat, km)))


def test_boxes_really_too_big_are_still_refused():
    with pytest.raises(ValueError):
        w, s, e, n = square(77.2, 28.6, 40)
        FarmHealthRequest(west=w, south=s, east=e, north=n)
    with pytest.raises(ValueError):
        w, s, e, n = square(77.2, 28.6, 80)
        FloodCheckRequest(west=w, south=s, east=e, north=n)
    with pytest.raises(ValueError):
        CityReportRequest(bbox=list(square(77.2, 28.6, 90)))


# A small L-shaped "country" with a lake (hole) in it.
SHAPE = {
    "type": "Polygon",
    "coordinates": [
        [[70, 20], [74, 20], [74, 22], [72, 22], [72, 24], [70, 24], [70, 20]],
        [[70.5, 20.5], [71, 20.5], [71, 21], [70.5, 21], [70.5, 20.5]],
    ],
}


def test_whole_country_picture_is_cut_out_along_the_border():
    report = nl.analyse_country(SHAPE, "Testland", 2018, 2020, source=nl.SampleSource())
    assert report["scope"] == "country" and report["country_name"] == "Testland"
    assert report["bbox"] == [70, 20, 74, 24]
    assert [p["period"] for p in report["series"]] == ["2018", "2019", "2020"]
    img = Image.open(io.BytesIO(base64.b64decode(report["maps"]["last"]["png"])))
    assert img.mode == "RGBA" and max(img.size) == 1920  # Full HD on the long side
    alpha = np.asarray(img)[..., 3]
    h, w = alpha.shape
    # Inside the country: drawn. North-east corner (outside the L) and the lake: transparent.
    assert alpha[int(h * 0.75), int(w * 0.75)] == 255
    assert alpha[int(h * 0.2), int(w * 0.8)] == 0
    assert alpha[int(h * 0.81), int(w * 0.19)] == 0
    assert report["maps"]["last"]["period"] == "2020"
    assert any("Whole-country view" in c for c in report["caveats"])


def test_country_numbers_only_count_ground_inside_the_border():
    class Flat:
        kind = "nasa_free"

        def grid_sized(self, product, period, bbox, width, height):
            return np.full((height, width), 5.0)

    report = nl.analyse_country(SHAPE, "Testland", 2020, 2020, source=Flat())
    last = report["series"][-1]
    assert last["mean"] == 5.0 and last["valid_fraction"] == 1.0
    # Country area: 2x4 + 2x2 degrees minus the 0.5x0.5 lake, at ~21-23 N.
    expected = 0
    for (w, s, e, n) in ((70, 20, 72, 24), (72, 20, 74, 22)):
        expected += (e - w) * 111.32 * (n - s) * 110.57 * math.cos(math.radians((s + n) / 2))
    expected -= 0.5 * 111.32 * 0.5 * 110.57 * math.cos(math.radians(20.75))
    assert last["lit_km2"] == pytest.approx(expected, rel=0.03)


def test_big_country_grid_is_coarse_but_full_hd():
    width, height = nl.country_grid_size((68.0, 6.0, 97.5, 37.1))  # India
    assert max(width, height) == 1920
    width, height = nl.country_grid_size((72.0, 20.0, 72.5, 20.4))  # tiny: never finer than NASA's grid
    assert width == 120 and height == 96


def test_country_api(monkeypatch):
    monkeypatch.setattr(nl, "get_source", lambda settings=None: nl.SampleSource())
    client = TestClient(app)
    ok = client.post(
        "/api/nightlights/country",
        json={"country": "TST", "name": "Testland", "geometry": SHAPE, "start_year": 2019, "end_year": 2020},
    )
    assert ok.status_code == 200, ok.text
    assert ok.json()["scope"] == "country"
    broken = client.post("/api/nightlights/country", json={"country": "TST", "geometry": {"type": "Point", "coordinates": [1, 2]}})
    assert broken.status_code == 422
    outside = client.post(
        "/api/nightlights/country",
        json={"country": "TST", "geometry": {"type": "Polygon", "coordinates": [[[0, 0], [200, 0], [0, 5], [0, 0]]]}},
    )
    assert outside.status_code == 422
