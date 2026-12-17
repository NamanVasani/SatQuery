"""More worldwide crop labels from the ESA WorldCereal Reference Data Module (RDM), public collections only.

The RDM (https://ewoc-rdm-api.iiasa.ac.at) serves free, harmonised crop labels from many countries (national
parcel registers / EuroCrops, AAFC Canada, INTA Argentina, ADB Pakistan, CIMMYT Nepal, Copernicus4GEOGLAM East
Africa, JECAM, FAO WaPOR ...), all with one legend (the WorldCereal "ewoc_code"). For each country below this
script picks a few ~10 km squares with many labelled fields, downloads the labels there, maps them to the
app's 10 crop classes and reads 12 monthly Sentinel-2 pictures with the same code as build.py (and the live page).

Output: more npz boxes in <data>/boxes/ (same format as build.py, so train.py uses them unchanged).
Raw label downloads are cached in <data>/rdm/. Resumable.

usage (from backend/): python eval/crop_world/build_rdm.py <data dir> [country code ...]
"""

from __future__ import annotations

import json
import math
import random
import sys
import time
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import build  # noqa: E402  (same box format and Sentinel-2 reader)

API = "https://ewoc-rdm-api.iiasa.ac.at"
CELL = 0.1  # degrees: one training box per labelled square
BOXES_PER_COUNTRY = 4
MIN_FIELD_M = 60  # polygons narrower than this are skipped (a 30-40 m pixel would mix in the neighbours)
LATEST_END = (2025, 11)

# Country code -> (region name, collections). Several collections of one country/season are read together, so a
# square can hold e.g. maize AND soybean labels from two single-crop collections. Chosen: free (public), crop-type
# quality >= 70, 2018 or later, and spread over every continent with farmland.
COUNTRIES = {
    # South Asia (the nearest match to India's farming, which the old model handled worst)
    "PAK": ("Pakistan (Punjab / Sindh)", ["2023_pak_adbkharif_point_110", "2023_pak_adbrabi_point_110"]),
    "NPL": ("Nepal (Terai)", ["2023_npl_cimmyt_poly_110"]),
    "LKA": ("Sri Lanka", ["2021_lka_faowapor2_poly_111", "2021_lka_faowapor1_poly_111"]),
    # East / South-East / Central Asia
    "CHN": (
        "China (North-East)",
        [
            "2019_chn_youlili_point_110",
            "2019_chn_youmeisoybean_point_110",
            "2019_chn_youhanshenrice_point_110",
        ],
    ),
    "IDN": ("Indonesia (Java)", ["2023_idn_vitocampaign_poly_110"]),
    "UZB": ("Uzbekistan (Central Asia)", ["2018_as_cawaproject_poly_111"]),
    # Africa
    "EGY": ("Egypt (Nile delta)", ["2019_egy_faowapor1_poly_111", "2019_egy_faowapor2_poly_111"]),
    "SEN": ("Senegal", ["2021_sen_jecamcirad_poly_111"]),
    "BFA": ("Burkina Faso", ["2021_bfa_jecamcirad_poly_111"]),
    "GHA": ("Ghana", ["2021_gha_nceouc_poly_110", "2021_gha_ctsurveygeoglam_poly_110"]),
    "UGA": ("Uganda", ["2021_uga_copernicusgeoglamlr_point_111"]),
    "ETH": ("Ethiopia", ["2021_eth_ethct2020_point_110"]),
    "RWA": ("Rwanda", ["2025_rwa_gizciatcropsurvey_poly_111"]),
    "MDG": ("Madagascar", ["2019_mdg_jecamcirad_poly_111"]),
    "KEN": ("Kenya", ["2023_ken_copernicusgeoglamlr_point_111"]),
    "TZA": ("Tanzania", ["2023_tza_copernicusgeoglamlr_point_111"]),
    # Americas
    "ARG": ("Argentina (Pampas)", ["2023_arg_intasummer_point_110"]),
    "CAN": ("Canada", ["2023_can_aafcacigtd_point_110"]),
    "BRA": ("Brazil", ["2020_bra_inpelemfeb_poly_110"]),
    # Europe (EuroCrops / national parcel registers)
    "AUT": ("Austria", ["2023_aut_lpis_poly_110"]),
    "BGR": ("Bulgaria", ["2023_bgr_eurocrops_poly_110"]),
    "ESP": ("Spain", ["2023_esp_eurocrops_poly_110"]),
    "POL": ("Poland", ["2025_pol_lpis_poly_110"]),
}


# Some collections reach over a border (the Burkina Faso JECAM set also holds Senegal sites): the box's country is
# taken from where it is, so a "country never seen" test really leaves the whole country out.
COUNTRY_BBOX = {"SEN": (-17.6, 12.3, -11.3, 16.7), "BFA": (-5.6, 9.4, 2.5, 15.1)}


def country_at(code: str, lon: float, lat: float) -> str:
    for other, (w, s, e, n) in COUNTRY_BBOX.items():
        if w <= lon <= e and s <= lat <= n:
            return other
    return code


def to_class(code: int) -> str | None:
    """WorldCereal ewoc_code (10 digits, e.g. 1101060000 = maize) -> app class, None = not a usable label."""
    s = f"{int(code):010d}"
    group, sub = s[:4], s[:6]
    if sub in {"110101", "110102", "110103", "110104", "110105", "110111"}:
        return "wheat_barley"
    if sub == "110106":
        return "maize"
    if sub in {"110107", "110112"}:
        return "millet_sorghum"
    if sub == "110108":
        return "rice"
    if s.startswith("110600002"):
        return "soybean"
    if s.startswith("110600003") or s.startswith("110600008"):
        return "rapeseed"
    if s.startswith("110800001"):
        return "cotton"
    if s.startswith("111101010"):
        return "sugarcane"
    if group in {"1111", "1115"} or s.startswith("2001"):
        return "grass_fallow"
    if group == "1101" and sub == "110100":
        return None  # cereal, kind unknown
    if group in {"1102", "1103", "1105", "1107", "1108", "1109", "1110", "1112"} or (
        group == "1106" and s != "1106000000"
    ):
        return "other_crop"
    if group.startswith("12") and sub != "120000":
        return "other_crop"  # orchards, vineyards, coffee ... (same as the France / Brazil labels)
    return None


def get(url: str, tries: int = 4) -> dict:
    for i in range(tries):
        try:
            req = urllib.request.Request(
                url, headers={"User-Agent": "curl/8.7.1", "Accept": "application/json"}
            )
            return json.loads(urllib.request.urlopen(req, timeout=180).read())
        except Exception:
            if i == tries - 1:
                raise
            time.sleep(5 * (i + 1))
    return {}


def items(collection: str, bbox=None, skip: int = 0, count: int = 500) -> dict:
    q = [("MaxResultCount", count), ("SkipCount", skip)]
    if bbox:
        q += [("Bbox", round(v, 5)) for v in bbox]
    return get(f"{API}/collections/{collection}/items?{urllib.parse.urlencode(q)}")


def inside(pt, ring) -> bool:
    x, y = pt
    hit = False
    j = len(ring) - 1
    for i in range(len(ring)):
        xi, yi = ring[i][:2]
        xj, yj = ring[j][:2]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi + 1e-15) + xi:
            hit = not hit
        j = i
    return hit


def field_point(geom: dict) -> tuple[float, float] | None:
    """A point well inside the field (points as given; polygons: centroid of the outer ring if inside and wide)."""
    if geom["type"] == "Point":
        return tuple(geom["coordinates"][:2])
    if geom["type"] == "MultiPolygon":
        rings = [p[0] for p in geom["coordinates"]]
        ring = max(rings, key=len)
    elif geom["type"] == "Polygon":
        ring = geom["coordinates"][0]
    else:
        return None
    xs = [p[0] for p in ring]
    ys = [p[1] for p in ring]
    lat = sum(ys) / len(ys)
    wide = (max(xs) - min(xs)) * 111320 * math.cos(math.radians(lat))
    tall = (max(ys) - min(ys)) * 110574
    if min(wide, tall) < MIN_FIELD_M:
        return None
    c = (sum(xs) / len(xs), lat)
    return c if inside(c, ring) else None


def season_end(valid: str) -> tuple[int, int]:
    """Last month of the 12-month window: 6 months after the label date (covers sowing to harvest)."""
    y, m = int(valid[:4]), int(valid[5:7]) + 6
    y, m = y + (m - 1) // 12, (m - 1) % 12 + 1
    return min((y, m), LATEST_END)


def labels_of(features: list) -> list[tuple[float, float, str, str]]:
    out = []
    for f in features:
        p = f.get("properties") or {}
        name = to_class(p.get("ewoc_code") or 0)
        if not name or not f.get("geometry"):
            continue
        pt = field_point(f["geometry"])
        if pt:
            out.append((pt[0], pt[1], name, str(p.get("valid_time") or "")[:10]))
    return out


def scout(collection: str, cache: Path) -> list:
    """A spread-out sample of labels (5 pages from different parts of the list) to find dense squares."""
    path = cache / f"{collection}.scout.json"
    if path.exists():
        return json.loads(path.read_text())
    first = items(collection, count=1000)
    total = int(first.get("NumberMatched") or 0)
    feats = first.get("features", [])
    for k in range(1, 5):
        skip = total * k // 5
        if skip > len(feats):
            feats += items(collection, skip=skip, count=1000).get("features", [])
    out = labels_of(feats)
    path.write_text(json.dumps(out))
    return out


def cell_labels(collections: list[str], cell: tuple[float, float], cache: Path) -> list:
    lon0, lat0 = cell
    bbox = [lon0 - CELL / 2, lat0 - CELL / 2, lon0 + CELL / 2, lat0 + CELL / 2]
    path = cache / f"cell_{'_'.join(c[:12] for c in collections)}_{lon0:.1f}_{lat0:.1f}.json"
    if path.exists():
        return json.loads(path.read_text())
    out = []
    for col in collections:
        skip = 0
        while skip < 6000:
            page = items(col, bbox=bbox, skip=skip, count=500)
            feats = page.get("features", [])
            out += labels_of(feats)
            if len(feats) < 500:
                break
            skip += 500
    path.write_text(json.dumps(out))
    return out


def choose_boxes(code: str, region: str, collections: list[str], cache: Path) -> list[dict]:
    scouted = []
    for col in collections:
        try:
            scouted += scout(col, cache)
        except Exception as exc:
            print("scout failed", col, type(exc).__name__, str(exc)[:120], flush=True)
    cells: dict[tuple, Counter] = defaultdict(Counter)
    for lon, lat, name, _ in scouted:
        cells[(round(round(lon / CELL) * CELL, 1), round(round(lat / CELL) * CELL, 1))][name] += 1
    # Prefer squares with several crops (teaches the differences), then with many labels.
    ranked = sorted(cells, key=lambda c: (-min(len(cells[c]), 4), -sum(cells[c].values())))
    picked: list[tuple] = []
    for c in ranked:
        if sum(cells[c].values()) < 8:
            continue
        if any(abs(c[0] - p[0]) < 0.5 and abs(c[1] - p[1]) < 0.5 for p in picked):
            continue  # spread the boxes over the country
        picked.append(c)
        if len(picked) == BOXES_PER_COUNTRY:
            break
    out = []
    rng = random.Random(7)
    for c in picked:
        try:
            labels = cell_labels(collections, c, cache)
        except Exception as exc:
            print("labels failed", code, c, type(exc).__name__, str(exc)[:120], flush=True)
            continue
        # One season per box: the most common label date's season.
        ends = Counter(season_end(v) for *_, v in labels if v)
        if not ends:
            continue
        end = ends.most_common(1)[0][0]
        labels = [x for x in labels if x[3] and season_end(x[3]) == end]
        by_class: dict[str, list] = defaultdict(list)
        for x in labels:
            by_class[x[2]].append(x)
        points = []
        for name, xs in by_class.items():
            rng.shuffle(xs)
            points += [(lon, lat, name) for lon, lat, name, _ in xs[: build.PER_CLASS]]
        if len(points) < 8:
            continue
        xs_ = [p[0] for p in points]
        ys_ = [p[1] for p in points]
        pad = 0.003
        where = country_at(code, c[0], c[1])
        out.append(
            {
                "name": f"RDM {where} {c[0]:.1f} {c[1]:.1f}",
                "country": where,
                "region": region if where == code else COUNTRIES[where][0],
                "end": f"{end[0]}-{end[1]:02d}",
                "points": points,
                "kind": "points",
                "bbox": [
                    round(v, 5) for v in (min(xs_) - pad, min(ys_) - pad, max(xs_) + pad, max(ys_) + pad)
                ],
            }
        )
        print(code, c, "end", out[-1]["end"], dict(Counter(p[2] for p in points)), flush=True)
    return out


def main() -> None:
    data = Path(sys.argv[1])
    cache = data / "rdm"
    cache.mkdir(parents=True, exist_ok=True)
    out_dir = data / "boxes"
    out_dir.mkdir(parents=True, exist_ok=True)
    only = set(sys.argv[2:])
    from concurrent.futures import ThreadPoolExecutor

    codes = [c for c in COUNTRIES if not only or c in only]
    with ThreadPoolExecutor(max_workers=6) as pool:  # label downloads are slow per request, not heavy
        chosen = list(pool.map(lambda c: choose_boxes(c, *COUNTRIES[c], cache), codes))
    todo = [b for boxes in chosen for b in boxes]
    (data / "rdm_boxes.json").write_text(
        json.dumps(
            [{k: v for k, v in b.items() if k != "points"} | {"n": len(b["points"])} for b in todo], indent=1
        )
    )

    def run(box):
        try:
            build.extract(box, out_dir)
        except Exception as exc:
            print("FAILED", box["name"], type(exc).__name__, str(exc)[:200], flush=True)

    with ThreadPoolExecutor(max_workers=5) as pool:
        list(pool.map(run, todo))


if __name__ == "__main__":
    main()
