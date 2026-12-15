"""Night lights round 5: whole-country picture (overseas parts, 180° line), current year, Ask years."""

import asyncio
import json
from datetime import date
from pathlib import Path

import numpy as np

from app import ask_route
from app import nightlights as nl
from app.ask_route import AskIn, plan_question

COUNTRIES = json.loads((Path(__file__).resolve().parents[2] / "public" / "data" / "countries.geojson").read_text())


def _shape(code):
    return next(f["geometry"] for f in COUNTRIES["features"] if f["properties"].get("ADM0_A3") == code)


def _bounds(code):
    polygons, left_out = nl.main_parts(nl.geometry_polygons(_shape(code)))
    return [round(v, 1) for v in nl.geometry_bounds(polygons)], left_out


def test_far_overseas_parts_are_left_out():
    (west, south, east, north), left = _bounds("NLD")  # Caribbean Netherlands at 68° W
    assert west > 3 and east < 8 and south > 50 and left >= 1
    (west, _, east, _), _ = _bounds("FRA")  # French Guiana, Réunion
    assert west > -6 and east < 10
    (west, south, _, north), _ = _bounds("USA")  # Hawaii out, Alaska kept
    assert south > 23 and north > 70 and west < -165


def test_countries_across_180_stay_in_one_piece():
    (west, _, east, _), left = _bounds("RUS")
    assert 15 < west < 25 and 185 < east < 195 and left == 0  # Chukotka moved past 180, not -170
    (west, _, east, _), _ = _bounds("FJI")
    assert 170 < west and east < 185 and east - west < 10


def test_island_countries_keep_their_islands():
    (west, _, east, _), left = _bounds("IDN")
    assert west < 96 and east > 140 and left == 0
    (west, _, east, north), _ = _bounds("JPN")
    assert west < 130 and east > 145 and north > 45


class _Recorder:
    kind = "nasa_free"

    def __init__(self):
        self.calls = []

    def grid_sized(self, product, period, bbox, width, height):
        self.calls.append((bbox, width))
        return np.full((height, width), 5.0)


def test_grid_across_180_is_fetched_in_two_halves():
    source = _Recorder()
    grid = nl.country_grid(source, nl.ANNUAL, (2024, None), (170.0, 60.0, 190.0, 70.0), 200, 100)
    assert grid.shape == (100, 200)
    assert [round(b[0]) for b, _ in source.calls] == [170, -180] and sum(w for _, w in source.calls) == 200
    assert all(-180 <= b[0] < b[2] <= 180 for b, _ in source.calls)


def test_russia_report_uses_moved_outline():
    report = nl.analyse_country(_shape("RUS"), "Russia", 2023, 2024, source=nl.SampleSource())
    assert report["bbox"][2] > 180 and report["geometry"]["type"] == "MultiPolygon"
    assert report["left_out_parts"] == 0


def test_small_country_summary_never_crashes():
    shape = {"type": "Polygon", "coordinates": [[[10, 10], [10.2, 10], [10.2, 10.2], [10, 10.2], [10, 10]]]}

    class Dot:
        kind = "nasa_free"

        def grid_sized(self, product, period, bbox, width, height):
            g = np.full((height, width), np.nan)
            g[: height // 4, : width // 4] = 3.0  # only one of the 16 parts has data
            return g

    report = nl.analyse_country(shape, "Dotland", 2020, 2021, source=Dot())
    assert "brightest part" in report["summary"] and report["darkest"] == []


def test_current_year_offered_once_most_of_it_is_in(monkeypatch):
    class Day(date):
        @classmethod
        def today(cls):
            return cls(2026, 12, 16)

    monkeypatch.setattr(nl, "date", Day)
    assert nl.latest_year() == 2026
    assert "still running" in nl.running_year_note(2026) and nl.running_year_note(2025) == ""

    class Spring(date):
        @classmethod
        def today(cls):
            return cls(2027, 3, 1)

    monkeypatch.setattr(nl, "date", Spring)
    assert nl.latest_year() == 2026


def test_whole_country_month_by_month():
    shape = _shape("LKA")
    report = nl.analyse_country(shape, "Sri Lanka", 2022, 2024, source=nl.SampleSource(), monthly_year=2022)
    assert len(report["monthly"]) == 12 and report["monthly"][0]["period"].startswith("Jan")


async def _country(phrase):
    return ask_route.PlaceOut(label="Ukraine", name="Ukraine", kind="country", center=[49.0, 31.0],
                              bbox=[22.1, 44.4, 40.2, 52.4], country="UKR", country_name="Ukraine")


def test_ask_passes_night_light_years(monkeypatch):
    monkeypatch.setattr(ask_route, "find_place", _country)
    plan = asyncio.run(plan_question(AskIn(question="How did night lights in Ukraine change from 2019 to 2024?")))
    assert plan.route == "night_lights" and (plan.before_year, plan.after_year) == (2019, 2024)
    assert "2019 to 2024" in plan.summary
    plan = asyncio.run(plan_question(AskIn(question="Did Ukraine go dark at night after 2010?")))
    assert plan.before_year == nl.FIRST_YEAR and any("start in 2012" in n for n in plan.notes)


def test_faint_background_glow_does_not_count():
    dark = np.full((40, 40), 0.1)
    dark[:4, :4] = 20.0  # one small town
    brighter_background = np.where(dark < 1, 0.4, dark)  # NASA's background level moved up (as in 2023)
    assert nl.stats(dark)["mean"] == nl.stats(brighter_background)["mean"] == round(20 * 16 / 1600, 3)
