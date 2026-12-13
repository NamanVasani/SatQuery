"""Where is a crop grown now, and where could it grow? (pre-computed, offline data)

Data files live in app/crop_atlas_data and are built by scripts/build_crop_atlas.py.
No network calls and no satellite quota: everything is a lookup in small JSON files.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

import numpy as np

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
    "trend": {
        "name": "FAOSTAT Crops and livestock products: national area harvested and production per year",
        "year": "2000-2024",
        "licence": "CC BY 4.0",
        "url": "https://www.fao.org/faostat/en/#data/QCL",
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
    "The yearly trend is for the whole country (FAOSTAT). Free yearly numbers per state or district are not "
    "available as open data, so state and district comparisons use the about-2020 map only.",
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


# ---------------------------------------------------------------- fine (5.5 km) India picture

FINE_SOURCE = (
    "CROPGRIDS v1.08 harvested area on its native 0.05° grid (about 5.5 km squares), about 2020 "
    "(Tang et al., Scientific Data 2024, CC BY 4.0). State lines: geoBoundaries / DataMeet."
)
# Legend stops: hectares of the crop per km² of ground (100 = every hectare is this crop).
FINE_STOPS = [
    (0.1, (255, 247, 188)),
    (1, (254, 217, 118)),
    (5, (161, 217, 155)),
    (15, (65, 171, 93)),
    (30, (0, 109, 44)),
    (60, (0, 60, 30)),
]
FULL_HD = 1920


@lru_cache(maxsize=1)
def _fine():
    path = DATA_DIR / "india_fine.npz"
    if not path.exists():
        return None
    data = np.load(path)
    return {"keys": set(data["keys"].tolist()), "window": tuple(float(v) for v in data["window"]), "data": data}


@lru_cache(maxsize=1)
def _india_mask(h: int, w: int, window: tuple) -> np.ndarray:
    """True for 0.05° squares inside India's state shapes (CROPGRIDS also covers the neighbours)."""
    from PIL import Image, ImageDraw

    west, south, east, north = window
    img = Image.new("L", (w, h), 0)
    draw = ImageDraw.Draw(img)
    for shape in json.loads(geometry("IND", "adm1")):
        g = shape["g"]
        for poly in g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]]:
            ring = [((x - west) / (east - west) * w, (north - y) / (north - south) * h) for x, y in poly[0]]
            if len(ring) >= 3:
                draw.polygon(ring, fill=1, outline=1)
    return np.asarray(img, bool)


def _fine_rgba(density: np.ndarray) -> np.ndarray:
    values = np.array([v for v, _ in FINE_STOPS])
    colours = np.array([c for _, c in FINE_STOPS], float)
    t = np.interp(np.log10(np.maximum(density, 1e-6)), np.log10(values), np.arange(len(values)))
    lo = np.floor(t).astype(int).clip(0, len(values) - 2)
    frac = (t - lo)[..., None]
    rgb = colours[lo] * (1 - frac) + colours[lo + 1] * frac
    alpha = np.where(density >= FINE_STOPS[0][0], 235, 0)
    return np.dstack([rgb, alpha]).astype("uint8")


def fine_map(crop: str) -> dict | None:
    """Full HD picture of where the crop is grown in India, on 5.5 km squares, with legend and bounds."""
    import base64
    import io

    from PIL import Image, ImageDraw

    fine = _fine()
    if fine is None or crop not in fine["keys"]:
        return None
    density = fine["data"][crop].astype("float32") / 10
    west, south, east, north = fine["window"]
    h, w = density.shape
    density = np.where(_india_mask(h, w, fine["window"]), density, 0)
    scale = FULL_HD / w  # owner rule: every picture is Full HD, 1920 pixels wide
    size = (round(w * scale), round(h * scale))
    base = Image.new("RGBA", size, (246, 248, 250, 255))
    layer = Image.fromarray(_fine_rgba(density), "RGBA").resize(size, Image.NEAREST)
    base.alpha_composite(layer)
    draw = ImageDraw.Draw(base)

    def px(lon, lat):
        return ((lon - west) / (east - west) * size[0], (north - lat) / (north - south) * size[1])

    for shape in json.loads(geometry("IND", "adm1")):
        g = shape["g"]
        polys = g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]]
        for poly in polys:
            for ring in poly:
                draw.line([px(x, y) for x, y in ring], fill=(70, 80, 95, 255), width=2)
    buf = io.BytesIO()
    base.convert("RGB").save(buf, "PNG", optimize=True)
    grown_cells = int((density >= 1).sum())
    cell_km2 = 5.5 * 5.5
    return {
        "png": base64.b64encode(buf.getvalue()).decode(),
        "width": size[0],
        "height": size[1],
        "bounds": [west, south, east, north],
        "cell_km": 5.5,
        "unit": "hectares of this crop per km² of ground",
        "legend": [{"value": v, "color": "#%02x%02x%02x" % c} for v, c in FINE_STOPS],
        "squares_with_crop": grown_cells,
        "approx_area_km2_with_crop": round(grown_cells * cell_km2),
        "source": FINE_SOURCE,
    }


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


@lru_cache(maxsize=1)
def _trends() -> dict:
    path = DATA_DIR / "trends.json"
    return json.loads(path.read_text()) if path.exists() else {"years": [], "data": {}, "items": {}}


def trend(crop: str, iso3: str) -> dict | None:
    """National yearly area and production from FAOSTAT (real reported values only; gaps stay empty).

    Free yearly data exists only for whole countries; state and district yearly series are not in any
    open bulk source, so they are not shown."""
    t = _trends()
    series = t["data"].get(crop, {}).get(iso3.upper())
    if not series:
        return None
    area, production = series
    rows = [
        {"year": y, "area_ha": a, "production_t": p, "yield_t_ha": round(p / a, 2) if a and p else None}
        for y, a, p in zip(t["years"], area, production)
        if a is not None or p is not None
    ]
    if len(rows) < 2:
        return None

    def change(key: str) -> float | None:
        known = [r for r in rows if r[key]]
        if len(known) < 2 or not known[0][key]:
            return None
        return round((known[-1][key] / known[0][key] - 1) * 100, 1)

    return {
        "rows": rows,
        "first_year": rows[0]["year"],
        "last_year": rows[-1]["year"],
        "area_change_percent": change("area_ha"),
        "production_change_percent": change("production_t"),
        "yield_change_percent": change("yield_t_ha"),
        "fao_items": t["items"].get(crop, []),
        "source": "FAOSTAT (FAO), CC BY 4.0: national totals per year, not satellite data.",
    }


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
        "sources": {**SOURCES, **({"fine_map": {"name": FINE_SOURCE, "year": "about 2020", "licence": "CC BY 4.0",
                                                   "url": SOURCES["grown_now"]["url"]}} if iso3 == "IND" else {})},
        "caveats": CAVEATS,
        "fine": fine_map(crop) if iso3 == "IND" else None,
        "trend": trend(crop, iso3),
    }
