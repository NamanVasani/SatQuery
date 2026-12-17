"""States / provinces of a country for the module maps: name + bounding box.

Reuses the geoBoundaries ADM1 outlines already shipped for the crop atlas (no new data files)."""

from __future__ import annotations

import json
from functools import lru_cache

from . import crop_atlas

# The offline outlines (geoBoundaries / Natural Earth) carry some old or transliterated admin-1 names.
# Show the names people use today. Keys: (ISO3 or "*" for any country, old name) -> current name.
NAME_FIXES: dict[tuple[str, str], str] = {
    # Any country (old spellings that are unambiguous worldwide)
    ("*", "Sind"): "Sindh",
    ("*", "NWFP"): "Khyber Pakhtunkhwa",
    ("*", "N.W.F.P."): "Khyber Pakhtunkhwa",
    ("*", "North-West Frontier"): "Khyber Pakhtunkhwa",
    ("*", "North-West Frontier Province"): "Khyber Pakhtunkhwa",
    ("*", "Orissa"): "Odisha",
    ("*", "Uttaranchal"): "Uttarakhand",
    ("*", "Pondicherry"): "Puducherry",
    # India (older Natural Earth / GADM spellings)
    ("IND", "Jammu & Kashmir"): "Jammu and Kashmir",
    ("IND", "Andaman & Nicobar"): "Andaman and Nicobar",
    ("IND", "NCT of Delhi"): "Delhi",
    # Pakistan
    ("PAK", "K.P."): "Khyber Pakhtunkhwa",
    ("PAK", "F.A.T.A."): "Khyber Pakhtunkhwa (former FATA)",
    ("PAK", "Northern Areas"): "Gilgit-Baltistan",
    ("PAK", "Baluchistan"): "Balochistan",
    ("PAK", "Azad Kashmir"): "Azad Jammu and Kashmir",
    ("PAK", "F.C.T."): "Islamabad Capital Territory",
    # Bangladesh (official English spellings since 2018)
    ("BGD", "Chittagong"): "Chattogram",
    ("BGD", "Barisal"): "Barishal",
    # Sri Lanka (romanised Sinhala names -> the English district names)
    ("LKA", "Trikuṇāmalaya"): "Trincomalee",
    ("LKA", "Mulativ"): "Mullaitivu",
    ("LKA", "Yāpanaya"): "Jaffna",
    ("LKA", "Kilinŏchchi"): "Kilinochchi",
    ("LKA", "Mannārama"): "Mannar",
    ("LKA", "Puttalama"): "Puttalam",
    ("LKA", "Kŏḷamba"): "Colombo",
    ("LKA", "Kaḷutara"): "Kalutara",
    ("LKA", "Gālla"): "Galle",
    ("LKA", "Mātara"): "Matara",
    ("LKA", "Hambantŏṭa"): "Hambantota",
    ("LKA", "Ampāra"): "Ampara",
    ("LKA", "Maḍakalapuva"): "Batticaloa",
    ("LKA", "Mŏṇarāgala"): "Monaragala",
    ("LKA", "Kægalla"): "Kegalle",
    ("LKA", "Mātale"): "Matale",
    ("LKA", "Pŏḷŏnnaruva"): "Polonnaruwa",
    ("LKA", "Kuruṇægala"): "Kurunegala",
    ("LKA", "Anurādhapura"): "Anuradhapura",
    ("LKA", "Nuvara Ĕliya"): "Nuwara Eliya",
    ("LKA", "Vavuniyāva"): "Vavuniya",
    ("LKA", "Mahanuvara"): "Kandy",
    # A few world examples
    ("UKR", "Kiev"): "Kyiv",
    ("UKR", "Kiev City"): "Kyiv City",
    ("UKR", "Odessa"): "Odesa",
    ("UKR", "L'viv"): "Lviv",
    ("KAZ", "South Kazakhstan"): "Turkistan",
    ("TUR", "Zinguldak"): "Zonguldak",
    ("TUR", "Kinkkale"): "Kırıkkale",
    ("TUR", "K. Maras"): "Kahramanmaraş",
    ("MEX", "Distrito Federal"): "Ciudad de México",
}


def fix_name(iso3: str, name: str) -> str:
    """Today's name for an admin-1 region (unchanged when no correction is known)."""
    name = (name or "").strip()
    return NAME_FIXES.get((iso3.upper(), name)) or NAME_FIXES.get(("*", name)) or name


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
    merged: dict[str, list[float]] = {}
    for region in entry["regions"]:
        region_id, name = region[0], fix_name(iso3, region[1])
        box = _bbox(shapes.get(region_id, {}))
        if not name or not box:
            continue
        # One entry per name (the data repeats a few names, and FATA merges into Khyber Pakhtunkhwa).
        old = merged.get(name)
        merged[name] = (
            box
            if old is None
            else [min(old[0], box[0]), min(old[1], box[1]), max(old[2], box[2]), max(old[3], box[3])]
        )
    out = [{"name": name, "bbox": box} for name, box in merged.items()]
    out.sort(key=lambda r: r["name"])
    return {"country": entry["country"], "regions": out}
