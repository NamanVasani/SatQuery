"""Free worldwide place search through OpenStreetMap Nominatim, plus "lat, lon" input.

Nominatim's usage policy: an identifying User-Agent, at most one request per second,
and cache results. We send only the typed place name (no account, area or question).
"""

import asyncio
import re
import time
from collections import OrderedDict

import httpx
from fastapi import HTTPException

from .names import bilingual, city_local_name, english_from_tags, is_latin, transliterate

NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
USER_AGENT = "SatQuery/1.0"
MAX_SIDE_DEG = 2.0  # satellite processing limit per axis
MIN_SIDE_DEG = 0.05  # about 5 km, so a farm or a point still gets a useful box
CITY_SIDE_DEG = 0.4  # a city search gets a city-sized box (~40 km), not its whole district or emirate
CITY_KINDS = {
    "city",
    "town",
    "village",
    "suburb",
    "municipality",
    "hamlet",
    "neighbourhood",
    "quarter",
    "borough",
    "city district",
}
POINT_SIDE_DEG = 0.1  # box around a typed coordinate (about 11 km)
CACHE_SIZE = 512

_cache: "OrderedDict[str, list[dict]]" = OrderedDict()
_lock = asyncio.Lock()
_last_call = 0.0
_COORD = re.compile(r"^\s*(-?\d{1,2}(?:\.\d+)?)\s*[, ]\s*(-?\d{1,3}(?:\.\d+)?)\s*$")


def _box(
    lat: float,
    lon: float,
    south: float,
    north: float,
    west: float,
    east: float,
    max_side: float = MAX_SIDE_DEG,
) -> dict:
    """Clamp a box to max_side around its centre and keep it at least MIN_SIDE_DEG wide."""
    half_h = min(max(north - south, MIN_SIDE_DEG), max_side) / 2
    half_w = min(max(east - west, MIN_SIDE_DEG), max_side) / 2
    centre_lat = (south + north) / 2 if north - south <= max_side else lat
    centre_lon = (west + east) / 2 if east - west <= max_side else lon
    s, n = max(-90.0, centre_lat - half_h), min(90.0, centre_lat + half_h)
    w, e = max(-180.0, centre_lon - half_w), min(180.0, centre_lon + half_w)
    return {
        "bbox": [round(w, 5), round(s, 5), round(e, 5), round(n, 5)],
        "center": [round(lat, 5), round(lon, 5)],
        # Only the 2-degree processing limit counts as "trimmed"; a city's own smaller box is on purpose
        # (bug: "Dubai ... is larger than the 2° limit" for a 40 km city box).
        "trimmed": (north - south) > MAX_SIDE_DEG or (east - west) > MAX_SIDE_DEG,
    }


def parse_coordinates(text: str) -> dict | None:
    """Read "lat, lon" (decimal degrees). Returns a place dict, None if not coordinates; 422 if out of range."""
    match = _COORD.match(text)
    if not match:
        return None
    lat, lon = float(match.group(1)), float(match.group(2))
    if not -90 <= lat <= 90 or not -180 <= lon <= 180:
        raise HTTPException(
            422, "Coordinates must be latitude -90 to 90 and longitude -180 to 180, e.g. 23.03, 72.58."
        )
    half = POINT_SIDE_DEG / 2
    place = _box(lat, lon, lat - half, lat + half, lon - half, lon + half)
    return {"label": f"{lat:.4f}, {lon:.4f}", "kind": "coordinates", **place}


ADDRESS_PARTS = ("city", "town", "village", "county", "state_district", "state", "region", "country")


def english_name(item: dict) -> str:
    """The place's own name in English: name:en, then int_name, then the (Latin) name, then a transliteration."""
    names = item.get("namedetails") or {}
    found = english_from_tags(names)
    if found:
        return found
    value = str(item.get("name") or "").strip()
    return value if is_latin(value) else transliterate(value)


# Official language of each Indian state; OpenStreetMap's plain "name" there is usually English.
INDIA_STATE_LANGUAGE = {
    "Gujarat": "gu", "Maharashtra": "mr", "Tamil Nadu": "ta", "Puducherry": "ta", "Karnataka": "kn",
    "Kerala": "ml", "Andhra Pradesh": "te", "Telangana": "te", "West Bengal": "bn", "Odisha": "or",
    "Punjab": "pa", "Assam": "as", "Jammu and Kashmir": "ur", "Goa": "kok",
}  # fmt: skip


def local_name(item: dict) -> str:
    """The place's name as written locally (may be Arabic, Urdu, Gujarati, Cyrillic, Chinese...).

    Where OpenStreetMap's own name is already English (most of India), the state's language tag
    (name:gu, name:hi...) or the built-in GeoNames city name is used instead."""
    names = item.get("namedetails") or {}
    value = str(names.get("name") or item.get("name") or "").strip()
    if not value or not is_latin(value):
        return value
    address = item.get("address") or {}
    if str(address.get("country_code") or "").lower() == "in":
        lang = INDIA_STATE_LANGUAGE.get(str(address.get("state") or ""), "hi")
        for key in (f"name:{lang}", "name:hi"):
            other = str(names.get(key) or "").strip()
            if other and not is_latin(other):
                return other
    try:
        found = city_local_name(float(item["lat"]), float(item["lon"]), english_name(item), max_km=0)
    except (KeyError, TypeError, ValueError):
        found = ""
    return found or value


def english_label(item: dict) -> str:
    """Readable label, English first: "Karachi (کراچی), Sindh, Pakistan".

    Nominatim is asked for English (accept-language=en), but parts without an English name in
    OpenStreetMap still come back in the local script. The place name keeps its local spelling in
    brackets; other parts use English, or a transliteration with the local spelling when none exists.
    """
    first = bilingual(english_name(item), local_name(item))
    display = [part.strip() for part in str(item.get("display_name", "")).split(",") if part.strip()]
    if display and all(is_latin(part) for part in display):
        return ", ".join([first or display[0], *display[1:]])
    parts = [first]
    seen = {english_name(item).casefold(), local_name(item).casefold()}
    address = item.get("address") or {}
    for key in ADDRESS_PARTS:
        value = str(address.get(key) or "").strip()
        if not value or value.casefold() in seen:
            continue
        shown = value if is_latin(value) else bilingual("", value)
        english = shown.split(" (")[0].casefold()
        if shown and english not in seen:
            parts.append(shown)
            seen.add(english)
    label = ", ".join(part for part in parts if part)
    return label or ", ".join(bilingual("", part) for part in display) or "Unnamed place"


def _parse(items: list) -> list[dict]:
    places = []
    for item in items[:5]:
        try:
            lat, lon = float(item["lat"]), float(item["lon"])
            south, north, west, east = (float(v) for v in item["boundingbox"])
        except (KeyError, TypeError, ValueError):
            continue
        kind = str(item.get("addresstype") or item.get("type") or "place").replace("_", " ")
        # A city (or an emirate named after its city, like Dubai) gets a city-sized box around its centre.
        city_like = kind in CITY_KINDS or bool(city_local_name(lat, lon, english_name(item), max_km=0))
        places.append(
            {
                "label": english_label(item)[:200],
                "kind": kind,
                **_box(lat, lon, south, north, west, east, CITY_SIDE_DEG if city_like else MAX_SIDE_DEG),
            }
        )
    return places


async def search_place(query: str, transport: httpx.AsyncBaseTransport | None = None) -> list[dict]:
    """Return up to five matches for a place name (cached; at most one Nominatim call per second)."""
    global _last_call
    text = " ".join(query.split())
    if len(text) < 2 or len(text) > 200:
        raise HTTPException(
            422, "Type a place name of 2 to 200 characters, or coordinates like 23.03, 72.58."
        )
    point = parse_coordinates(text)
    if point:
        return [point]
    key = text.casefold()
    if key in _cache:
        _cache.move_to_end(key)
        return _cache[key]
    async with _lock:  # one request at a time, spaced a second apart
        if key in _cache:
            return _cache[key]
        wait = 1.0 - (time.monotonic() - _last_call)
        if wait > 0:
            await asyncio.sleep(wait)
        try:
            async with httpx.AsyncClient(
                timeout=10, headers={"User-Agent": USER_AGENT}, transport=transport
            ) as client:
                response = await client.get(
                    NOMINATIM_URL,
                    params={
                        "q": text,
                        "format": "jsonv2",
                        "limit": 5,
                        "accept-language": "en",
                        "namedetails": 1,
                        "addressdetails": 1,
                    },
                )
        except httpx.HTTPError as exc:
            raise HTTPException(
                502, "The world place search (OpenStreetMap) is not answering. Try again soon."
            ) from exc
        finally:
            _last_call = time.monotonic()
        if response.status_code == 429:
            raise HTTPException(429, "The world place search is busy. Wait a few seconds and try again.")
        if response.is_error:
            raise HTTPException(
                502, "The world place search (OpenStreetMap) is not answering. Try again soon."
            )
        try:
            places = _parse(response.json())
        except ValueError as exc:
            raise HTTPException(502, "The world place search sent an unexpected reply.") from exc
        _cache[key] = places
        while len(_cache) > CACHE_SIZE:
            _cache.popitem(last=False)
        return places


NOMINATIM_REVERSE_URL = "https://nominatim.openstreetmap.org/reverse"


async def name_coordinates(place: dict, transport: httpx.AsyncBaseTransport | None = None) -> dict:
    """Give a typed "lat, lon" box a real place name ("Maasvlakte, Rotterdam, South Holland, Netherlands").

    Only the typed coordinates are sent (the same text the person typed). Open sea, or any failure,
    keeps the plain coordinates label, so a search never fails because of this lookup."""
    global _last_call
    lat, lon = place["center"]
    key = f"reverse:{lat:.3f},{lon:.3f}"
    if key in _cache:
        cached = _cache[key]
        return {**place, **cached[0]} if cached else place
    async with _lock:
        wait = 1.0 - (time.monotonic() - _last_call)
        if wait > 0:
            await asyncio.sleep(wait)
        try:
            async with httpx.AsyncClient(
                timeout=6, headers={"User-Agent": USER_AGENT}, transport=transport
            ) as client:
                response = await client.get(
                    NOMINATIM_REVERSE_URL,
                    params={
                        "lat": lat,
                        "lon": lon,
                        "zoom": 10,
                        "format": "jsonv2",
                        "accept-language": "en",
                        "namedetails": 1,
                        "addressdetails": 1,
                    },
                )
            item = response.json() if response.status_code == 200 else {}
        except (httpx.HTTPError, ValueError):
            return place
        finally:
            _last_call = time.monotonic()
    named = []
    if isinstance(item, dict) and item.get("name") and not item.get("error"):
        named = [{"label": english_label(item)[:200], "coordinates": place["label"]}]
    _cache[key] = named
    return {**place, **named[0]} if named else place
