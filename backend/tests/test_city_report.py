"""City report card: merged Landsat pictures, the yearly land map, notes, score, PDF, jobs and API (synthetic data)."""

import base64
import io
import json

import httpx
import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from pypdf import PdfReader

from app import city_report as cr
from app import nightlights as nl
from app.main import app

BOX = (72.5, 22.95, 72.7, 23.1)  # any box; the fakes ignore where it is
SHAPE = cr.grid_shape(BOX)


def _dn(reflectance):
    return ((np.asarray(reflectance) + 0.2) / 2.75e-05).astype("uint16")


def synthetic_city(later: bool, shape=SHAPE) -> dict:
    """Green fields with a grey city in the middle; in the later year the city is hotter."""
    h, w = shape
    red, green, blue, nir, swir = (np.full(shape, v) for v in (0.04, 0.08, 0.04, 0.45, 0.20))
    city = np.zeros(shape, bool)
    city[h // 3 : 2 * h // 3, w // 3 : (3 * w // 4 if later else w // 2)] = True
    for band, v in zip((red, green, blue, nir, swir), (0.15, 0.14, 0.13, 0.20, 0.28)):
        band[city] = v
    qa = np.full(shape, 21824, dtype="uint16")  # clear land per Landsat C2 QA
    thermal = np.full(shape, ((310.0 + (2.0 if later else 0.0) - 149.0) / 0.00341802), dtype="float64").astype("uint16")
    return {"red": _dn(red), "green": _dn(green), "blue": _dn(blue), "nir": _dn(nir), "swir": _dn(swir), "qa": qa, "thermal": thermal}


class RecordedLandsat:
    kind = "landsat"

    def __init__(self):
        self.reads = 0

    def search(self, bbox, year, whole_year=False, month=None):
        if whole_year or not month:
            return []
        return [
            {"id": f"LC08_TEST_{year}_{i}", "properties": {"datetime": f"{year}-04-{10 + i}T05:00:00Z", "platform": "landsat-8", "eo:cloud_cover": 1.0}}
            for i in range(3)
        ]

    def read(self, item, bbox, shape):
        self.reads += 1
        return synthetic_city("2023" in item["id"], shape)


class RecordedLandMap:
    """Esri-style codes: farmland (5) around a built (7) centre that grows east; a lake (1) that halves."""

    kind = "test"

    def read(self, bbox, year, shape):
        h, w = shape
        codes = np.full(shape, 5, dtype="uint8")
        codes[h // 3 : 2 * h // 3, w // 3 : (3 * w // 4 if year >= 2023 else w // 2)] = 7
        codes[: h // 5, : w // 5] = 1
        if year >= 2023:
            codes[: h // 5, w // 20 : w // 5] = 2  # three quarters of the lake became trees
        codes[-h // 6 :, -w // 6 :] = 2
        return codes


def flood_ok(bbox):
    return {"level": "low", "level_label": "Low", "headline": "3% of the land is high or very high risk.", "meaning": "m",
            "levels": [{"id": "high", "share": 0.02}, {"id": "very_high", "share": 0.01}]}


def build(source=None, years=(2018, 2023), **kw):
    kw.setdefault("flood_fn", flood_ok)
    return cr.build_report(BOX, "Ahmedabad", *years, source or RecordedLandsat(), nl.SampleSource(), RecordedLandMap(), **kw)


@pytest.fixture(autouse=True)
def isolated_cache(monkeypatch, tmp_path):
    monkeypatch.setattr(cr, "CACHE", tmp_path / "city")
    cr._REPORTS.clear()


def test_land_map_growth_notes_and_score():
    steps = []
    report = build(progress=steps.append)
    a, b, change = report["metrics"]["a"], report["metrics"]["b"], report["metrics"]["change"]
    assert b["built_pct"] > a["built_pct"] and change["built_pp"] > 5
    assert b["water_pct"] < a["water_pct"] and b["trees_pct"] > a["trees_pct"]
    assert change["heat_c"] == pytest.approx(2.0, abs=0.1)
    notes = " ".join(report["notes"])
    assert "grew mostly towards the east" in notes and "former farmland (100%)" in notes
    assert "1 lake or pond shrank" in notes
    assert "sample data" in notes
    assert report["flood"]["level_label"] == "Low" and report["flood"]["high_share"] == pytest.approx(0.03)
    assert "growing" in report["meaning"]
    assert set(steps) == set(cr.STEPS)
    assert report["land_note"] is None


def test_merged_pictures_are_cached():
    source = RecordedLandsat()
    build(source)
    reads = source.reads
    assert reads == 6  # three pictures per year
    cr.build_report(BOX, "Ahmedabad", 2018, 2023, source, nl.SampleSource(), RecordedLandMap(), flood_ok)
    assert source.reads == reads


def test_years_outside_the_land_map_are_moved_in_and_said_plainly():
    report = build(years=(2005, 2025))
    assert report["land"]["year_a"] == 2017 and report["land"]["year_b"] == 2023
    assert "compare 2017 with 2023" in report["land_note"]
    both_late = build(years=(2024, 2025))
    assert both_late["land"] is None and both_late["metrics"]["change"]["built_pp"] is None
    assert "2017–2023" in both_late["land_note"]


def test_score_formula_is_documented_and_bounded():
    assert cr.score({}) == 50
    assert cr.score({"trees_pp": 2, "greenery_pp": 10, "water_pp": 2, "heat_c": -2}) == 50 + 3 + 3 + 2 + 1
    assert cr.score({"heat_c": 40}) == 48  # heat counts at most ±5 °C
    assert cr.score({"water_pp": 40}) == 55  # water counts at most ±5 points (sea and lagoons flicker)
    assert cr.score({"trees_pp": -40}) == 0 and cr.score({"trees_pp": 40}) == 100
    assert cr.score({"greenery_pp": 20, "heat_c": -7}) == 58  # a wet, cool summer alone cannot make an A
    assert cr.score({"night_lights_pct": 900}) == 55
    assert "50 +" in cr.SCORE_FORMULA


def test_summer_window_by_hemisphere():
    assert cr.summer_window(30.0, 2024)[2].startswith("May")
    assert cr.summer_window(13.0, 2024)[0] == "2024-03-01"
    assert cr.summer_window(-34.0, 2024)[0] == "2023-12-01"
    assert cr.platforms(2024) == ["landsat-8", "landsat-9"] and cr.platforms(1995) == ["landsat-5"]


def test_grid_keeps_true_proportions():
    rows, cols = cr.grid_shape((2.22, 48.80, 2.47, 48.91))  # Paris: wider than tall
    assert cols > rows and abs(cols / rows - 1.5) < 0.1
    assert max(cr.grid_shape((55.1, 25.0, 55.7, 25.6))) == cr.MAX_PIXELS


def test_satellite_label_is_plain():
    assert cr.satellite_label("landsat-8") == "satellite picture (Landsat 8)"
    assert cr.satellite_label("") == "satellite picture"


def test_snow_flagged_cloud_and_bright_haze_are_not_ground():
    """Dhaka July 2025: thick cloud flagged only as 'snow' read as 100% water at -123 °C."""
    qa = np.array([[21824, 62820, 21824]], dtype="uint16")
    blue = _dn(np.array([[0.05, 0.05, 0.6]]))
    assert cr.clear_mask(qa, blue).tolist() == [[True, False, False]]


def test_cloudy_days_are_filled_from_other_pictures():
    class OneCloudy(RecordedLandsat):
        def read(self, item, bbox, shape):
            layers = super().read(item, bbox, shape)
            if item["id"].endswith("_0"):
                layers["qa"][:] = 1 << 3  # cloud everywhere on the first day
            return layers

    report = build(OneCloudy())
    assert report["metrics"]["a"]["clear_pct"] == 100.0
    assert report["scenes"]["a"]["pictures"] == 3


def test_pdf_has_unicode_score_meaning_and_flood():
    report = cr.build_report(BOX, "São Paulo", 2018, 2023, RecordedLandsat(), nl.SampleSource(), RecordedLandMap(), flood_ok)
    pdf = cr.render_pdf(report)
    text = "".join(page.extract_text() for page in PdfReader(io.BytesIO(pdf)).pages)
    assert "São Paulo" in text and f"{report['score']}/100" in text and "°C" in text
    assert "What this means" in text and "River-flood risk" in text and "How reliable is it?" in text


def test_api_jobs_build_pdf_and_errors(monkeypatch):
    monkeypatch.setattr(cr, "_source", RecordedLandsat())
    monkeypatch.setattr(cr, "_landmap", RecordedLandMap())
    monkeypatch.setattr(cr, "_default_flood", flood_ok)
    monkeypatch.setattr(nl, "get_source", lambda settings=None: nl.SampleSource())
    client = TestClient(app)
    body = {"bbox": list(BOX), "city": "Ahmedabad", "year_a": 2018, "year_b": 2023}
    job = client.post("/api/cityreport/start", json=body).json()
    state = {"status": "running"}
    for _ in range(100):
        state = client.get(f"/api/cityreport/job/{job['job']}").json()
        if state["status"] != "running":
            break
        import time

        time.sleep(0.1)
    assert state["status"] == "done" and state["report"]["score_formula"] and "done" in state["done"]
    assert client.get("/api/cityreport/job/nope").status_code == 404
    # The same run in one request: JSON lines with the steps, the last one with the report.
    with client.stream("POST", "/api/cityreport/stream", json=body) as answer:
        lines = [json.loads(line) for line in answer.iter_lines()]
    assert answer.status_code == 200 and all(one["status"] == "running" for one in lines[:-1])
    assert lines[-1]["status"] == "done" and lines[-1]["report"]["city"] == "Ahmedabad" and "done" in lines[-1]["done"]
    assert client.post("/api/cityreport/stream", json={**body, "year_b": 2018}).status_code == 422
    built = client.post("/api/cityreport/build", json=body)
    assert built.status_code == 200
    pdf = client.post("/api/cityreport/pdf", json=body)
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    assert "city-report-Ahmedabad-2018-2023.pdf" in pdf.headers["content-disposition"]
    local = client.post("/api/cityreport/pdf", json={**body, "city": "Surat (સુરત), Gujarat, India"})
    assert local.status_code == 200, "a local-script city name must not crash the PDF download"
    assert "city-report-Surat-Gujarat-India-2018-2023.pdf" in local.headers["content-disposition"]
    text = "".join(page.extract_text() for page in PdfReader(io.BytesIO(local.content)).pages)
    assert "landsat-" not in text and "x (tree" not in text and "How the score works: 50 means" in text
    assert client.post("/api/cityreport/build", json={**body, "year_b": 2018}).status_code == 422
    assert client.post("/api/cityreport/start", json={**body, "year_b": 2018}).status_code == 422
    assert client.post("/api/cityreport/build", json={**body, "bbox": [70, 20, 73, 23]}).status_code == 422


def test_no_scene_and_network_errors_are_plain():
    class Empty(RecordedLandsat):
        def search(self, bbox, year, whole_year=False, month=None):
            return []

    class Offline(RecordedLandsat):
        def search(self, bbox, year, whole_year=False, month=None):
            raise httpx.ConnectError("down")

    with pytest.raises(cr.CityReportError) as err:
        cr.fetch_year(BOX, 2023, Empty())
    assert err.value.status == 404 and "No Landsat picture" in str(err.value)
    with pytest.raises(cr.CityReportError) as err:
        cr.fetch_year(BOX, 2023, Offline())
    assert "Planetary Computer" in str(err.value)


def test_all_cloudy_or_black_year_is_refused_plainly():
    class Cloudy(RecordedLandsat):
        def read(self, item, bbox, shape):
            layers = super().read(item, bbox, shape)
            layers["qa"][:] = 1  # fill / black
            return layers

    with pytest.raises(cr.CityReportError) as err:
        cr.fetch_year(BOX, 2023, Cloudy())
    assert err.value.status == 404 and "too cloudy, black" in str(err.value) and "not scored" in str(err.value)


def test_missing_parts_do_not_sink_the_report():
    class NoMap(RecordedLandMap):
        def read(self, bbox, year, shape):
            raise RuntimeError("down")

    def flood_down(bbox):
        raise RuntimeError("down")

    report = cr.build_report(BOX, "Ahmedabad", 2018, 2023, RecordedLandsat(), nl.SampleSource(), NoMap(), flood_down)
    assert report["land"] is None and "could not be read" in report["land_note"]
    assert "could not be worked out" in report["flood"]["note"]


def test_city_report_never_touches_copernicus(monkeypatch):
    from app import cdse

    def boom(*args, **kwargs):
        raise AssertionError("Copernicus must not be called")

    monkeypatch.setattr(cdse.CDSEClient, "__init__", boom)
    assert build()["score"] >= 0


def test_sample_night_lights_do_not_change_the_score():
    report = build()
    assert report["score"] == cr.score({**report["metrics"]["change"], "night_lights_pct": None})


def test_report_pictures_are_full_hd_with_true_proportions():
    report = build()
    for key in ("a", "b"):
        img = Image.open(io.BytesIO(base64.b64decode(report["images"][key])))
        assert max(img.size) == 1920
        assert abs(img.size[0] / img.size[1] - SHAPE[1] / SHAPE[0]) < 0.02


def test_every_year_is_compared_around_the_same_dry_month():
    """Delhi 2018 (May, dry) vs 2023 (July, monsoon) once showed green plants 7% -> 33%."""
    assert cr.target_month((77.0, 28.5, 77.35, 28.8)) == 5  # Delhi: before the monsoon
    assert cr.target_month((2.22, 48.8, 2.47, 48.91)) in (5, 6, 7, 8)
    assert cr.month_window(2023, 1)[0] == "2022-12-06" and cr.month_window(2023, 12)[0].startswith("2022-11")


def test_bright_desert_sand_is_ground_not_cloud():
    """Cairo once lost a quarter of every picture: bright sand was taken for cloud."""
    qa = np.full((1, 2), 21824, dtype="uint16")
    blue, red = _dn(np.array([[0.24, 0.30]])), _dn(np.array([[0.38, 0.31]]))
    assert cr.clear_mask(qa, blue, red).tolist() == [[True, False]]  # sand stays, white cloud goes


def test_pictures_take_turns_between_tracks():
    items = [{"id": str(n), "properties": {"landsat:wrs_path": p, "landsat:wrs_row": 39}} for n, p in enumerate((177, 177, 177, 176))]
    assert [i["id"] for i in cr.spread_over_tracks(items, 3)] == ["0", "3", "1"]


def test_a_slow_part_is_left_out_with_a_note(monkeypatch):
    """Houston: the first flood-risk run took 161 s and held the whole report back."""
    import time

    monkeypatch.setattr(cr, "PART_WAIT", 0)

    def slow_flood(bbox):
        time.sleep(3)
        return flood_ok(bbox)

    t = time.time()
    report = build(flood_fn=slow_flood)
    assert time.time() - t < 2.9
    assert "took too long" in report["flood"]["note"] and report["land"] is not None


# ---------------------------------------------------------------- built-up check and heavy-rain flooding


def test_built_check_moves_only_pixels_built_in_both_years():
    ca = np.array([[7, 7, 5, 7]], dtype="uint8")
    cb = np.array([[7, 7, 7, 2]], dtype="uint8")
    ref = np.array([[50, 10, 40, 30]], dtype="uint8")  # built, trees, crop, grass
    a, b, moved = cr.check_built(ca, cb, ref)
    assert moved == 1
    assert a.tolist() == [[7, 2, 5, 7]] and b.tolist() == [[7, 2, 7, 2]]
    # the change in built-up pixels is exactly Esri's
    assert int((b == 7).sum() - (a == 7).sum()) == int((cb == 7).sum() - (ca == 7).sum())


def test_built_check_without_reference_changes_nothing():
    ca = np.full((2, 2), 7, dtype="uint8")
    a, b, moved = cr.check_built(ca, ca, None)
    assert moved == 0 and a is ca


def test_wettest_days_and_levels():
    daily = {"time": [f"{y}-06-01" for y in range(2000, 2012)], "precipitation_sum": [80.0] * 11 + [300.0]}
    rain = cr.wettest_days(daily)
    assert rain["usual_wettest_day_mm"] == 80.0 and rain["record_day_mm"] == 300.0 and rain["record_year"] == 2011
    assert cr.rain_level(75.2) == "high" and cr.rain_level(50) == "medium"
    assert cr.rain_level(26) == "very_low" and cr.rain_level(35) == "low"


def test_flood_takes_the_higher_of_river_and_rain():
    river = {"level": "low", "level_label": "Low", "high_share": 0.01, "headline": "1% is high.", "meaning": "m"}
    rain = cr.rain_flood({"usual_wettest_day_mm": 76.0, "record_day_mm": 300.0, "record_year": 2017, "years": 30})
    out = cr.combine_flood(river, rain)
    assert out["level"] == "high" and out["river"]["level"] == "low" and out["rain"]["level"] == "high"
    assert "Heavy rain" in out["meaning"]
    dry = cr.rain_flood({"usual_wettest_day_mm": 10.0, "record_day_mm": 30.0, "record_year": 2010, "years": 30})
    assert cr.combine_flood({**river, "level": "very_high", "level_label": "Very high"}, dry)["level"] == "very_high"
    assert cr.combine_flood(river, None)["level"] == "low"


def test_report_uses_reference_and_rain_when_given():
    ref = RecordedLandMap()

    class NoBuilt:
        def read(self, bbox, shape):
            return np.full(shape, 30, dtype="uint8")  # WorldCover: grass everywhere

    rain = lambda bbox: {"usual_wettest_day_mm": 90.0, "record_day_mm": 250.0, "record_year": 2017, "years": 30}
    report = cr.build_report(BOX, "Houston", 2018, 2023, RecordedLandsat(), nl.SampleSource(), ref, flood_ok,
                             reference_source=NoBuilt(), rain_fn=rain)
    plain = cr.build_report(BOX, "Houston", 2018, 2023, RecordedLandsat(), nl.SampleSource(), ref, flood_ok)
    assert report["land"]["built_checked"] is True
    assert report["metrics"]["a"]["built_pct"] <= plain["metrics"]["a"]["built_pct"]
    assert report["metrics"]["change"]["built_pp"] == plain["metrics"]["change"]["built_pp"]
    assert report["flood"]["rain"]["level"] == "high"


def test_real_land_map_gets_the_worldcover_check(monkeypatch):
    seen = {}

    class RealLike(cr.LandMapSource):
        def read(self, bbox, year, shape):
            return RecordedLandMap().read(bbox, year, shape)

    def fake_reference(bbox, shape, source=None):
        seen["source"] = source
        return None

    monkeypatch.setattr(cr, "fetch_reference", fake_reference)
    cr.build_report(BOX, "Houston", 2018, 2023, RecordedLandsat(), nl.SampleSource(), RealLike(), flood_ok)
    assert isinstance(seen.get("source"), cr.BuiltReferenceSource)


def test_weather_swing_is_flagged_in_meaning():
    assert cr.weather_swing({"greenery_pp": -24, "heat_c": 6.4})
    assert cr.weather_swing({"greenery_pp": 1, "heat_c": -4.5})
    assert not cr.weather_swing({"greenery_pp": 5, "heat_c": 2})
    assert not cr.weather_swing({"greenery_pp": None, "heat_c": None})
    report = {"city": "Houston", "land": None, "metrics": {"change": {"greenery_pp": -24, "heat_c": 6.4}}, "flood": {}}
    text = cr.meaning(report)
    assert "mostly the weather of those two summers" in text
    assert "6.4 °C higher" not in text


def test_season_gap_between_picture_dates():
    may = ["2018-05-02", "2018-05-09", "2018-05-09", "2018-05-25"]
    april = ["2023-04-06", "2023-04-21", "2023-04-21", "2023-04-30"]
    assert cr.season_gap_days(may, april) == 18 >= cr.SEASON_GAP_DAYS
    assert cr.season_gap_days(["2018-12-30"], ["2023-01-02"]) == 3  # across the new year
    assert cr.season_gap_days([], april) is None


def test_sharp_picture_masks_cloud_shadow_and_cloud():
    import numpy as np

    def scene(scl, value):
        full = lambda v: np.full((2, 2), v, "float32")  # noqa: E731
        return {"SCL": full(scl), "B04": full(value), "B03": full(value), "B02": full(value)}

    # Day 1 is cloud shadow (SCL 3), day 2 clear ground, day 3 cloud (SCL 9): only the clear day is shown.
    picture, share = cr.compose_sharp([scene(3, 0.01), scene(5, 0.12), scene(9, 0.8)])
    assert share == 1.0 and np.allclose(picture["show_red"], 0.12)
    # No clear day: a shadow-free, cloud-free day is not available, so the least bright day (the shadow),
    # never the white cloud.
    picture, share = cr.compose_sharp([scene(3, 0.02), scene(9, 0.8)])
    assert share == 0.0 and np.allclose(picture["show_blue"], 0.02)


def test_sharp_grid_is_10_m_up_to_full_hd():
    assert 990 <= max(cr.sharp_shape((0.0, 0.0, 0.09, 0.09))) <= 1010  # 10 km box: about 1000 px at 10 m
    assert max(cr.sharp_shape((0.0, 0.0, 0.27, 0.27))) == 1920  # 30 km box: capped at Full HD


def test_no_score_without_the_land_map_and_the_report_says_why():
    """A report without built-up land, trees and water once still showed "52/100 (C)"."""

    class NoMap(RecordedLandMap):
        def read(self, bbox, year, shape):
            raise RuntimeError("down")

    report = cr.build_report(BOX, "Ahmedabad", 2018, 2023, RecordedLandsat(), nl.SampleSource(), NoMap(), flood_ok)
    assert report["score"] is None and report["grade"] is None
    assert "land map" in report["score_note"]
    text = "".join(page.extract_text() for page in PdfReader(io.BytesIO(cr.render_pdf(report))).pages)
    assert "No overall score" in text and "land map" in text and "/100  (grade" not in text
    assert build()["score_note"] is None


def test_green_month_follows_the_rain():
    """Green plants were counted in the driest hot month (Delhi: May), when fields are brown everywhere."""
    around = lambda lon, lat: (lon - 0.1, lat - 0.1, lon + 0.1, lat + 0.1)  # noqa: E731
    assert cr.green_month(around(77.2, 28.6)) in (9, 10)  # Delhi: after the monsoon
    assert cr.green_month(around(23.7, 38.0)) in (3, 4)  # Athens: spring
    assert cr.green_month(around(13.4, 52.5)) in (6, 7, 8)  # Berlin: summer
    assert cr.green_month(around(18.6, -33.9)) in (8, 9, 10)  # Cape Town: after the winter rain


def _merged(dates, green=0.45):
    ones = np.ones((4, 4), "float32")
    return {"meta": {"dates": dates}, "clear": np.ones((4, 4), bool), "red": ones * 0.04, "nir": ones * green}


def test_greenery_is_only_compared_in_the_same_weeks():
    same = cr.compare_greenery(_merged(["2018-09-10"]), _merged(["2023-09-14"]))
    assert same and same["dates_a"] == ["2018-09-10"]
    assert cr.compare_greenery(_merged(["2018-05-10"]), _merged(["2023-09-14"])) is None
    assert cr.compare_greenery(None, _merged(["2023-09-14"])) is None


def test_heat_from_other_weeks_is_left_out_of_the_score():
    class Shifted(RecordedLandsat):
        def search(self, bbox, year, whole_year=False, month=None):
            items = super().search(bbox, year, whole_year, month)
            if year == 2023:
                for item in items:
                    item["properties"]["datetime"] = item["properties"]["datetime"].replace("-04-", "-06-")
            return items

    report = build(Shifted())
    change = report["metrics"]["change"]
    assert not report["greenery"]["like_for_like"] and report["greenery"]["note"] in report["notes"]
    assert change["greenery_pp"] is None
    assert report["score"] == cr.score({**change, "night_lights_pct": None, "heat_c": None})


def test_band_reads_stay_far_below_the_shared_file_pool():
    """112 reads at once used up GDAL's pool of 100 files and the report waited for ever."""
    assert cr._BAND_READS._initial_value <= 50


def test_a_slow_land_map_is_waited_for(monkeypatch):
    """Dhaka, first run: the land map took over a minute, was left out, and the report had no score."""
    import time

    class SlowMap(RecordedLandMap):
        def read(self, bbox, year, shape):
            time.sleep(1.5)
            return super().read(bbox, year, shape)

    monkeypatch.setattr(cr, "PART_WAIT", 0)
    report = cr.build_report(BOX, "Dhaka", 2018, 2023, RecordedLandsat(), nl.SampleSource(), SlowMap(), flood_ok)
    assert report["land"] is not None and report["score"] is not None
