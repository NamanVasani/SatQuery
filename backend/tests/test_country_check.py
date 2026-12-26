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


# A square of sea between India and Sri Lanka's shipping lane, far from India's outline.
OFF_MUMBAI = dict(west=71.9, south=18.6, east=72.0, north=18.7)


def test_sea_questions_may_lie_off_the_coast():
    """The ship card said "click the sea" and the server then refused the click."""
    from app.models import ImageRequest, SarAnalysisRequest

    dates = dict(date_from="2024-01-01", date_to="2024-02-01", country="IND")
    with pytest.raises(ValidationError, match="outside India"):
        SearchParams(**OFF_MUMBAI, **dates)
    SearchParams(**OFF_MUMBAI, **dates, sea_area=True)
    ImageRequest(**OFF_MUMBAI, **dates, sea_area=True)
    for card in ("ships", "dark_slick"):
        SarAnalysisRequest(**OFF_MUMBAI, **dates, question="Are there ships?", question_id=card)
    with pytest.raises(ValidationError, match="outside India"):
        SarAnalysisRequest(**OFF_MUMBAI, **dates, question="Is there water?", question_id="surface_water")
    # Another country's land stays refused, and land-only tools ignore the flag.
    with pytest.raises(ValidationError, match="outside India"):
        SearchParams(west=71.4, south=30.1, east=71.42, north=30.12, sea_area=True, **dates)
    with pytest.raises(ValidationError):
        FloodCheckRequest(**OFF_MUMBAI, country="IND", sea_area=True)


@pytest.mark.parametrize(
    "lon,lat,code",
    [(179.196, -8.52, "TUV"), (73.51, 4.175, "MDV"), (166.93, -0.53, "NRU"), (172.98, 1.35, "KIR"), (171.38, 7.1, "MHL")],
)
def test_tiny_islands_can_be_analysed(lon, lat, code):
    box = _square(lon, lat, 2)
    assert country_check.on_land(*box.values())
    FloodCheckRequest(**box, country=code)


def test_far_open_sea_is_still_refused():
    assert not country_check.on_land(*_square(64.0, 14.0, 10).values())
    with pytest.raises(ValidationError, match="open sea"):
        FloodCheckRequest(**_square(64.0, 14.0, 10))
