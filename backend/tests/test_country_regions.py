"""States / provinces per country for the module maps (reuses the crop-atlas ADM1 outlines)."""

from fastapi.testclient import TestClient

from app import country_regions, main


def test_pakistan_has_sindh_with_a_sensible_box():
    body = country_regions.regions("pak")
    assert body["country"] == "Pakistan"
    sindh = next(r for r in body["regions"] if r["name"] in ("Sindh", "Sind"))
    west, south, east, north = sindh["bbox"]
    assert 66 < west < east < 72 and 23 < south < north < 29
    names = [r["name"] for r in body["regions"]]
    assert names == sorted(names)


def test_api_returns_regions_and_rejects_bad_codes():
    client = TestClient(main.app)
    ok = client.get("/api/places/regions/IND")
    assert ok.status_code == 200 and any(r["name"] == "Punjab" for r in ok.json()["regions"])
    assert client.get("/api/places/regions/ZZZ").status_code == 404
    assert client.get("/api/places/regions/IN1").status_code == 404
