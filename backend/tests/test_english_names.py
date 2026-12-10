"""Place names are shown in English (Nominatim parts without an English name come back in local script)."""
import asyncio

import httpx
import pytest

from app import geocode
from app.geocode import english_label, is_latin, search_place

CASES = [
    # (native name, English name, state, country, display_name as Nominatim may return it)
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
def test_label_is_english(native, english, state, country, display):
    label = english_label(item(native, english, state, country, display))
    assert is_latin(label) and label.startswith(english) and country in label


def test_int_name_used_when_no_name_en():
    raw = item("صور", "", "South Governorate", "Lebanon", "صور, Lebanon")
    raw["namedetails"] = {"name": "صور", "int_name": "Tyre"}
    assert english_label(raw) == "Tyre, South Governorate, Lebanon"


def test_already_english_display_name_is_kept():
    raw = item("Paris", "Paris", "Ile-de-France", "France", "Paris, Ile-de-France, Metropolitan France, France")
    assert english_label(raw) == "Paris, Ile-de-France, Metropolitan France, France"


def test_search_asks_nominatim_for_english_names():
    seen = {}

    def reply(request):
        seen.update(request.url.params)
        return httpx.Response(200, json=[item(*CASES[0])])

    geocode._cache.clear()
    places = asyncio.run(search_place("Karachi", transport=httpx.MockTransport(reply)))
    assert seen["accept-language"] == "en" and seen["namedetails"] == "1" and seen["addressdetails"] == "1"
    assert places[0]["label"] == "Karachi, Sindh, Pakistan"
