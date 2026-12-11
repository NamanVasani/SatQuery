"""Place names shown as "English (local)", e.g. "Dubai (دبي)" or "Karachi (کراچی)".

English always comes first and is never missing: name:en, then int_name, then a Latin name, then a
transliteration of the local name (Unidecode). The local name is added in brackets only when it is
written in another script (Arabic, Urdu, Cyrillic, Chinese, Devanagari...) and differs from English.
"""

import re

try:  # optional: turns "دبي" into "dby" when OpenStreetMap has no English name at all
    from unidecode import unidecode as _unidecode
except ImportError:  # pragma: no cover - the app still works, only the last fallback is skipped
    _unidecode = None

_NON_LATIN = re.compile(r"[^\u0000-ɏḀ-ỿ -⁯]")
_ASCII_WORD = re.compile(r"[A-Za-z]")


def is_latin(text: str) -> bool:
    """True when text uses Latin letters only (English names, with accents allowed)."""
    return not _NON_LATIN.search(text)


def transliterate(text: str) -> str:
    """Latin spelling of a non-Latin name, or "" when it cannot be made readable."""
    if not _unidecode:
        return ""
    value = " ".join(_unidecode(text).split())
    if not _ASCII_WORD.search(value):
        return ""
    return value[:1].upper() + value[1:]


def bilingual(english: str, local: str) -> str:
    """ "English (local)" when local is non-Latin and different; otherwise just the English name."""
    english, local = english.strip(), local.strip()
    if not english:
        english = local if is_latin(local) else transliterate(local)
    if not english:
        return local
    if local and not is_latin(local) and local.casefold() not in english.casefold():
        return f"{english} ({local})"
    return english


def english_from_tags(tags: dict) -> str:
    """English name from OpenStreetMap tags; transliterated when no English name is mapped."""
    for key in ("name:en", "int_name", "name"):
        value = str(tags.get(key) or "").strip()
        if value and is_latin(value):
            return value
    return transliterate(str(tags.get("name") or ""))


def label_from_tags(tags: dict) -> str:
    """ "English (local)" from OpenStreetMap tags, or "" when the feature has no name."""
    return bilingual(english_from_tags(tags), str(tags.get("name") or ""))


# ----------------------------------------------------------------------------- built-in local names
# Trusted local-script names for the built-in city and country lists (GeoNames, CC BY 4.0), written by
# backend/scripts/build_local_names.py. Places without one keep their English name only.
_LOCAL_FILE = __import__("pathlib").Path(__file__).with_name("local_names.json")
_LOCAL: dict | None = None
LOCAL_NAMES_CREDIT = "Local-script place names: GeoNames (geonames.org), CC BY 4.0."


def _local_data() -> dict:
    global _LOCAL
    if _LOCAL is None:
        import json

        try:
            _LOCAL = json.loads(_LOCAL_FILE.read_text(encoding="utf-8"))
        except (OSError, ValueError):  # pragma: no cover - names are optional
            _LOCAL = {"cities": [], "countries": {}}
    return _LOCAL


def city_local_name(lat: float, lon: float, english: str = "", max_km: float = 10.0) -> str:
    """Local-script name of the built-in city at (lat, lon), or "".

    A city with the same English name within 40 km wins; otherwise the nearest one within max_km
    (a tight limit, so a neighbouring town's name is never borrowed)."""
    import math

    def km(clat: float, clon: float) -> float:
        dlat = math.radians(clat - lat)
        dlon = math.radians(clon - lon) * math.cos(math.radians((clat + lat) / 2))
        return 6371.0 * math.hypot(dlat, dlon)

    want = english.strip().casefold()
    named = [(km(c[2], c[3]), c[4]) for c in _local_data()["cities"] if want and c[0].casefold() == want]
    named = [item for item in named if item[0] <= 40]
    if named:
        return min(named)[1]
    near = [(km(c[2], c[3]), c[4]) for c in _local_data()["cities"]]
    near = [item for item in near if item[0] <= max_km]
    return min(near)[1] if near else ""


def country_local_name(english: str) -> str:
    return _local_data()["countries"].get(english, "")


def city_label(english: str, lat: float, lon: float) -> str:
    """ "Ahmedabad (અમદાવાદ)" for a built-in city, or just the English name."""
    return bilingual(english, city_local_name(lat, lon, english))
