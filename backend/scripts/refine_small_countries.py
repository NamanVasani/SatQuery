"""Give small countries a detailed border in public/data/countries.geojson.

The country file is Natural Earth 1:50m. That is fine for big countries, but a small country such as
Singapore is drawn with only a handful of points (it looks like a hexagon). This script takes the
Natural Earth 1:10m outline for countries whose box is smaller than SMALL_SPAN degrees, simplifies it
lightly (Douglas-Peucker, TOLERANCE degrees, about 100 m) and puts it in place of the 1:50m outline.
Big countries are left exactly as they are. Names and other properties are kept. Re-running is safe.

Download the 1:10m file first (public domain):
https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/ne_10m_admin_0_countries.geojson

Usage: python backend/scripts/refine_small_countries.py <path to ne_10m_admin_0_countries.geojson>
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
COUNTRIES = ROOT / "public" / "data" / "countries.geojson"
SMALL_SPAN = 3.0  # degrees: countries whose box is smaller than this on both sides get the detailed outline
TOLERANCE = 0.001  # degrees (about 100 m)


def _dist(p, a, b):
    (x, y), (x1, y1), (x2, y2) = p, a, b
    dx, dy = x2 - x1, y2 - y1
    if dx == dy == 0:
        return ((x - x1) ** 2 + (y - y1) ** 2) ** 0.5
    t = max(0.0, min(1.0, ((x - x1) * dx + (y - y1) * dy) / (dx * dx + dy * dy)))
    return ((x - x1 - t * dx) ** 2 + (y - y1 - t * dy) ** 2) ** 0.5


def simplify(points, tol):
    if len(points) < 5:
        return points
    keep = [False] * len(points)
    keep[0] = keep[-1] = True
    stack = [(0, len(points) - 1)]
    while stack:
        i, j = stack.pop()
        best, index = 0.0, -1
        for k in range(i + 1, j):
            d = _dist(points[k], points[i], points[j])
            if d > best:
                best, index = d, k
        if best > tol:
            keep[index] = True
            stack += [(i, index), (index, j)]
    out = [p for p, k in zip(points, keep) if k]
    # A ring needs at least 4 points (3 corners + closing point); keep the original if it collapsed.
    return out if len(out) >= 4 else points


def rings(geometry):
    return [geometry["coordinates"]] if geometry["type"] == "Polygon" else geometry["coordinates"]


def bbox(geometry):
    xs = [p[0] for poly in rings(geometry) for p in poly[0]]
    ys = [p[1] for poly in rings(geometry) for p in poly[0]]
    return min(xs), min(ys), max(xs), max(ys)


def refined(geometry):
    polys = []
    for poly in rings(geometry):
        out = [[[round(x, 5), round(y, 5)] for x, y in simplify(ring, TOLERANCE)] for ring in poly]
        if len(out[0]) >= 4:
            polys.append(out)
    if not polys:
        return None
    return {"type": "Polygon", "coordinates": polys[0]} if len(polys) == 1 else {"type": "MultiPolygon", "coordinates": polys}


def main(detailed_path: str) -> None:
    detailed = json.loads(Path(detailed_path).read_text(encoding="utf-8"))
    by_code = {}
    for feature in detailed["features"]:
        props = feature["properties"]
        for key in ("ADM0_A3", "ISO_A3", "SOV_A3"):
            code = props.get(key)
            if code and code != "-99" and feature.get("geometry"):
                by_code.setdefault(code, feature["geometry"])
    countries = json.loads(COUNTRIES.read_text(encoding="utf-8"))
    changed = []
    for feature in countries["features"]:
        geometry = feature.get("geometry")
        if not geometry:
            continue
        west, south, east, north = bbox(geometry)
        if east - west >= SMALL_SPAN or north - south >= SMALL_SPAN:
            continue
        source = by_code.get(feature["properties"].get("ADM0_A3"))
        if not source:
            continue
        sw, ss, se, sn = bbox(source)
        # Same place only (guards against a code that means something else in the other file).
        if abs((sw + se) / 2 - (west + east) / 2) > 2 or abs((ss + sn) / 2 - (south + north) / 2) > 2:
            continue
        new = refined(source)
        if new:
            feature["geometry"] = new
            if "bbox" in feature:
                feature["bbox"] = [round(v, 6) for v in bbox(new)]
            changed.append(feature["properties"].get("NAME"))
    COUNTRIES.write_text(json.dumps(countries, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"Detailed outline for {len(changed)} small countries: {', '.join(sorted(map(str, changed)))}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
