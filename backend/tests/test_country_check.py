"""Bug 3: typed coordinates / boxes get the same country check as a map click, on the server too."""

import pytest
from pydantic import ValidationError

from app import country_check
from app.city_report import CityReportRequest
from app.farm_health import FarmHealthRequest
from app.flood_check import FloodCheckRequest
from app.models import ChangeRequest, SearchParams
from app.nightlights import NightLightsRequest

KARACHI = dict(west=66.99, south=24.85, east=67.01, north=24.87)
AHMEDABAD = dict(west=72.57, south=23.02, east=72.59, north=23.04)
MUMBAI_COAST = dict(west=72.81, south=18.92, east=72.83, north=18.94)


def test_karachi_is_outside_india_and_inside_pakistan():
    assert "outside India" in country_check.outside_message("IND", *KARACHI.values())
    assert country_check.outside_message("PAK", *KARACHI.values()) == ""
    assert country_check.outside_message("IND", *AHMEDABAD.values()) == ""
    assert country_check.outside_message("IND", *MUMBAI_COAST.values()) == ""  # coast kept by the margin


def test_no_or_unknown_country_is_not_checked():
    assert country_check.outside_message(None, *KARACHI.values()) == ""
    assert country_check.outside_message("ZZZ", *KARACHI.values()) == ""


@pytest.mark.parametrize(
    "build",
    [
        lambda box, c: SearchParams(**box, date_from="2024-01-01", date_to="2024-02-01", country=c),
        lambda box, c: ChangeRequest(
            **box, before_from="2020-01-01", before_to="2020-12-31", after_from="2024-01-01", after_to="2024-12-31", country=c
        ),
        lambda box, c: FarmHealthRequest(**box, country=c),
        lambda box, c: FloodCheckRequest(**box, country=c),
        lambda box, c: NightLightsRequest(bbox=list(box.values()), country=c),
        lambda box, c: CityReportRequest(bbox=list(box.values()), country=c),
    ],
)
def test_every_typed_box_request_refuses_a_spot_outside_the_module_country(build):
    with pytest.raises(ValidationError, match="outside India"):
        build(KARACHI, "IND")
    build(KARACHI, "PAK")
    build(KARACHI, None)
    build(AHMEDABAD, "IND")


def _square(lon: float, lat: float, km: float) -> dict:
    """The same square the map draws (lib/square-area.ts squareAround)."""
    import math

    d_lat = km * 1000 / 2 / 110_574
    d_lon = km * 1000 / 2 / (111_320 * max(0.1, math.cos(math.radians(lat))))
    return dict(west=round(lon - d_lon, 5), south=round(lat - d_lat, 5), east=round(lon + d_lon, 5), north=round(lat + d_lat, 5))


def test_outside_message_has_no_raw_coordinates():
    message = country_check.outside_message("IND", *KARACHI.values())
    assert "outside India" in message
    assert not any(ch.isdigit() for ch in message)


@pytest.mark.parametrize("km", [10, 50])
@pytest.mark.parametrize("lon,lat,country", [(78.5, 17.4, "IND"), (36.8, -1.3, "KEN"), (10.7, 59.9, "NOR")])
def test_the_drawn_square_is_the_analysed_box(km, lon, lat, country):
    """Naman: the backend must analyse exactly the square on the map: no circle, radius or padding."""
    from app.box_limits import ground_degrees

    box = _square(lon, lat, km)
    requests = [FloodCheckRequest(**box, country=country)]
    if km <= 30:  # Field health takes up to 30 km squares
        requests.append(FarmHealthRequest(**box, country=country))
    for request in requests:
        assert [request.west, request.south, request.east, request.north] == list(box.values())
    for request in (CityReportRequest(bbox=list(box.values()), country=country),):
        assert list(request.bbox) == list(box.values())
    width, height = ground_degrees(*box.values())
    assert abs(width * 111.32 - km) < 0.05 and abs(height * 110.574 - km) < 0.05
