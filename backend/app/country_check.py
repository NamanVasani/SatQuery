"""Server-side country check for typed coordinates and boxes (bug: typed Karachi accepted with India chosen).

The browser already refuses a map click outside the module's country. Requests may also carry the
module's country code (ISO3, e.g. "IND"); the box centre must then lie inside that country's outline
(the geoBoundaries ADM1 shapes already shipped for the crop atlas). Unknown codes are not checked,
and a small margin keeps coastal and border places that the simplified outline cuts off.
"""

from __future__ import annotations

import json
from functools import lru_cache
from typing import ClassVar

from . import crop_atlas

MARGIN_DEGREES = 0.05  # about 5 km: simplified outlines trim coasts and borders a little
SEA_MARGIN_DEGREES = 0.25  # about 25 km: "open sea" only far from any coast or island in the outlines


def _inside_ring(lon: float, lat: float, ring: list) -> bool:
    inside = False
    j = len(ring) - 1
    for i in range(len(ring)):
        xi, yi = ring[i][0], ring[i][1]
        xj, yj = ring[j][0], ring[j][1]
        if (yi > lat) != (yj > lat) and lon < (xj - xi) * (lat - yi) / ((yj - yi) or 1e-12) + xi:
            inside = not inside
        j = i
    return inside


def _polygons(geometry: dict) -> list:
    if geometry.get("type") == "Polygon":
        return [geometry["coordinates"]]
    if geometry.get("type") == "MultiPolygon":
        return geometry["coordinates"]
    return []


@lru_cache(maxsize=64)
def _country(iso3: str) -> tuple[str, tuple] | None:
    try:
        shapes = json.loads(crop_atlas.geometry(iso3, "adm1"))
        name = crop_atlas.load()[1]["adm1"].get(iso3, {}).get("country", iso3)
    except (crop_atlas.AtlasError, OSError, ValueError):
        return None
    return name, tuple(poly for item in shapes for poly in _polygons(item.get("g") or {}))


def _point_inside(lon: float, lat: float, polygons: tuple) -> bool:
    return any(
        outer and _inside_ring(lon, lat, outer) and not any(_inside_ring(lon, lat, hole) for hole in holes)
        for outer, *holes in polygons
    )


TINY_ISLAND_DEGREES = 0.5  # an outline piece smaller than about 50 km (Majuro atoll is 40 km long)


def _tiny_island_near(polygons, west: float, south: float, east: float, north: float, margin: float) -> bool:
    """True when a small island of these outlines touches the box: test points can all miss an atoll
    that is a few hundred metres wide (Tuvalu, Maldives, Tokelau)."""
    for outer, *_ in polygons:
        xs, ys = [p[0] for p in outer], [p[1] for p in outer]
        if max(xs) - min(xs) > TINY_ISLAND_DEGREES or max(ys) - min(ys) > TINY_ISLAND_DEGREES:
            continue
        if any(
            west - margin <= x <= east + margin and south - margin <= y <= north + margin
            for x, y in zip(xs, ys)
        ):
            return True
    return False


def outside_message(
    country: str | None, west: float, south: float, east: float, north: float, sea_area: bool = False
) -> str:
    """ "" when the box centre is inside the country (or the country is unknown), else a plain message.

    sea_area: a question about ships or oil on the water. The box is then expected off the coast, so it is
    only refused when it lies on another country's land."""
    code = (country or "").strip().upper()
    if len(code) != 3 or not code.isalpha():
        return ""
    found = _country(code)
    if not found or not found[1]:
        return ""
    name, polygons = found
    lon, lat = (west + east) / 2, (south + north) / 2
    m = MARGIN_DEGREES
    if any(
        _point_inside(x, y, polygons)
        for x, y in ((lon, lat), (lon - m, lat), (lon + m, lat), (lon, lat - m), (lon, lat + m))
    ):
        return ""
    if _tiny_island_near(polygons, west, south, east, north, m):
        return ""
    if sea_area and _any_sea(west, south, east, north):
        return ""
    return f"That spot is outside {name}. Click a place inside {name}, or change the country on this page."


def check(
    country: str | None, west: float, south: float, east: float, north: float, sea_area: bool = False
) -> None:
    """Raise ValueError (a plain 422 from pydantic) when the box is outside the chosen country."""
    message = outside_message(country, west, south, east, north, sea_area)
    if message:
        raise ValueError(message)


OPEN_SEA_MESSAGE = (
    "This box is in the open sea, far from land. The satellites this tool uses do not take land pictures "
    "out here, so there is nothing to analyse. Move the box onto land or the coast."
)


@lru_cache(maxsize=1)
def _world() -> tuple:
    """Every country's simplified outline with its bounding box (loaded once, on the first sea check)."""
    world = []
    for path in sorted((crop_atlas.DATA_DIR / "geo").glob("*_adm1.json")):
        try:
            shapes = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        for item in shapes:
            for outer, *holes in _polygons(item.get("g") or {}):
                if not outer:
                    continue
                xs, ys = [p[0] for p in outer], [p[1] for p in outer]
                world.append(((min(xs), min(ys), max(xs), max(ys)), (outer, *holes)))
    return tuple(world)


def _land_at(px: float, py: float) -> bool:
    return any(
        x0 <= px <= x1 and y0 <= py <= y1 and _point_inside(px, py, (polygon,))
        for (x0, y0, x1, y1), polygon in _world()
    )


def _any_sea(west: float, south: float, east: float, north: float) -> bool:
    """True when at least one of 9 points of the box is not on any country's land."""
    xs, ys = (west, (west + east) / 2, east), (south, (south + north) / 2, north)
    return not all(_land_at(x, y) for x in xs for y in ys)


def on_land(west: float, south: float, east: float, north: float) -> bool:
    """True when any of 9 points of the box (centre, corners, edge middles) is on or near land.

    A wide margin (about 25 km) keeps coasts and small islands that the simplified outlines leave out.
    True when the outlines are missing, so the check can never block an analysis by mistake."""
    world = _world()
    if not world:
        return True
    m = SEA_MARGIN_DEGREES
    xs, ys = (west, (west + east) / 2, east), (south, (south + north) / 2, north)
    offsets = [(dx * m * f, dy * m * f) for f in (0.5, 1.0) for dx in (-1, 0, 1) for dy in (-1, 0, 1)]
    for x in xs:
        for y in ys:
            if any(_land_at(x + dx, y + dy) for dx, dy in offsets):
                return True
    near = [
        polygon
        for (x0, y0, x1, y1), polygon in world
        if x0 <= east + m and x1 >= west - m and y0 <= north + m and y1 >= south - m
    ]
    return _tiny_island_near(near, west, south, east, north, m)


def check_not_open_sea(west: float, south: float, east: float, north: float) -> None:
    """Raise ValueError (a plain 422) when the whole box is open sea."""
    if not on_land(west, south, east, north):
        raise ValueError(OPEN_SEA_MESSAGE)


from pydantic import BaseModel, Field, model_validator  # noqa: E402


SEA_QUESTIONS = ("ships", "dark_slick")


class CountryChecked(BaseModel):
    """Mixin for request bodies: an optional module country (ISO3) that the box must lie in."""

    country: str | None = Field(default=None, max_length=3)
    # Land-only tools refuse a box in the open sea with one plain message (bug: night lights and the
    # city report gave numbers or "try another year" for the middle of the Arabian Sea).
    land_only: ClassVar[bool] = False
    # True for the search and pictures of a sea question (ships, oil-like patches): the box may lie off the coast.
    sea_area: bool = False

    @model_validator(mode="after")
    def box_inside_country(self):
        box = getattr(self, "bbox", None)
        if isinstance(box, (list, tuple)) and len(box) == 4:
            west, south, east, north = box
        else:
            west, south, east, north = (getattr(self, k) for k in ("west", "south", "east", "north"))
        sea = self.sea_area or getattr(self, "question_id", None) in SEA_QUESTIONS
        check(self.country, west, south, east, north, sea and not self.land_only)
        if self.land_only:
            check_not_open_sea(west, south, east, north)
        return self
