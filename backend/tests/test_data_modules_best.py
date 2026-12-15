"""Data/ML module upgrades: land-cover pixel size, keyless building history, free night lights, crop v3 inputs."""

import asyncio
import base64
import io
import json
from datetime import date

import httpx
import numpy as np
import pytest
from PIL import Image

from app import crop_type, infrastructure, landcover_s2
from app import nightlights as nl
from app.config import Settings
from app.models import InfrastructureHistoryRequest

# ---------------------------------------------------------------- land cover


def test_model_grid_matches_training_pixel_size():
    # A city box of 0.13 degrees is exactly the training box: 512 pixels across.
    assert landcover_s2.model_grid((77.144, 28.56, 77.274, 28.666)) == (512, 417)
    # Tiny and huge boxes are clamped so the model never sees silly sizes.
    assert landcover_s2.model_grid((0, 0, 0.001, 0.001)) == (128, 128)
    assert landcover_s2.model_grid((0, 0, 2, 2)) == (1024, 1024)


def test_to_model_grid_is_nearest_subsample():
    refl = np.arange(6 * 40 * 40, dtype="float32").reshape(6, 40, 40)
    clear = np.ones((40, 40), bool)
    bbox = (0, 0, 10 * landcover_s2.TRAIN_DEG_PER_PIXEL * 1.0 + 1e-12, 10 * landcover_s2.TRAIN_DEG_PER_PIXEL)
    small, small_clear = landcover_s2.to_model_grid(refl, clear, bbox)
    assert small.shape[0] == 6 and small_clear.shape == small.shape[1:]
    # every value comes straight from the input (no blending)
    assert np.isin(small, refl).all()


def test_upsample_keeps_size_and_smooth_probabilities():
    probs = np.zeros((4, 8, 8), "float32")
    probs[1, :, :4] = 1
    probs[0, :, 4:] = 1
    big = landcover_s2.upsample(probs, 32, 32)
    assert big.shape == (4, 32, 32)
    labels = big.argmax(0)
    assert labels[:, 0].tolist() == [1] * 32 and labels[:, -1].tolist() == [0] * 32


@pytest.mark.skipif(not landcover_s2.MODEL_PATH.is_file(), reason="model missing")
def test_predict_for_bbox_draws_on_full_grid():
    rng = np.random.default_rng(0)
    refl = rng.uniform(0.02, 0.3, (6, 96, 96)).astype("float32")
    clear = np.ones((96, 96), bool)
    bbox = (77.0, 28.0, 77.0 + 48 * landcover_s2.TRAIN_DEG_PER_PIXEL, 28.0 + 48 * landcover_s2.TRAIN_DEG_PER_PIXEL)
    labels = landcover_s2.predict_for_bbox(refl, clear, bbox)
    assert labels.shape == (96, 96) and labels.max() < 4


def test_app_benchmark_numbers_are_recorded():
    """The before/after land-cover numbers quoted in the PR come from this file."""
    from pathlib import Path

    path = Path(__file__).resolve().parents[1] / "eval" / "landcover" / "app_benchmark.json"
    data = json.loads(path.read_text())
    rows = [r for r in data["per_place"].values() if "old" in r]
    assert len(rows) >= 5
    for r in rows:
        assert r["new"]["classify_s"] < r["old"]["classify_s"]


# ---------------------------------------------------------------- building history (keyless)


def test_id_limits_grow_with_years():
    for kind in ("way", "relation", "node"):
        limits = [infrastructure.id_limit(kind, y) for y in range(2010, 2026)]
        assert all(a < b for a, b in zip(limits, limits[1:])), kind
    assert infrastructure.id_limit("way", 2099) is None  # newer than the table: everything on the map


def test_overpass_query_has_one_stat_per_year_and_id_filters():
    q = infrastructure.overpass_history_query([77.2, 28.6, 77.23, 28.63], 2018, 2020)
    assert q.count("make stat") == 3
    assert "(28.6,77.2,28.63,77.23)" in q
    assert f"(if:id()<{infrastructure.id_limit('way', 2018)})" in q
    assert "sum(length())" in q and "[out:json]" in q


def _stat(year, b, road, shops, am):
    return {"type": "stat", "id": year, "tags": {"year": str(year), "buildings": str(b), "road_m": str(road),
                                                  "shops": str(shops), "amenities": str(am)}}


def test_parse_overpass_history_records_and_rejects_gaps():
    payload = {"elements": [_stat(2019, 10, 1500.0, 1, 2), _stat(2020, 12, 2500.5, 3, 4)]}
    rows = infrastructure.parse_overpass_history(payload, 2019, 2020)
    assert [r.building_count for r in rows] == [10, 12]
    assert rows[1].road_length_km == 2.5 and rows[0].building_area_km2 is None
    with pytest.raises(ValueError):
        infrastructure.parse_overpass_history({"elements": [_stat(2019, 1, 1, 1, 1)]}, 2019, 2020)
    with pytest.raises(ValueError):
        infrastructure.parse_overpass_history({"elements": [_stat(2019, -1, 1, 1, 1)]}, 2019, 2019)


class _FakeOverpass:
    calls: list = []

    def __init__(self, *a, **k):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def post(self, url, data=None, **k):
        _FakeOverpass.calls.append(url)
        if len(_FakeOverpass.calls) <= 2:  # first server is full twice (first try + retry)
            return httpx.Response(504, text="busy", request=httpx.Request("POST", url))
        body = {"elements": [_stat(y, 100 + y - 2019, 1000 * (y - 2018), 1, 1) for y in (2019, 2020, 2021)]}
        return httpx.Response(200, json=body, request=httpx.Request("POST", url))


def test_history_without_ohsome_key_uses_free_overpass(monkeypatch):
    from datetime import datetime, timezone

    monkeypatch.setattr(infrastructure, "LEGACY_OHSOME_SUNSET", datetime(2000, 1, 1, tzinfo=timezone.utc))
    monkeypatch.setattr(infrastructure, "OVERPASS_RETRY_SECONDS", 0)
    monkeypatch.setattr(infrastructure.httpx, "AsyncClient", _FakeOverpass)
    _FakeOverpass.calls = []
    client = infrastructure.InfrastructureClient(Settings(_env_file=None, ohsome_api_key=None))
    request = InfrastructureHistoryRequest(west=77.2, south=28.6, east=77.23, north=28.63, year_from=2019, year_to=2021)
    result = asyncio.run(client.history(request))
    assert result.method == "osm_id_order" and [r.building_count for r in result.records] == [100, 101, 102]
    assert _FakeOverpass.calls[0] == _FakeOverpass.calls[1] != _FakeOverpass.calls[2]  # retry, then next server
    assert any("first added" in text for text in result.limitations)
    # second call is served from the cache
    asyncio.run(client.history(request))
    assert len(_FakeOverpass.calls) == 3


# ---------------------------------------------------------------- night lights (free, no token)


def _dnb_png(grey: np.ndarray, alpha: np.ndarray | None = None) -> bytes:
    rgba = np.stack([grey, grey, grey, alpha if alpha is not None else np.full_like(grey, 255)], -1).astype("uint8")
    buf = io.BytesIO()
    Image.fromarray(rgba, "RGBA").save(buf, "PNG")
    return buf.getvalue()


def test_decode_dnb_png_uses_nasa_colour_table():
    grey = np.array([[7, 255], [13, 0]])
    alpha = np.array([[255, 255], [255, 0]])
    values = nl.decode_dnb_png(_dnb_png(grey, alpha))
    assert values[0, 0] == pytest.approx(0.05)  # bin [0, 0.1)
    assert values[0, 1] == pytest.approx(38.2)  # top bin is capped
    assert values[1, 0] == pytest.approx(0.15)
    assert np.isnan(values[1, 1])  # transparent = no data


class _FakeGibs:
    def __init__(self):
        self.calls = 0

    def get(self, url, params=None):
        self.calls += 1
        h, w = int(params["HEIGHT"]), int(params["WIDTH"])
        year = int(params["TIME"][:4])
        grey = np.full((h, w), 120 + 10 * (year - 2015))  # above the faint-glow level (3)
        grey[: h // 2] = 7
        return httpx.Response(200, content=_dnb_png(grey), headers={"content-type": "image/png"},
                              request=httpx.Request("GET", url))


def test_gibs_source_builds_yearly_median_and_caches(tmp_path):
    fake = _FakeGibs()
    src = nl.GibsSource(tmp_path, client=fake, workers=1)
    bbox = (72.5, 22.9, 72.8, 23.2)
    grid = src.grid(nl.ANNUAL, (2016, None), bbox)
    assert grid.shape == (72, 72) and fake.calls == 6
    assert src.grid(nl.ANNUAL, (2016, None), bbox) is not None and fake.calls == 6  # cached
    # the current, unfinished year has too few past days for a yearly value
    assert src.grid(nl.ANNUAL, (date.today().year + 1, None), bbox) is None


def test_free_report_is_real_with_growth_legend_and_full_hd_maps(tmp_path):
    src = nl.GibsSource(tmp_path, client=_FakeGibs(), workers=1)
    report = nl.analyse((72.5, 22.9, 72.8, 23.2), 2016, 2018, place="Ahmedabad (અમદાવાદ)", source=src)
    assert report["sample"] is False and report["source"] == "nasa_free"
    assert "daily pictures" in report["source_label"]
    assert report["growth"]["from"] == "2016" and report["growth"]["to"] == "2018"
    assert report["growth"]["brightness_change_pct"] > 0
    assert report["growth"]["lit_km2_to"] > 0
    assert [s["value"] for s in report["legend"]] == sorted(s["value"] for s in report["legend"])
    for key in ("first", "last", "growth"):
        img = Image.open(io.BytesIO(base64.b64decode(report["maps"][key]["png"])))
        assert max(img.size) == 1920
    assert "Lit ground" in report["summary"]
    assert any("trends and comparisons" in c for c in report["caveats"])


def test_status_reports_free_mode_without_token(monkeypatch):
    from fastapi.testclient import TestClient

    from app.config import get_settings
    from app.main import app

    settings = get_settings()
    monkeypatch.setattr(settings, "nasa_earthdata_token", None)
    monkeypatch.setattr(settings, "nightlights_sample", False)
    body = TestClient(app).get("/api/nightlights/status").json()
    assert body["mode"] == "nasa_free" and body["sample"] is False


# ---------------------------------------------------------------- crop type v3 inputs


def test_v3_features_add_curve_steps_and_location():
    n = len(crop_type.FEATURE_NAMES)
    X = np.random.default_rng(0).uniform(0, 1, (3, n))
    V = crop_type.v3_features(X, np.array([80.0, 81.0, 82.0]), np.array([26.0, 26.5, 27.0]))
    assert V.shape == (3, n + len(crop_type.V3_EXTRA_NAMES))
    assert V[:, -1].tolist() == [80.0, 81.0, 82.0] and V[:, -2].tolist() == [26.0, 26.5, 27.0]
    row = crop_type.model_input(X[0], 80.0, 26.0, {"feature_set": "v3"})
    assert row.shape == (1, V.shape[1])
    assert crop_type.model_input(X[0], 80.0, 26.0, {}).shape == (1, n)


def test_v3_comparison_is_recorded_and_honest():
    """v3 was tried; it is only used if its gain was clearly above zero (it was not, so v2 stays)."""
    from pathlib import Path

    comparison = json.loads((Path(__file__).resolve().parents[1] / "eval" / "crop_type" / "v3_comparison.json").read_text())
    _, card = crop_type.load_model()
    clearly = comparison["bootstrap"]["macro_f1_diff_95ci"][0] > 0
    assert (card.get("feature_set") == "v3") == clearly


# ---------------------------------------------------------------- crop map: fine 5.5 km picture


def test_crop_atlas_fine_map_is_full_hd_india_only_with_legend():
    from app import crop_atlas

    india = crop_atlas.analyse("wheat", "IND")
    fine = india["fine"]
    assert fine and fine["width"] == 1920  # owner rule: Full HD = 1920 wide (was 1800 x 1920)
    img = Image.open(io.BytesIO(base64.b64decode(fine["png"])))
    assert img.size == (fine["width"], fine["height"])
    values = [s["value"] for s in fine["legend"]]
    assert values == sorted(values) and fine["squares_with_crop"] > 1000
    assert "fine_map" in india["sources"] and "0.05°" in fine["source"]
    # Worldwide since the farms quality round: every country gets the fine 5.5 km map.
    for iso in ("PAK", "USA", "BRA", "KEN", "FRA", "AUS"):
        other = crop_atlas.analyse("wheat" if iso != "BRA" else "soybean", iso)["fine"]
        assert other and other["width"] == 1920 and other["squares_with_crop"] > 50


def test_crop_atlas_fine_map_masks_neighbour_countries():
    from app import crop_atlas

    window = crop_atlas.country_window("IND")
    h, w = int(round((window[3] - window[1]) / 0.05)), int(round((window[2] - window[0]) / 0.05))
    mask = crop_atlas._mask("IND", window, h, w)
    west, south, east, north = window
    lahore = (int((north - 31.55) / 0.05), int((74.34 - west) / 0.05))  # Pakistan: outside
    delhi = (int((north - 28.61) / 0.05), int((77.21 - west) / 0.05))
    assert not mask[lahore] and mask[delhi]


def test_crop_atlas_is_worldwide():
    from app import crop_atlas

    names = [c["name"] for c in crop_atlas.country_list()]
    assert names == sorted(names) and "Antarctica" not in names  # A-Z, no country first, no empty places
    import re

    labels = " ".join(c["label"] for c in crop_atlas.crop_list())
    for indian_only in ("makka", "sarson", "aloo", "pyaz", "jau", "til", "moongphali", "mosambi", "bajra", "jowar"):
        assert not re.search(rf"\b{indian_only}\b", labels.lower()), indian_only
    for crop in ("Grapes", "Olives", "Apples", "Sugar beet"):
        assert crop in labels
    grape = crop_atlas.analyse("grape", "FRA")
    assert "Gironde" in grape["summary"] and grape["fine"]


def test_keyed_ohsome_failure_falls_back_to_free_overpass(monkeypatch):
    from fastapi import HTTPException
    from pydantic import SecretStr

    client = infrastructure.InfrastructureClient(Settings(_env_file=None, ohsome_api_key=SecretStr("k")))

    async def ohsome_down(request):
        raise HTTPException(504, "budget")

    async def free(request):
        return "free-result"

    monkeypatch.setattr(client, "_history_primary", ohsome_down)
    monkeypatch.setattr(client, "_overpass_history", free)
    request = InfrastructureHistoryRequest(west=77.2, south=28.6, east=77.23, north=28.63, year_from=2019, year_to=2020)
    assert asyncio.run(client.history(request)) == "free-result"
