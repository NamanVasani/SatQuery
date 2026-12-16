"""Regression tests for the final real-user retest (stacked on fix/final-test-bugs)."""

import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest
from pydantic import ValidationError

from app import geocode
from app.city_report import CityReportRequest
from app.country_check import OPEN_SEA_MESSAGE, on_land
from app.farm_health import FarmHealthRequest, evenness_note, trend_notes
from app.flood_check import FloodCheckRequest, percent_text, verdict
from app.main import scene_as_used
from app.models import ProcessingProvenance, ProcessingSource, SarAnalysisRequest, Scene
from app.nightlights import NightLightsRequest

ROOT = Path(__file__).resolve().parents[2]
ARABIAN_SEA = (64.95, 14.95, 65.05, 15.05)
AHMEDABAD = (72.5, 23.0, 72.6, 23.1)


def _scene(day: str) -> Scene:
    return Scene(
        id="S1D_TEST",
        datetime=datetime.fromisoformat(f"{day}T05:49:44+00:00"),
        cloud_cover=0,
        bbox=[3.0, 51.0, 5.0, 53.0],
        collection="sentinel-1-grd",
    )


def _provenance(day: str) -> ProcessingProvenance:
    when = datetime.fromisoformat(f"{day}T05:57:55+00:00")
    return ProcessingProvenance(
        collection="sentinel-1-grd",
        time_from=datetime(2026, 11, 1, tzinfo=timezone.utc),
        time_to=datetime(2026, 12, 12, tzinfo=timezone.utc),
        mosaicking_order="mostRecent",
        sources=[ProcessingSource(id="item", datetime=when, data_path="https://example.test/vv.tif")],
        raster_sha256="0" * 64,
    )


def test_radar_scene_date_is_the_date_of_the_pixels_used():
    """Bug: radar line said 2026-12-10 (pixels) while the picture label said 2026-12-11 (searched scene)."""
    used = scene_as_used(_scene("2026-12-11"), _provenance("2026-12-10"))
    assert used.datetime.date().isoformat() == "2026-12-10"
    assert used.id == "S1D_TEST"  # the picture request still finds the same scene
    same = _scene("2026-12-10")
    assert scene_as_used(same, _provenance("2026-12-10")) is same


def test_typed_coordinates_get_the_real_place_name():
    """Bug: Rotterdam port (51.97, 4.05) was described as '19 km from The Hague'."""
    geocode._cache.clear()
    seen = {}

    def reply(request):
        seen.update(dict(request.url.params))
        return httpx.Response(
            200,
            json={
                "name": "Maasvlakte",
                "display_name": "Maasvlakte, Rotterdam, South Holland, Netherlands",
                "namedetails": {"name": "Maasvlakte"},
                "address": {"city": "Rotterdam", "state": "South Holland", "country": "Netherlands", "country_code": "nl"},
                "lat": "51.97",
                "lon": "4.05",
            },
        )

    point = geocode.parse_coordinates("51.97, 4.05")
    named = asyncio.run(geocode.name_coordinates(point, httpx.MockTransport(reply)))
    assert named["label"].startswith("Maasvlakte, Rotterdam")
    assert named["bbox"] == point["bbox"] and named["kind"] == "coordinates"
    assert seen["lat"] == "51.97" and seen["lon"] == "4.05"  # only the typed coordinates are sent


def test_coordinates_in_open_sea_keep_the_plain_label():
    geocode._cache.clear()
    point = geocode.parse_coordinates("15, 65")
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json={"error": "Unable to geocode"}))
    assert asyncio.run(geocode.name_coordinates(point, transport)) == point

    def broken(request):
        raise httpx.ConnectError("offline")

    geocode._cache.clear()
    assert asyncio.run(geocode.name_coordinates(point, httpx.MockTransport(broken))) == point


def test_big_missing_cities_are_in_the_built_in_list_with_local_script():
    cities = json.loads((ROOT / "public" / "data" / "cities.geojson").read_text(encoding="utf-8"))
    by_name = {f["properties"]["name"]: f["properties"] for f in cities["features"]}
    assert by_name["Rotterdam"]["adm0_a3"] == "NLD"
    assert by_name["Haora"]["name_local"] == "হাওড়া"
    assert by_name["Sharjah"]["name_local"] == "الشارقة"
    assert by_name["Yokohama"]["name_local"]
    assert "Warangal" not in by_name  # never added English-only when its local script is unknown


def test_city_box_is_not_called_larger_than_the_two_degree_limit():
    """Bug: Explore said 'Dubai ... is larger than the 2° (~220 km) limit' for its 40 km city box."""
    assert not geocode._box(25.2, 55.27, 24.6, 25.4, 54.9, 56.0, geocode.CITY_SIDE_DEG)["trimmed"]
    assert geocode._box(30.0, 70.0, 28.0, 32.0, 68.0, 72.0)["trimmed"]


def test_open_sea_check_spares_coasts_and_islands():
    assert not on_land(*ARABIAN_SEA)
    assert on_land(4.0, 51.92, 4.1, 52.02)  # Port of Rotterdam
    assert on_land(73.46, 4.13, 73.56, 4.23)  # Malé, Maldives
    assert on_land(*AHMEDABAD)


@pytest.mark.parametrize(
    "build",
    [
        lambda b: NightLightsRequest(bbox=list(b), start_year=2020, end_year=2025),
        lambda b: CityReportRequest(bbox=list(b), place="x", start_year=2016, end_year=2024),
        lambda b: FloodCheckRequest(west=b[0], south=b[1], east=b[2], north=b[3]),
        lambda b: FarmHealthRequest(west=b[0], south=b[1], east=b[0] + 0.01, north=b[1] + 0.01),
    ],
)
def test_land_tools_refuse_open_sea_with_one_plain_message(build):
    """Bug: night lights gave numbers and the city report said 'try another year' for open sea."""
    with pytest.raises(ValidationError) as caught:
        build(ARABIAN_SEA)
    assert OPEN_SEA_MESSAGE in str(caught.value)
    build(AHMEDABAD)  # land is accepted


def test_radar_still_accepts_sea_boxes_for_ships():
    w, s, e, n = ARABIAN_SEA
    SarAnalysisRequest(west=w, south=s, east=e, north=n, date_from="2026-11-01", date_to="2026-12-01", question_id="ships")


def test_weak_patches_and_even_growth_never_contradict():
    """Bug: '26% weak patches' next to 'growth looks even'."""
    assert "growth looks even" in evenness_note(0.04)
    busy = evenness_note(0.26)
    assert "growth looks even" not in busy and "26%" in busy


def test_city_block_is_not_called_fallow_between_crops():
    """Bug: a Ludhiana city box was 'mostly bare or fallow ... expected between crops'."""
    points = [
        {"date": f"2026-{m:02d}-07", "ndvi_mean": v, "ndmi_mean": 0.0, "score": 10}
        for m, v in ((8, 0.33), (9, 0.30), (10, 0.25), (11, 0.24), (12, 0.23))
    ]
    notes = " ".join(trend_notes(points))
    assert "never crop-green" in notes and "between crops" not in notes


def test_flood_share_is_rounded_the_same_in_answer_and_tile():
    """Bug: answer said 0.2% while the tile said 0.1% for the same 0.0015 share."""
    assert percent_text(0.0015) == "0.2"
    assert percent_text(0.00151) == "0.2"
    assert "About 0.2% of the checked land" in verdict(0.00151, 0.15, "2026-12-05", "2026-04-26")


def test_city_report_never_says_mostly_in_the_all_around():
    source = (ROOT / "backend" / "app" / "city_report.py").read_text()
    assert 'f"Greenery fell {abs(d_green):.1f} points, mostly in the {direction_of(green_loss)}."' not in source
    assert "spread all around" in source and "mostly in the all around" not in source


def test_no_picture_in_open_sea_gives_the_same_open_sea_message():
    from app.scene_reasons import no_scene_reason

    w, s, e, n = ARABIAN_SEA
    params = SarAnalysisRequest(west=w, south=s, east=e, north=n, date_from="2026-11-01", date_to="2026-12-01")
    assert no_scene_reason(params, False, "sentinel-1") == OPEN_SEA_MESSAGE
    w, s, e, n = AHMEDABAD
    land = SarAnalysisRequest(west=w, south=s, east=e, north=n, date_from="2026-11-01", date_to="2026-12-01")
    assert no_scene_reason(land, False) != OPEN_SEA_MESSAGE
