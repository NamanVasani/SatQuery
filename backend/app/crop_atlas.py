"""Where is a crop grown now, and where could it grow? (pre-computed, offline data)

Data files live in app/crop_atlas_data and are built by scripts/build_crop_atlas.py.
No network calls and no satellite quota: everything is a lookup in small JSON files.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent / "crop_atlas_data"

SOURCES = {
    "grown_now": {
        "name": "CROPGRIDS v1.08 harvested area (Tang et al., Scientific Data 2024)",
        "year": "about 2020",
        "licence": "CC BY 4.0",
        "url": "https://doi.org/10.6084/m9.figshare.22491997",
    },
    "suitable": {
        "name": "FAO / IIASA GAEZ v4 crop suitability index (rain-fed, high input, climate 1981-2010)",
        "year": "1981-2010 climate",
        "licence": "CC BY-NC-SA 3.0 IGO (non-commercial use only)",
        "url": "https://gaez.fao.org",
    },
    "production": {
        "name": "FAO / IIASA GAEZ v4 actual production (based on MapSPAM 2010)",
        "year": "2010",
        "licence": "CC BY-NC-SA 3.0 IGO (non-commercial use only)",
        "url": "https://gaez.fao.org",
    },
    "boundaries": {
        "name": "India states & districts: geoBoundaries (DataMeet CC BY 2.5 IN; LGD-based districts ODbL 1.0). "
        "Other countries: Natural Earth admin-1 (public domain)",
        "year": "2021 (India districts), Natural Earth v5",
        "licence": "CC BY 2.5 IN / ODbL 1.0 / public domain",
        "url": "https://www.geoboundaries.org",
    },
}

CAVEATS = [
    "Grown-now areas come from a global crop map for about 2020, matched to official FAO and national totals. "
    "District numbers are estimates spread from state statistics, not field counts.",
    "Suitable means the climate, soil and slope suit the crop without irrigation (GAEZ model). "
    "Irrigated crops such as rice and sugarcane can also be grown in places marked not suitable.",
    "Village-level data is not available from free global sources, so the smallest unit is the district (India) "
    "or the state / province (other countries).",
    "Production numbers are from 2010 and only exist for some crops; area numbers are from about 2020.",
    "Boundaries are simplified for a fast map and are not an authoritative or legal depiction of borders.",
]

# A region is "grown now" when it has a real amount of the crop.
MIN_GROWN_HA = 1000
MIN_SHARE_STATE = 0.01  # share of the country's total area of this crop
MIN_SHARE_DISTRICT = 0.002
MIN_DENSITY = 0.01  # crop area / land area
MIN_SUITABLE_SHARE = 0.15  # share of land rated moderately suitable or better
MIN_SUITABLE_LAND_KM2 = 300  # skip tiny city territories (e.g. Chandigarh) in the "could grow" list


class AtlasError(ValueError):
    pass


@lru_cache(maxsize=1)
def load():
    crops = json.loads((DATA_DIR / "crops.json").read_text())
    regions = json.loads((DATA_DIR / "regions.json").read_text())
    stats = json.loads((DATA_DIR / "stats.json").read_text())
    return {c["key"]: c for c in crops}, regions, stats


def crop_list():
    crops, _, _ = load()
    return list(crops.values())


def country_list():
    _, regions, _ = load()
    items = [{"iso3": iso, "name": v["country"], "districts": iso == "IND"} for iso, v in regions["adm1"].items()]
    return sorted(items, key=lambda c: (c["iso3"] != "IND", c["name"]))


@lru_cache(maxsize=300)
def geometry(iso3: str, level: str) -> str:
    """Simplified boundary shapes as a JSON string (served as-is)."""
    if level not in {"adm1", "adm2"} or (level == "adm2" and iso3 != "IND"):
        raise AtlasError("Districts are available for India only.")
    if not iso3.isalpha() or len(iso3) != 3:
        raise AtlasError("Unknown country code.")
    path = DATA_DIR / "geo" / f"{iso3.upper()}_{level}.json"
    if not path.exists():
        raise AtlasError("Unknown country code.")
    return path.read_text()


def _classify(rows, total_ha, has_suit, min_share):
    out = []
    for r in rows:
        land = max(r["land_km2"], 1)
        r["density"] = r["area_ha"] / 100 / land
        r["share"] = r["area_ha"] / total_ha if total_ha else 0.0
        r["suitable_share"] = None if r["suit_km2"] is None else min(r["suit_km2"] / land, 1.0)
        grown = r["area_ha"] >= MIN_GROWN_HA and (r["share"] >= min_share or r["density"] >= MIN_DENSITY)
        if grown:
            r["status"] = "grown"
        elif has_suit and land >= MIN_SUITABLE_LAND_KM2 and (r["suitable_share"] or 0) >= MIN_SUITABLE_SHARE:
            r["status"] = "suitable"
        else:
            r["status"] = "little"
        out.append(r)
    return out


def _round_row(r):
    return {
        **r,
        "density": round(r["density"], 4),
        "share": round(r["share"], 4),
        "suitable_share": None if r["suitable_share"] is None else round(r["suitable_share"], 3),
    }


def _names(rows, n=5):
    names = [r["name"] for r in rows[:n]]
    if len(names) <= 1:
        return "".join(names)
    return ", ".join(names[:-1]) + " and " + names[-1]


def analyse(crop: str, iso3: str) -> dict:
    crops, regions, stats = load()
    if crop not in crops:
        raise AtlasError("Unknown crop. Pick one from the list.")
    iso3 = iso3.upper()
    if iso3 not in regions["adm1"]:
        raise AtlasError("Unknown country. Pick one from the list.")
    meta = crops[crop]
    country = regions["adm1"][iso3]
    s1 = stats["adm1"][crop]
    states = []
    for rid, name, lat, lon, land in country["regions"]:
        a, su, p = s1.get(str(rid), [0, 0 if meta["has_suitability"] else None, 0 if meta["has_production"] else None])
        states.append({"id": rid, "name": name, "lat": lat, "lon": lon, "land_km2": land,
                       "area_ha": a, "suit_km2": su, "production_t": p})
    total_ha = sum(r["area_ha"] for r in states)
    states = _classify(states, total_ha, meta["has_suitability"], MIN_SHARE_STATE)
    states.sort(key=lambda r: (-r["area_ha"], r["name"]))

    districts = []
    if iso3 == "IND":
        s2 = stats["ind_adm2"][crop]
        for rid, name, state, lat, lon, land in regions["ind_adm2"]:
            a, su, p = s2.get(str(rid), [0, 0 if meta["has_suitability"] else None, None])
            districts.append({"id": rid, "name": name, "state": state, "lat": lat, "lon": lon, "land_km2": land,
                              "area_ha": a, "suit_km2": su, "production_t": None})
        d_total = sum(r["area_ha"] for r in districts)
        districts = _classify(districts, d_total, meta["has_suitability"], MIN_SHARE_DISTRICT)
        districts.sort(key=lambda r: (-r["area_ha"], r["name"]))

    grown = [r for r in states if r["status"] == "grown"]
    suitable = sorted((r for r in states if r["status"] == "suitable"), key=lambda r: -(r["suit_km2"] or 0))
    label = meta["label"]
    unit = "states" if iso3 == "IND" else "states / provinces"
    if not grown:
        summary = f"{label} is hardly grown in {country['country']} according to the data."
    else:
        summary = f"{label} is mainly grown in {_names(grown)}."
        if len(grown) > 5:
            summary += f" It is grown in {len(grown)} {unit} in total."
    if meta["has_suitability"]:
        if suitable:
            summary += f" It could also suit parts of {_names(suitable, 4)}, where little is grown today."
        else:
            summary += " No other large area is rated suitable without irrigation."
    else:
        summary += " (No free suitability data for this crop, so only where it is grown now is shown.)"

    return {
        "crop": meta,
        "country": {"iso3": iso3, "name": country["country"], "has_districts": iso3 == "IND"},
        "summary": summary,
        "total_area_ha": round(total_ha),
        "states": [_round_row(r) for r in states],
        "districts": [_round_row(r) for r in districts],
        "counts": {
            "states_grown": len(grown),
            "states_suitable": len(suitable),
            "districts_grown": sum(r["status"] == "grown" for r in districts),
            "districts_suitable": sum(r["status"] == "suitable" for r in districts),
        },
        "sources": SOURCES,
        "caveats": CAVEATS,
    }
