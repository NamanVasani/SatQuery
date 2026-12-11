"""States / provinces of a country for the module maps: name + bounding box.

Reuses the geoBoundaries ADM1 outlines already shipped for the crop atlas (no new data files)."""

from __future__ import annotations

import json
from functools import lru_cache

from . import crop_atlas


def _bbox(geometry: dict) -> list[float] | None:
    xs: list[float] = []
    ys: list[float] = []

    def visit(value):
        if isinstance(value, list) and value and isinstance(value[0], (int, float)):
            xs.append(float(value[0]))
            ys.append(float(value[1]))
        elif isinstance(value, list):
            for item in value:
                visit(item)

    visit((geometry or {}).get("coordinates"))
    if not xs:
        return None
    return [round(min(xs), 4), round(min(ys), 4), round(max(xs), 4), round(max(ys), 4)]


@lru_cache(maxsize=300)
def regions(iso3: str) -> dict:
    """{"country": name, "regions": [{"name", "bbox"}]} sorted by name; AtlasError if unknown."""
    iso3 = iso3.upper()
    _, data, _ = crop_atlas.load()
    entry = data["adm1"].get(iso3)
    if entry is None:
        raise crop_atlas.AtlasError("Unknown country code.")
    shapes = {item["id"]: item["g"] for item in json.loads(crop_atlas.geometry(iso3, "adm1"))}
    out = []
    for region in entry["regions"]:
        region_id, name = region[0], region[1]
        box = _bbox(shapes.get(region_id, {}))
        if name and box:
            out.append({"name": name, "bbox": box})
    out.sort(key=lambda r: r["name"])
    return {"country": entry["country"], "regions": out}
