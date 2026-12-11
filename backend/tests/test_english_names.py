"""Place names show English first, with the local-script name alongside: "Karachi (کراچی), Sindh, Pakistan"."""
import asyncio

import httpx
import pytest

from app import geocode
from app.geocode import english_label, search_place
from app.infrastructure import mapped_features
from app.names import bilingual, is_latin, label_from_tags
from app.report_pdf import _text

CASES = [
    # (native name, English name, state, country, display_name as Nominatim may return it)
    ("دبي", "Dubai", "Dubai", "United Arab Emirates", "دبي, دبي, الإمارات العربية المتحدة"),
    ("کراچی", "Karachi", "Sindh", "Pakistan", "کراچی, Karachi Division, سندھ, Pakistan"),
    ("لاہور", "Lahore", "Punjab", "Pakistan", "لاہور, Lahore District, پنجاب, Pakistan"),
    ("الرياض", "Riyadh", "Riyadh Region", "Saudi Arabia", "الرياض, منطقة الرياض, Saudi Arabia"),
    ("تهران", "Tehran", "Tehran Province", "Iran", "تهران, استان تهران, Iran"),
    ("القاهرة", "Cairo", "Cairo Governorate", "Egypt", "القاهرة, محافظة القاهرة, Egypt"),
    ("ঢাকা", "Dhaka", "Dhaka Division", "Bangladesh", "ঢাকা, ঢাকা বিভাগ, Bangladesh"),
    ("東京都", "Tokyo", "Tokyo", "Japan", "東京都, 日本"),
    ("Москва", "Moscow", "Central Federal District", "Russia", "Москва, Центральный федеральный округ, Россия"),
]


def item(native, english, state, country, display):
    return {
        "lat": "24.86", "lon": "67.0", "boundingbox": ["24.7", "25.0", "66.9", "67.2"], "addresstype": "city",
        "name": native, "display_name": display,
        "namedetails": {"name": native, "name:en": english},
        "address": {"city": native, "state": state, "country": country},
    }


@pytest.mark.parametrize("native,english,state,country,display", CASES)
def test_label_is_english_first_with_local_name(native, english, state, country, display):
    label = english_label(item(native, english, state, country, display))
    assert label.startswith(f"{english} ({native})")
    assert label.endswith(country)
    assert label.count(native) == 1  # local name shown once, not repeated


def test_dubai_and_karachi_exact_labels():
    assert english_label(item(*CASES[0])) == "Dubai (دبي), United Arab Emirates"
    assert english_label(item(*CASES[1])) == "Karachi (کراچی), Sindh, Pakistan"


def test_int_name_used_when_no_name_en():
    raw = item("صور", "", "South Governorate", "Lebanon", "صور, Lebanon")
    raw["namedetails"] = {"name": "صور", "int_name": "Tyre"}
    assert english_label(raw) == "Tyre (صور), South Governorate, Lebanon"


def test_transliterated_when_no_english_name_at_all():
    raw = item("صور", "", "South Governorate", "Lebanon", "صور, Lebanon")
    raw["namedetails"] = {"name": "صور"}
    label = english_label(raw)
    assert label.endswith("(صور), South Governorate, Lebanon")
    assert is_latin(label.split(" (")[0]) and label.split(" (")[0].strip()


def test_already_english_display_name_is_kept():
    raw = item("Paris", "Paris", "Ile-de-France", "France", "Paris, Ile-de-France, Metropolitan France, France")
    assert english_label(raw) == "Paris, Ile-de-France, Metropolitan France, France"


def test_bilingual_rules():
    assert bilingual("Dubai", "دبي") == "Dubai (دبي)"
    assert bilingual("Munich", "München") == "Munich"  # Latin local name: English only
    assert bilingual("Paris", "Paris") == "Paris"
    assert bilingual("Paris", "") == "Paris"
    assert bilingual("", "Москва").endswith("(Москва)") and is_latin(bilingual("", "Москва").split(" (")[0])


def test_search_asks_nominatim_for_english_names():
    seen = {}

    def reply(request):
        seen.update(request.url.params)
        return httpx.Response(200, json=[item(*CASES[1])])

    geocode._cache.clear()
    places = asyncio.run(search_place("Karachi", transport=httpx.MockTransport(reply)))
    assert seen["accept-language"] == "en" and seen["namedetails"] == "1" and seen["addressdetails"] == "1"
    assert places[0]["label"] == "Karachi (کراچی), Sindh, Pakistan"


def test_road_and_hospital_names_are_bilingual():
    road = {"name": "شارع الشيخ زايد", "name:en": "Sheikh Zayed Road", "highway": "trunk"}
    hospital = {"name": "مستشفى راشد", "amenity": "hospital"}  # no English name mapped
    assert label_from_tags(road) == "Sheikh Zayed Road (شارع الشيخ زايد)"
    assert label_from_tags(hospital).endswith("(مستشفى راشد)") and is_latin(label_from_tags(hospital).split(" (")[0])
    payload = {"elements": [
        {"type": "way", "id": 1, "tags": road, "geometry": [{"lat": 25.2, "lon": 55.27}, {"lat": 25.21, "lon": 55.28}]},
        {"type": "node", "id": 2, "lat": 25.24, "lon": 55.31, "tags": {**hospital, "name:en": "Rashid Hospital"}},
    ]}
    features = mapped_features(payload, "https://overpass.example").features
    names = [f["properties"]["display_name"] for f in features]
    assert names == ["Sheikh Zayed Road (شارع الشيخ زايد)", "Rashid Hospital (مستشفى راشد)"]


def test_pdf_keeps_arabic_and_drops_undrawable_local_part():
    assert _text("Dubai (دبي)") == "Dubai (دبي)"  # Arabic font bundled, no boxes
    assert _text("Karachi (کراچی)") == "Karachi (کراچی)"
    assert _text("Dhaka (ঢাকা)") == "Dhaka (ঢাকা)"
    assert _text("Tokyo (東京都), Japan") == "Tokyo, Japan"  # no CJK font: English stays, no boxes
