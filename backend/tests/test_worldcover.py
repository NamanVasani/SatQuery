import base64
import io

import numpy as np
from PIL import Image

from app import main, worldcover
from app.models import Scene


def codes_fixture():
    codes = np.zeros((40, 40), dtype="uint8")
    codes[:20] = 50  # built-up top half
    codes[20:, :20] = 40  # cropland
    codes[20:, 20:30] = 10  # trees
    codes[20:, 30:] = 80  # water
    return codes


def test_summary_official_shares_map_and_groups():
    bbox = (85.0, 25.0, 85.1, 25.1)
    summary = worldcover.summarise(codes_fixture(), bbox)
    shares = {c["name"]: c["fraction"] for c in summary["classes"]}
    assert abs(shares["Built-up"] - 0.5) < 0.01
    assert abs(shares["Cropland"] - 0.25) < 0.01
    assert abs(sum(shares.values()) - 1) < 0.002
    # four groups: other land, built-up, trees, water
    assert [round(v, 2) for v in summary["group_fractions"]] == [0.25, 0.5, 0.12, 0.12]
    image = Image.open(io.BytesIO(base64.b64decode(summary["map_png"].split(",", 1)[1])))
    assert image.size == (40, 40)
    assert image.getpixel((0, 0))[:3] == (250, 0, 0)  # official built-up red


def test_nodata_left_out_and_agreement_measured():
    codes = codes_fixture()
    codes[:, :5] = 0
    summary = worldcover.summarise(codes, (0, 0, 1, 1))
    assert summary["valid_fraction"] == round(35 / 40, 4)
    labels = worldcover.model_groups(codes).copy()
    clear = np.ones_like(codes, dtype=bool)
    assert worldcover.agreement(codes, labels, clear) == 1.0
    labels[:20] = 0  # model says "other land" where WorldCover says built-up
    value = worldcover.agreement(codes, labels, clear)
    assert value == 0.5


def test_reference_failure_is_optional(monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError("offline")

    monkeypatch.setattr(worldcover, "read_codes", boom)
    assert worldcover.reference((0, 0, 1, 1)) == (None, None)


def test_answer_leads_with_official_map_and_names_differences():
    reference = worldcover.summarise(codes_fixture(), (85.0, 25.0, 85.1, 25.1))
    scene = Scene(id="s", datetime="2026-03-01T00:00:00Z", cloud_cover=1, bbox=[85, 25, 85.1, 25.1])
    model = [{"fraction": f} for f in (0.25, 0.30, 0.12, 0.33)]
    text = main.landcover_answer(reference, model, scene)
    assert text.startswith("Official ESA WorldCover 2021: Built-up 50.0%")
    assert "built-up 50% → 30%" in text and "2026-03-01" in text
    full = main.landcover_reference(reference, codes_fixture(), worldcover.model_groups(codes_fixture()), np.ones((40, 40), bool), scene)
    assert full["model_agreement"] == 1.0 and "agree on 100%" in full["note"]


def test_reference_endpoint_fast_path(monkeypatch):
    from fastapi.testclient import TestClient

    summary = worldcover.summarise(codes_fixture(), (85.0, 25.0, 85.1, 25.1))
    monkeypatch.setattr(worldcover, "reference", lambda bbox, size=1920: (summary, codes_fixture()))
    main.request_times.clear()
    body = {"west": 85.0, "south": 25.0, "east": 85.1, "north": 25.1, "date_from": "2026-01-01", "date_to": "2026-03-01"}
    response = TestClient(main.app).post("/api/analysis/landcover/reference", json=body)
    assert response.status_code == 200
    assert response.json()["classes"][0]["name"] == "Built-up"
    monkeypatch.setattr(worldcover, "reference", lambda bbox, size=1920: (None, None))
    assert TestClient(main.app).post("/api/analysis/landcover/reference", json=body).status_code == 503


def test_reference_is_cached(monkeypatch):
    calls = []

    def fake(bbox, size):
        calls.append(1)
        return codes_fixture()

    worldcover._CACHE.clear()
    monkeypatch.setattr(worldcover, "read_codes", fake)
    first = worldcover.reference((1, 1, 1.1, 1.1), 40)
    again = worldcover.reference((1, 1, 1.1, 1.1), 40)
    assert first[0] is again[0] and len(calls) == 1
    worldcover._CACHE.clear()


def test_landcover_dates_follow_the_mosaic_sources():
    """Regression: header said 2026-12-10 (mosaic tiles) while the model text said 2026-11-30 (search scene)."""
    from datetime import datetime, timezone
    from types import SimpleNamespace

    scene = SimpleNamespace(datetime=datetime(2026, 11, 30, tzinfo=timezone.utc))
    tile = SimpleNamespace(datetime=datetime(2026, 12, 10, 5, 40, tzinfo=timezone.utc))
    provenance = SimpleNamespace(sources=[tile, tile])
    assert main.picture_dates(scene, provenance) == "2026-12-10"
    assert main.picture_dates(scene, None) == "2026-11-30"
