"""Correct the built-in city list (public/data/cities.geojson, from Natural Earth).

Natural Earth's admin-1 field is dated for several Nordic cities (old provinces/counties, and
Reykjavik was filed under "Suðurnes", the airport region, instead of the Capital Region). The app
shows that field as "at Reykjavík, Suðurnes, Iceland", so the wrong region reached the screen.
This script fixes the source list itself; it is idempotent (safe to run again).

Run from the repo root:  python backend/scripts/fix_city_list.py
"""

import json
import unicodedata
from pathlib import Path

PATH = Path(__file__).resolve().parents[2] / "public" / "data" / "cities.geojson"

# name -> corrected properties (current official regions, English first, local spelling in namealt).
CORRECTIONS = {
    "Reykjavík": {"adm1name": "Capital Region"},
    "København": {"name": "Copenhagen", "namealt": "København", "adm1name": "Capital Region of Denmark"},
    "Helsinki": {"adm1name": "Uusimaa"},
    "Vaasa": {"adm1name": "Ostrobothnia"},
    "Kristiansand": {"adm1name": "Agder"},
    "Trondheim": {"adm1name": "Trøndelag"},
    "Bergen": {"adm1name": "Vestland"},
}
# Big Nordic/Spanish cities missing from the small Natural Earth list (typed often, with accents).
ADDITIONS = [
    ("Gothenburg", "Göteborg", "Gothenburg", "Västra Götaland", "Sweden", "SWE", "SE", 57.7089, 11.9746),
    ("Aarhus", "Århus", "Aarhus", "Central Denmark Region", "Denmark", "DNK", "DK", 56.1629, 10.2039),
    ("Málaga", "Malaga", "Malaga", "Andalucía", "Spain", "ESP", "ES", 36.7213, -4.4214),
]


def main() -> None:
    data = json.loads(PATH.read_text(encoding="utf-8"))
    features = data["features"]
    for feature in features:
        fix = CORRECTIONS.get(feature["properties"]["name"])
        if fix:
            feature["properties"].update(fix)
        ascii_name = str(feature["properties"].get("nameascii") or "")
        if not ascii_name.isascii():  # e.g. "Utqiaġvik" listed as its own ASCII spelling
            plain = unicodedata.normalize("NFD", ascii_name).encode("ascii", "ignore").decode()
            feature["properties"]["nameascii"] = plain
    names = {f["properties"]["name"] for f in features}
    for name, alt, ascii_name, admin1, country, a3, a2, lat, lon in ADDITIONS:
        if name in names:
            continue
        features.append({
            "type": "Feature",
            "properties": {
                "scalerank": 4, "featurecla": "Populated place", "name": name, "namealt": alt,
                "nameascii": ascii_name, "adm1name": admin1, "adm0name": country, "sov0name": country,
                "adm0_a3": a3, "iso_a2": a2, "latitude": lat, "longitude": lon, "min_zoom": 5.1,
            },
            "bbox": [lon, lat, lon, lat],
            "geometry": {"type": "Point", "coordinates": [lon, lat]},
        })
    PATH.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


if __name__ == "__main__":
    main()
