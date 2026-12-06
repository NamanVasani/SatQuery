"""Read-only, coverage-aware local OpenStreetMap extract cache.

The API never downloads large extracts. Setup records the upstream date and
hash; a cache miss outside the installed polygon falls back to online providers.
"""

import json
import math
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from fastapi import HTTPException
from .models import InfrastructureFeaturesRequest

MAP_INDEX_PATH = Path(__file__).resolve().parents[1] / "data/osm/streets.sqlite"
APPLICATION_ID = 0x53514F53


def parse_poly(text):
    """Parse an Osmosis .poly boundary file into polygon rings."""
    rings = []
    points = None
    hole = False
    for raw in text.splitlines()[1:]:
        line = raw.strip()
        if not line:
            continue
        if line == "END":
            if points:
                rings.append({"hole": hole, "points": points})
                points = None
            continue
        if points is None:
            points = []
            hole = line.startswith("!")
            continue
        lon, lat = map(float, line.split())
        if not (math.isfinite(lon) and math.isfinite(lat) and -180 <= lon <= 180 and -90 <= lat <= 90):
            raise ValueError("Invalid coverage polygon")
        points.append([lon, lat])
    if not rings or any(len(r["points"]) < 3 for r in rings):
        raise ValueError("Missing coverage polygon")
    return rings


def _inside(point, ring):
    x, y = point
    inside = False
    for a, b in zip(ring, ring[1:] + ring[:1]):
        if (a[1] > y) != (b[1] > y) and x < (b[0] - a[0]) * (y - a[1]) / (b[1] - a[1]) + a[0]:
            inside = not inside
    return inside


def covers_bbox(rings, bbox):
    """Check whether a boundary fully contains a bounding box."""
    west, south, east, north = bbox
    corners = [(west, south), (west, north), (east, south), (east, north)]
    if not all(
        any(_inside(c, r["points"]) for r in rings if not r["hole"])
        and not any(_inside(c, r["points"]) for r in rings if r["hole"])
        for c in corners
    ):
        return False
    # Be conservative at concave edges/holes, including narrow gaps whose
    # boundary can cross a rectangle with all four corners inside the region.
    for ring in rings:
        for a, b in zip(ring["points"], ring["points"][1:] + ring["points"][:1]):
            if (
                max(a[0], b[0]) >= west
                and min(a[0], b[0]) <= east
                and max(a[1], b[1]) >= south
                and min(a[1], b[1]) <= north
            ):
                return False
    return True


def _intersects(element, bbox):
    west, south, east, north = bbox
    if element["type"] == "node":
        return west <= element["lon"] <= east and south <= element["lat"] <= north
    if element["type"] == "relation":
        return True  # complex geometry is intentionally represented by its centre
    points = [[p["lon"], p["lat"]] for p in element.get("geometry", [])]
    if any(west <= x <= east and south <= y <= north for x, y in points):
        return True
    for a, b in zip(points, points[1:]):
        dx = b[0] - a[0]
        dy = b[1] - a[1]
        low, high = 0.0, 1.0
        for p, q in [(-dx, a[0] - west), (dx, east - a[0]), (-dy, a[1] - south), (dy, north - a[1])]:
            if p == 0:
                if q < 0:
                    break
            elif p < 0:
                low = max(low, q / p)
            else:
                high = min(high, q / p)
            if low > high:
                break
        else:
            return True
    tags = element.get("tags", {})
    area = tags.get("building") not in (None, "no") or any(
        k in tags for k in ("shop", "amenity", "healthcare")
    )
    return bool(
        area
        and len(points) > 3
        and points[0] == points[-1]
        and _inside(((west + east) / 2, (south + north) / 2), points)
    )


def local_elements(request: InfrastructureFeaturesRequest):
    """Read map elements for a bbox from the local OSM extract, if it covers the area."""
    path = MAP_INDEX_PATH
    if not path.is_file():
        return None
    try:
        with sqlite3.connect(path.resolve().as_uri() + "?mode=ro&immutable=1", uri=True, timeout=2) as db:
            if db.execute("pragma application_id").fetchone()[0] != APPLICATION_ID:
                raise ValueError("Wrong map cache format")
            metadata = {key: json.loads(value) for key, value in db.execute("select key,value from metadata")}
            if metadata.get("format_version") != 1:
                raise ValueError("Unsupported map cache version")
            digest = metadata["source_sha256"]
            if (
                not isinstance(digest, str)
                or len(digest) != 64
                or any(c not in "0123456789abcdef" for c in digest)
            ):
                raise ValueError("Missing source hash")
            if (
                not isinstance(metadata["name"], str)
                or not metadata["name"]
                or not metadata["source_url"].startswith("https://download.geofabrik.de/")
            ):
                raise ValueError("Invalid map source")
            stamp = datetime.fromisoformat(metadata["source_updated_at"].replace("Z", "+00:00"))
            if stamp.tzinfo is None or stamp > datetime.now(timezone.utc):
                raise ValueError("Invalid map source time")
            if not covers_bbox(metadata["coverage"], request.bbox):
                return None
            rows = db.execute(
                "select elements.payload from feature_bounds join elements on feature_bounds.id=elements.id where max_lon>=? and min_lon<=? and max_lat>=? and min_lat<=? order by elements.id limit 10001",
                (request.west, request.east, request.south, request.north),
            )
            elements = []
            size = 0
            truncated = False
            for scanned, (raw,) in enumerate(rows, 1):
                size += len(raw)
                if size > 32 * 1024 * 1024 or scanned > 10000:
                    truncated = True
                    break
                element = json.loads(raw)
                if not _intersects(element, request.bbox):
                    continue
                elements.append(element)
                if len(elements) > 5000:
                    truncated = True
                    break
            payload = {
                "osm3s": {"timestamp_osm_base": metadata["source_updated_at"]},
                "elements": elements,
                "truncated": truncated,
            }
            return payload, metadata
    except (sqlite3.Error, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise HTTPException(
            503,
            "The installed local map index is invalid. Rebuild it with scripts/setup_maps.py; existing data are preserved.",
        ) from exc
