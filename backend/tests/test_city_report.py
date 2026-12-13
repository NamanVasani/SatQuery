"""City report card: metrics, notes, score, PDF and API from recorded-style synthetic Landsat layers."""

import httpx
import numpy as np
import pytest
from fastapi.testclient import TestClient
from pypdf import PdfReader
import io

from app import city_report as cr
from app import nightlights as nl
from app.main import app

N = 60


def _dn(reflectance):
    return ((np.asarray(reflectance) + 0.2) / 2.75e-05).astype("uint16")


def synthetic_city(year_b: bool) -> dict:
    """Green fields, a city in the middle, two lakes. In year B the city grows east and the lakes shrink."""
    red, green, blue, nir, swir = (np.full((N, N), v) for v in (0.04, 0.08, 0.04, 0.45, 0.20))
    built = np.zeros((N, N), bool)
    built[20:40, 20:35] = True
    if year_b:
        built[20:40, 35:55] = True  # growth to the east
    for mask, values in ((built, (0.20, 0.18, 0.16, 0.22, 0.30)),):
        for band, v in zip((red, green, blue, nir, swir), values):
            band[mask] = v
    lakes = np.zeros((N, N), bool)
    lakes[2:12, 2:12] = True
    lakes[45:57, 3:15] = True
    if year_b:
        lakes[2:12, 7:12] = False  # first lake halves
        lakes[45:57, 9:15] = False  # second lake halves
    for band, v in zip((red, green, blue, nir, swir), (0.03, 0.06, 0.05, 0.02, 0.01)):
        band[lakes] = v
    qa = np.full((N, N), 21824, dtype="uint16")  # clear land per Landsat C2 QA
    thermal_k = np.full((N, N), 310.0 + (2.0 if year_b else 0.0))
    thermal = ((thermal_k - 149.0) / 0.00341802).astype("uint16")
    return {"red": _dn(red), "green": _dn(green), "blue": _dn(blue), "nir": _dn(nir), "swir": _dn(swir), "qa": qa, "thermal": thermal}


class RecordedLandsat:
    kind = "landsat"

    def __init__(self):
        self.reads = 0

    def search(self, bbox, year, around=None):
        return [{"id": f"LC08_TEST_{year}", "properties": {"datetime": f"{year}-04-10T05:00:00Z", "platform": "landsat-8", "eo:cloud_cover": 1.0}}]

    def read(self, item, bbox):
        self.reads += 1
        return synthetic_city("2024" in item["id"])


@pytest.fixture(autouse=True)
def isolated_cache(monkeypatch, tmp_path):
    monkeypatch.setattr(cr, "CACHE", tmp_path / "city")


def test_metrics_notes_and_score_from_recorded_layers():
    source = RecordedLandsat()
    report = cr.build_report((72.5, 22.95, 72.7, 23.1), "Ahmedabad", 2019, 2024, source, nl.SampleSource())
    a, b, change = report["metrics"]["a"], report["metrics"]["b"], report["metrics"]["change"]
    assert b["built_pct"] > a["built_pct"] and b["greenery_pct"] < a["greenery_pct"] and b["water_pct"] < a["water_pct"]
    assert change["heat_c"] == pytest.approx(2.0, abs=0.1)
    notes = " ".join(report["notes"])
    assert "grew towards the east" in notes
    assert "2 lakes or ponds shrank" in notes
    assert "sample data" in notes
    assert 0 <= report["score"] < 50 and report["grade"] in "CDE"
    assert report["images"]["a"] and report["images"]["b"]
    # Second build uses the disk cache: no new Landsat reads.
    cr.build_report((72.5, 22.95, 72.7, 23.1), "Ahmedabad", 2019, 2024, source, nl.SampleSource())
    assert source.reads == 2


def test_score_formula_is_documented_and_bounded():
    assert cr.score({}) == 50
    assert cr.score({"greenery_pp": 5, "water_pp": 2, "heat_c": -1}) == 50 + 10 + 3 + 4
    assert cr.score({"heat_c": 40}) == 30  # heat counts at most ±5 °C
    assert cr.score({"heat_c": 40, "greenery_pp": -20}) == 0 and cr.score({"greenery_pp": 100}) == 100
    assert cr.score({"night_lights_pct": 900}) == 60  # capped at +100% -> +10
    assert "50 +" in cr.SCORE_FORMULA


def test_summer_window_by_hemisphere():
    assert cr.summer_window(30.0, 2024)[2].startswith("May")
    assert cr.summer_window(13.0, 2024)[0] == "2024-03-01"
    assert cr.summer_window(-34.0, 2024)[0] == "2023-12-01"
    assert cr.platforms(2024) == ["landsat-8", "landsat-9"] and cr.platforms(1995) == ["landsat-5"]


def test_satellite_label_is_plain():
    assert cr.satellite_label("landsat-8") == "satellite picture (Landsat 8)"
    assert cr.satellite_label("") == "satellite picture"


def test_pdf_has_unicode_score_and_notes():
    report = cr.build_report((72.5, 22.95, 72.7, 23.1), "São Paulo", 2019, 2024, RecordedLandsat(), nl.SampleSource())
    pdf = cr.render_pdf(report)
    assert pdf.startswith(b"%PDF")
    text = "".join(page.extract_text() for page in PdfReader(io.BytesIO(pdf)).pages)
    assert "São Paulo" in text and f"{report['score']}/100" in text and "°C" in text


def test_api_build_pdf_and_errors(monkeypatch):
    monkeypatch.setattr(cr, "_source", RecordedLandsat())
    monkeypatch.setattr(nl, "get_source", lambda settings=None: nl.SampleSource())
    client = TestClient(app)
    body = {"bbox": [72.5, 22.95, 72.7, 23.1], "city": "Ahmedabad", "year_a": 2019, "year_b": 2024}
    built = client.post("/api/cityreport/build", json=body)
    assert built.status_code == 200 and built.json()["score_formula"]
    pdf = client.post("/api/cityreport/pdf", json=body)
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    assert "city-report-Ahmedabad-2019-2024.pdf" in pdf.headers["content-disposition"]
    local = client.post("/api/cityreport/pdf", json={**body, "city": "Surat (સુરત), Gujarat, India"})
    assert local.status_code == 200, "a local-script city name must not crash the PDF download"
    assert "city-report-Surat-Gujarat-India-2019-2024.pdf" in local.headers["content-disposition"]
    text = "".join(page.extract_text() for page in PdfReader(io.BytesIO(local.content)).pages)
    assert "landsat-" not in text and "x (greenery" not in text and "How the score works: 50 means" in text
    assert client.post("/api/cityreport/build", json={**body, "year_b": 2019}).status_code == 422
    assert client.post("/api/cityreport/build", json={**body, "bbox": [70, 20, 73, 23]}).status_code == 422


def test_no_scene_and_network_errors_are_plain(monkeypatch):
    class Empty(RecordedLandsat):
        def search(self, bbox, year, around=None):
            return []

    class Offline(RecordedLandsat):
        def search(self, bbox, year, around=None):
            raise httpx.ConnectError("down")

    with pytest.raises(cr.CityReportError) as err:
        cr.fetch_year((72.5, 22.95, 72.7, 23.1), 2024, Empty())
    assert err.value.status == 404 and "No clear Landsat picture" in str(err.value)
    with pytest.raises(cr.CityReportError) as err:
        cr.fetch_year((72.5, 22.95, 72.7, 23.1), 2024, Offline())
    assert "Planetary Computer" in str(err.value)


def test_cloudy_scene_is_skipped():
    class Cloudy(RecordedLandsat):
        def read(self, item, bbox):
            layers = synthetic_city(False)
            layers["qa"][:] = 1 << 3  # cloud everywhere
            return layers

    with pytest.raises(cr.CityReportError) as err:
        cr.fetch_year((72.5, 22.95, 72.7, 23.1), 2024, Cloudy())
    assert "too cloudy" in str(err.value)


def test_city_report_never_touches_copernicus(monkeypatch):
    from app import cdse

    def boom(*args, **kwargs):
        raise AssertionError("Copernicus must not be called")

    monkeypatch.setattr(cdse.CDSEClient, "__init__", boom)
    report = cr.build_report((72.5, 22.95, 72.7, 23.1), "Ahmedabad", 2019, 2024, RecordedLandsat(), nl.SampleSource())
    assert report["score"] >= 0


def test_second_year_prefers_the_same_month():
    class TwoMonths(RecordedLandsat):
        def search(self, bbox, year, around=None):
            if year == 2024 and around == 4:
                return [{"id": "LC08_TEST_2024_APR", "properties": {"datetime": "2024-04-20T05:00:00Z", "platform": "landsat-8"}}]
            month = "04" if year == 2019 else "05"
            return [{"id": f"LC08_TEST_{year}", "properties": {"datetime": f"{year}-{month}-10T05:00:00Z", "platform": "landsat-8"}}]

    report = cr.build_report((72.5, 22.95, 72.7, 23.1), "Ahmedabad", 2019, 2024, TwoMonths(), nl.SampleSource())
    assert report["scenes"]["b"]["date"] == "2024-04-20"
    assert not any("days apart" in n for n in report["notes"])


def test_warns_when_months_differ():
    class Mismatch(RecordedLandsat):
        def search(self, bbox, year, around=None):
            if around:
                return []
            month = "03" if year == 2019 else "06"
            return [{"id": f"LC08_TEST_{year}", "properties": {"datetime": f"{year}-{month}-10T05:00:00Z", "platform": "landsat-8"}}]

    report = cr.build_report((72.5, 22.95, 72.7, 23.1), "Ahmedabad", 2019, 2024, Mismatch(), nl.SampleSource())
    assert any("days apart" in n and "10 Mar" in n and "10 Jun" in n for n in report["notes"])


def test_sample_night_lights_do_not_change_the_score():
    """Deep QA P30: made-up sample night lights moved the score (0.1 x their % change)."""
    report = cr.build_report((72.5, 22.95, 72.7, 23.1), "Ahmedabad", 2019, 2024, RecordedLandsat(), nl.SampleSource())
    change = report["metrics"]["change"]
    assert report["score"] == cr.score({**change, "night_lights_pct": None})


def _black(layers: dict, share: float = 0.99) -> dict:
    """Final test bug 1: a scene whose QA looks clear but whose picture is almost all black (DN 0 / fill)."""
    rows = int(N * share)
    for key in ("red", "green", "blue", "nir", "swir"):
        layers[key][:rows] = 0
    layers["qa"][:rows] = 1  # fill
    return layers


def test_black_scene_is_never_scored_and_another_date_is_used():
    class OneBlack(RecordedLandsat):
        def search(self, bbox, year, around=None):
            return [
                {"id": f"LC08_BLACK_{year}", "properties": {"datetime": f"{year}-04-10T05:00:00Z"}},
                {"id": f"LC08_GOOD_{year}", "properties": {"datetime": f"{year}-04-26T05:00:00Z"}},
            ]

        def read(self, item, bbox):
            layers = synthetic_city("2024" in item["id"])
            return _black(layers) if "BLACK" in item["id"] else layers

    report = cr.build_report((72.75, 21.1, 72.95, 21.3), "Surat", 2016, 2024, OneBlack(), nl.SampleSource())
    assert report["scenes"]["b"]["scene"] == "LC08_GOOD_2024"
    assert report["scenes"]["a"]["scene"] == "LC08_GOOD_2016"


def test_all_black_scenes_are_refused_plainly():
    class AllBlack(RecordedLandsat):
        def read(self, item, bbox):
            layers = synthetic_city("2024" in item["id"])
            return _black(layers) if "2024" in item["id"] else layers

    with pytest.raises(cr.CityReportError) as err:
        cr.build_report((72.75, 21.1, 72.95, 21.3), "Surat", 2016, 2024, AllBlack(), nl.SampleSource())
    assert err.value.status == 404 and "black" in str(err.value) and "not scored" in str(err.value)


def test_black_cached_scene_is_ignored(tmp_path):
    bbox = (72.75, 21.1, 72.95, 21.3)
    key = cr._cache_key(bbox, 2024, None)
    cr.CACHE.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(cr.CACHE / f"{key}.npz", **_black(synthetic_city(True)))
    (cr.CACHE / f"{key}.json").write_text('{"scene": "old-black", "date": "2024-04-10"}')
    data = cr.fetch_year(bbox, 2024, RecordedLandsat())
    assert data["meta"]["scene"] == "LC08_TEST_2024"


def test_report_pictures_are_full_hd_squares():
    import base64
    from PIL import Image

    report = cr.build_report((72.5, 22.95, 72.7, 23.1), "Ahmedabad", 2019, 2024, RecordedLandsat(), nl.SampleSource())
    for key in ("a", "b"):
        img = Image.open(io.BytesIO(base64.b64decode(report["images"][key])))
        assert img.size == (1920, 1920)
