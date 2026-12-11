"""The built-in city list (public/data/cities.geojson) shows correct names and regions."""

import json
import unicodedata
from pathlib import Path

import pytest

CITIES = Path(__file__).resolve().parents[2] / "public" / "data" / "cities.geojson"


@pytest.fixture(scope="module")
def cities():
    features = json.loads(CITIES.read_text(encoding="utf-8"))["features"]
    return {f["properties"]["name"]: f["properties"] for f in features}


@pytest.mark.parametrize(
    "name, region, country, lat, lon",
    [
        ("Reykjavík", "Capital Region", "Iceland", 64.15, -21.95),
        ("Tromsø", "Troms", "Norway", 69.65, 18.96),
        ("Gothenburg", "Västra Götaland", "Sweden", 57.71, 11.97),
        ("Aarhus", "Central Denmark Region", "Denmark", 56.16, 10.20),
        ("Málaga", "Andalucía", "Spain", 36.72, -4.42),
        ("São Paulo", "São Paulo", "Brazil", -23.55, -46.63),
        ("Zürich", "Zürich", "Switzerland", 47.38, 8.54),
        ("Kraków", "Lesser Poland", "Poland", 50.06, 19.94),
        ("Copenhagen", "Capital Region of Denmark", "Denmark", 55.68, 12.57),
        ("Helsinki", "Uusimaa", "Finland", 60.17, 24.94),
        ("Bergen", "Vestland", "Norway", 60.39, 5.32),
    ],
)
def test_city_has_right_region_and_position(cities, name, region, country, lat, lon):
    city = cities[name]
    assert city["adm1name"] == region
    assert city["adm0name"] == country
    # The built-in box is 0.13 degrees wide: the point must sit in the real city.
    assert abs(city["latitude"] - lat) < 0.1 and abs(city["longitude"] - lon) < 0.1


def test_reykjavik_no_longer_filed_under_suournes(cities):
    assert not any(c["adm1name"] == "Suðurnes" and "Reykjav" in c["name"] for c in cities.values())


def test_accented_names_are_clean_unicode(cities):
    for name, city in cities.items():
        assert unicodedata.normalize("NFC", name) == name
        assert "Ã" not in name and "�" not in name
        ascii_name = city.get("nameascii") or ""
        assert ascii_name.isascii()


def test_fix_script_is_idempotent(tmp_path, monkeypatch):
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "fix_city_list", Path(__file__).resolve().parents[1] / "scripts" / "fix_city_list.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    copy = tmp_path / "cities.geojson"
    copy.write_text(CITIES.read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.setattr(module, "PATH", copy)
    module.main()
    assert copy.read_text(encoding="utf-8") == CITIES.read_text(encoding="utf-8")
