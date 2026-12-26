"""Give the smallest countries their detailed outline in public/data/countries.geojson.

The built-in outlines are coarse, so many islands of Kiribati, the Seychelles, the Marshall Islands or
Micronesia were missing and could not be clicked. For countries under 6,000 km2 this takes the Natural
Earth 1:10m outline (public domain) whenever it has more points. Usage:

    python3 -I scripts/build_small_country_outlines.py ne_10m_admin_0_countries.geojson
"""

import json
import math
import sys
from pathlib import Path

TARGET = Path(__file__).resolve().parent.parent / "public/data/countries.geojson"
MAX_KM2 = 6000


def polygons(geometry):
    return [geometry["coordinates"]] if geometry["type"] == "Polygon" else geometry["coordinates"]


def points(geometry):
    return sum(len(ring) for polygon in polygons(geometry) for ring in polygon)


def area_km2(geometry):
    total = 0.0
    for outer, *_ in polygons(geometry):
        lat = sum(p[1] for p in outer) / len(outer)
        cross = sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(outer, outer[1:]))
        total += abs(cross) / 2 * 111.32 * 110.57 * math.cos(math.radians(lat))
    return total


def rounded(value):
    return round(value, 5) if isinstance(value, (int, float)) else [rounded(item) for item in value]


detailed = {f["properties"]["ADM0_A3"]: f["geometry"] for f in json.loads(Path(sys.argv[1]).read_text())["features"]}
world = json.loads(TARGET.read_text())
changed = []
for feature in world["features"]:
    code = feature["properties"]["ADM0_A3"]
    better = detailed.get(code)
    if better and area_km2(better) < MAX_KM2 and points(better) > points(feature["geometry"]):
        feature["geometry"] = {"type": better["type"], "coordinates": rounded(better["coordinates"])}
        changed.append(code)
TARGET.write_text(json.dumps(world, ensure_ascii=False, separators=(",", ":")))
print(len(changed), "outlines updated:", " ".join(changed))
