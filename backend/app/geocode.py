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

NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
USER_AGENT = "SatQuery/1.0"
MAX_SIDE_DEG = 2.0  # satellite processing limit per axis
MIN_SIDE_DEG = 0.05  # about 5 km, so a farm or a point still gets a useful box
POINT_SIDE_DEG = 0.1  # box around a typed coordinate (about 11 km)
CACHE_SIZE = 512

_cache: "OrderedDict[str, list[dict]]" = OrderedDict()
_lock = asyncio.Lock()
_last_call = 0.0
_COORD = re.compile(r"^\s*(-?\d{1,2}(?:\.\d+)?)\s*[, ]\s*(-?\d{1,3}(?:\.\d+)?)\s*$")


def _box(lat: float, lon: float, south: float, north: float, west: float, east: float) -> dict:
    """Clamp a box to the processing limit around its centre and keep it at least MIN_SIDE_DEG wide."""
    half_h = min(max(north - south, MIN_SIDE_DEG), MAX_SIDE_DEG) / 2
    half_w = min(max(east - west, MIN_SIDE_DEG), MAX_SIDE_DEG) / 2
    centre_lat = (south + north) / 2 if north - south <= MAX_SIDE_DEG else lat
    centre_lon = (west + east) / 2 if east - west <= MAX_SIDE_DEG else lon
    s, n = max(-90.0, centre_lat - half_h), min(90.0, centre_lat + half_h)
    w, e = max(-180.0, centre_lon - half_w), min(180.0, centre_lon + half_w)
    return {
        "bbox": [round(w, 5), round(s, 5), round(e, 5), round(n, 5)],
        "center": [round(lat, 5), round(lon, 5)],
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


_NON_LATIN = re.compile(r"[^\u0000-\u024f\u1e00-\u1eff\u2000-\u206f]")
ADDRESS_PARTS = ("city", "town", "village", "county", "state_district", "state", "region", "country")


def is_latin(text: str) -> bool:
    """True when text uses Latin letters only (English names, with accents allowed)."""
    return not _NON_LATIN.search(text)


def english_name(item: dict) -> str:
    """The place's own name in English: name:en, then int_name, then the (Latin) name."""
    names = item.get("namedetails") or {}
    for key in ("name:en", "int_name", "name"):
        value = str(names.get(key) or "").strip()
        if value and is_latin(value):
            return value
    value = str(item.get("name") or "").strip()
    return value if is_latin(value) else ""


def english_label(item: dict) -> str:
    """Readable English label: the place name plus its state/country, dropping any non-Latin parts.

    Nominatim is asked for English (accept-language=en), but parts without an English name in
    OpenStreetMap still come back in the local script (Urdu, Arabic, Persian, Bengali…).
    """
    display = [part.strip() for part in str(item.get("display_name", "")).split(",") if part.strip()]
    if all(is_latin(part) for part in display):
        return ", ".join(display)
    parts = [english_name(item)]
    address = item.get("address") or {}
    for key in ADDRESS_PARTS:
        value = str(address.get(key) or "").strip()
        if value and is_latin(value) and value not in parts:
            parts.append(value)
    label = ", ".join(part for part in parts if part)
    return label or ", ".join(part for part in display if is_latin(part)) or "Unnamed place"


def _parse(items: list) -> list[dict]:
    places = []
    for item in items[:5]:
        try:
            lat, lon = float(item["lat"]), float(item["lon"])
            south, north, west, east = (float(v) for v in item["boundingbox"])
        except (KeyError, TypeError, ValueError):
            continue
        kind = str(item.get("addresstype") or item.get("type") or "place").replace("_", " ")
        places.append(
            {
                "label": english_label(item)[:200],
                "kind": kind,
                **_box(lat, lon, south, north, west, east),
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
