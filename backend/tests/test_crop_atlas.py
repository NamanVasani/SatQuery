"""Crop atlas: where a crop is grown now / could be grown (offline data files)."""

import json

import pytest
from fastapi.testclient import TestClient

from app import crop_atlas, main


def top_states(crop, iso3="IND", n=6):
    return [s["name"] for s in crop_atlas.analyse(crop, iso3)["states"][:n]]


def test_data_files_load_and_list_all_major_crops():
    keys = {c["key"] for c in crop_atlas.crop_list()}
    for key in ["rice", "wheat", "maize", "sugarcane", "cotton", "mustard", "soybean", "groundnut", "bajra_millets",
                "jowar", "chana", "tur", "moong_urad", "potato", "onion", "tea", "coffee", "rubber", "jute", "banana",
                "mango"]:
        assert key in keys
    countries = crop_atlas.country_list()
    assert [c["name"] for c in countries] == sorted(c["name"] for c in countries)  # A-Z: no country first
    assert next(c for c in countries if c["iso3"] == "IND")["districts"] is True
    assert len(countries) > 150


@pytest.mark.parametrize("crop", [c["key"] for c in json.loads((crop_atlas.DATA_DIR / "crops.json").read_text())])
def test_every_crop_returns_regions_somewhere(crop):
    # Worldwide crops (olives, rye, sugar beet ...) are not grown in India: check a main grower instead.
    results = [crop_atlas.analyse(crop, iso) for iso in ("IND", "USA", "FRA", "ESP", "NGA", "BRA", "CHN")]
    result = next((r for r in results if r["counts"]["states_grown"] >= 1), None)
    assert result is not None, crop
    assert results[0]["districts"], crop
    assert result["summary"].startswith(result["crop"]["label"])
    statuses = {s["status"] for s in result["states"]}
    assert statuses <= {"grown", "suitable", "little"}
    if not result["crop"]["has_suitability"]:
        assert "suitable" not in statuses


def test_known_growing_areas_are_correct():
    assert {"Uttar Pradesh", "Maharashtra", "Karnataka"} <= set(top_states("sugarcane"))
    assert {"Kerala", "Karnataka", "Tamil Nadu"} <= set(top_states("coffee", n=3))
    assert {"Assam", "West Bengal"} <= set(top_states("tea", n=4))
    assert {"Gujarat", "Maharashtra", "Telangana"} <= set(top_states("cotton"))
    assert top_states("jute", n=1) == ["West Bengal"]
    assert {"West Bengal", "Uttar Pradesh", "Odisha"} <= set(top_states("rice", n=4))
    assert "Kerala" in top_states("rubber", n=2)


def test_country_filter_changes_regions_and_drops_districts():
    india = crop_atlas.analyse("coffee", "IND")
    brazil = crop_atlas.analyse("coffee", "bra")
    assert brazil["country"]["iso3"] == "BRA" and brazil["districts"] == []
    assert "Minas Gerais" in [s["name"] for s in brazil["states"][:3]]
    assert {s["name"] for s in india["states"]}.isdisjoint({s["name"] for s in brazil["states"]})


def test_tiny_territories_are_never_marked_suitable():
    for crop in ["rice", "sugarcane", "cotton"]:
        names = {s["name"] for s in crop_atlas.analyse(crop, "IND")["states"] if s["status"] == "suitable"}
        assert "Chandigarh" not in names


def test_unknown_crop_or_country_is_rejected():
    with pytest.raises(crop_atlas.AtlasError):
        crop_atlas.analyse("unobtainium", "IND")
    with pytest.raises(crop_atlas.AtlasError):
        crop_atlas.analyse("rice", "XXX")
    with pytest.raises(crop_atlas.AtlasError):
        crop_atlas.geometry("BRA", "adm2")


def test_api_options_analyse_and_geometry():
    client = TestClient(main.app)
    options = client.get("/api/crop-atlas/options").json()
    assert any(c["key"] == "tea" for c in options["crops"])
    response = client.post("/api/crop-atlas/analyse", json={"crop": "sugarcane", "country": "IND"})
    assert response.status_code == 200
    body = response.json()
    assert body["states"][0]["name"] == "Uttar Pradesh" and body["sources"]["grown_now"]["licence"] == "CC BY 4.0"
    geo = client.get("/api/crop-atlas/geo/IND/adm2")
    assert geo.status_code == 200
    ids = {f["id"] for f in geo.json()}
    assert {d["id"] for d in body["districts"]} <= ids


@pytest.mark.parametrize(
    "payload,status",
    [
        ({"crop": "rice", "country": "XXX"}, 422),
        ({"crop": "pizza", "country": "IND"}, 422),
        ({"crop": "Rice; drop", "country": "IND"}, 422),
        ({"crop": "rice", "country": "INDIA"}, 422),
        ({"country": "IND"}, 422),
    ],
)
def test_api_validation(payload, status):
    assert TestClient(main.app).post("/api/crop-atlas/analyse", json=payload).status_code == status


def test_api_geometry_rejects_bad_paths():
    client = TestClient(main.app)
    assert client.get("/api/crop-atlas/geo/BRA/adm2").status_code == 404
    assert client.get("/api/crop-atlas/geo/ZZZ/adm1").status_code == 404
    assert client.get("/api/crop-atlas/geo/IND/adm9").status_code == 422
