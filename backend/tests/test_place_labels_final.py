"""Final acceptance bugs: Indian local-script names and city-sized search boxes."""

from app.geocode import _parse, english_label


def _item(name, lat, lon, bbox, state, country="India", cc="in", kind="city", extra=None):
    return {
        "lat": str(lat), "lon": str(lon), "boundingbox": [str(v) for v in bbox], "name": name,
        "addresstype": kind, "display_name": f"{name}, {state}, {country}",
        "namedetails": {"name": name, **(extra or {})},
        "address": {"city": name, "state": state, "country": country, "country_code": cc},
    }  # fmt: skip


def test_ahmedabad_gets_gujarati_from_osm_tag():
    item = _item("Ahmedabad", 23.02, 72.57, [22.9, 23.15, 72.45, 72.7], "Gujarat", extra={"name:gu": "અમદાવાદ"})
    assert english_label(item) == "Ahmedabad (અમદાવાદ), Gujarat, India"


def test_surat_gets_local_name_from_built_in_list_when_osm_has_none():
    item = _item("Surat", 21.2, 72.84, [21.1, 21.3, 72.7, 72.95], "Gujarat")
    assert english_label(item).startswith("Surat (સુરત)")


def test_dubai_emirate_box_is_capped_to_city_size():
    item = _item("Dubai", 25.07, 55.17, [24.6, 25.36, 54.89, 56.2], "Dubai", "United Arab Emirates", "ae", "state")
    item["namedetails"] = {"name": "دبي", "name:en": "Dubai"}
    place = _parse([item])[0]
    west, south, east, north = place["bbox"]
    assert east - west <= 0.41 and north - south <= 0.41
    assert place["label"].startswith("Dubai (دبي)")


def test_a_state_search_keeps_the_large_box():
    item = _item("Gujarat", 22.4, 71.7, [20.1, 24.7, 68.1, 74.5], "Gujarat", kind="state")
    west, south, east, north = _parse([item])[0]["bbox"]
    assert east - west > 1.9
