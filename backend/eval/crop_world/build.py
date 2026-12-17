"""Worldwide crop-type training data: field labels from 5 continents + 12 monthly Sentinel-2 pictures.

Each "box" is a ~10 km area with known crops in one year. For every box the app's own reader
(app/farm_series.monthly_pictures, the same code the live page uses) reads 12 monthly pictures, and the
red / near-infrared / short-wave-infrared values are sampled at the labelled spots. Output: one npz per box
in <data>/boxes/ (resumable: finished boxes are skipped).

Label sources (all free and open):
  USA     USDA NASS Cropland Data Layer 2023 (30 m, public domain), CropScape GetCDLFile web service.
  France  RPG 2023 farmers' parcel declarations (IGN Géoplateforme WFS, Licence Ouverte 2.0).
  India   AgriFieldNet (Uttar Pradesh / Bihar, winter 2021-22, CC BY 4.0) via Source Cooperative.
  Mali, Tanzania, Kenya, Germany, Brazil: CropHarvest labels (Tseng et al. 2021, CC BY-SA 4.0).

usage (from backend/): python eval/crop_world/build.py <data dir> [box name ...]
"""

from __future__ import annotations

import csv
import json
import math
import random
import sys
import time
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from app import farm_series  # noqa: E402

CLASSES = [
    "maize",
    "wheat_barley",
    "rice",
    "soybean",
    "cotton",
    "sugarcane",
    "rapeseed",
    "millet_sorghum",
    "other_crop",
    "grass_fallow",
]
PER_CLASS = 70  # most samples per class per box (keeps big classes from drowning small ones)
BOX_KM = 10.0
# Labelled squares per point-label country. India gets more: it was the weakest country and AgriFieldNet has
# hundreds of surveyed squares in Uttar Pradesh / Bihar.
POINT_BOXES = {"IND": 10}

# ------------------------------------------------------------------ USA (CDL 2023)
CDL = {
    1: "maize",
    12: "maize",
    13: "maize",
    2: "cotton",
    3: "rice",
    4: "millet_sorghum",
    29: "millet_sorghum",
    5: "soybean",
    21: "wheat_barley",
    22: "wheat_barley",
    23: "wheat_barley",
    24: "wheat_barley",
    25: "wheat_barley",
    27: "wheat_barley",
    28: "wheat_barley",
    205: "wheat_barley",
    31: "rapeseed",
    45: "sugarcane",
    36: "grass_fallow",
    37: "grass_fallow",
    59: "grass_fallow",
    61: "grass_fallow",
    62: "grass_fallow",
    176: "grass_fallow",
}
CDL_OTHER = (
    set(range(6, 60)) | set(range(66, 78)) | set(range(204, 255))
)  # remaining crops (not double crops)
CDL_DOUBLE = {26, 225, 226, 228, 230, 232, 234, 235, 236, 237, 238, 239, 240, 241, 254}
USA = [  # name, lon, lat
    ("US Iowa", -93.62, 42.03),
    ("US Kansas", -97.9, 38.9),
    ("US Arkansas", -91.55, 34.5),
    ("US Texas", -101.85, 33.6),
    ("US North Dakota", -98.4, 48.75),
    ("US Florida", -80.65, 26.65),
    ("US California", -121.95, 39.3),
    ("US Mississippi", -90.6, 33.4),
    ("US Louisiana", -91.1, 30.0),
]

# ------------------------------------------------------------------ France (RPG 2023)
RPG_GROUP = {
    "1": "wheat_barley",
    "3": "wheat_barley",
    "4": "wheat_barley",
    "2": "maize",
    "5": "rapeseed",
    "14": "rice",
    "11": "grass_fallow",
    "17": "grass_fallow",
    "18": "grass_fallow",
    "19": "grass_fallow",
    "26": "sugarcane",
}
RPG_OTHER = {"6", "7", "8", "9", "15", "16", "20", "21", "22", "23", "24", "25", "28"}
FRANCE = [
    ("FR Beauce", 1.75, 48.25),
    ("FR Picardie", 2.9, 49.85),
    ("FR Camargue", 4.55, 43.55),
    ("FR Bearn", -0.3, 43.4),
    ("FR Alsace", 7.5, 48.0),
]

# ------------------------------------------------------------------ AgriFieldNet (India) and CropHarvest
AFN = {
    1: "wheat_barley",
    2: "rapeseed",
    3: "other_crop",
    4: "grass_fallow",
    5: "other_crop",
    6: "sugarcane",
    8: "other_crop",
    9: "maize",
    13: "other_crop",
    14: "other_crop",
    15: "other_crop",
    16: "other_crop",
    36: "rice",
}
CROPHARVEST = {  # dataset -> (country code, region name, last month of the 12, label -> class)
    "mali-helmets-labelling-crops": (
        "MLI",
        "Mali",
        "2021-12",
        {"maize": "maize", "rice": "rice", "millet": "millet_sorghum", "sorghum": "millet_sorghum"},
    ),
    "tanzania-rice-ecaas": ("TZA", "Tanzania", "2022-06", {"rice": "rice"}),
    "kenya": ("KEN", "Kenya", "2019-12", {"maize": "maize"}),
    "germany": (
        "DEU",
        "Germany",
        "2018-12",
        {
            "wheat": "wheat_barley",
            "rye": "wheat_barley",
            "barley": "wheat_barley",
            "oats": "wheat_barley",
            "corn": "maize",
            "oil seeds": "rapeseed",
            "meadows": "grass_fallow",
            "forage crops": "other_crop",
        },
    ),
    "lem-brazil": (
        "BRA",
        "Brazil",
        "2020-06",
        {
            "pasture": "grass_fallow",
            "uncultivated soil": "grass_fallow",
            "coffee": "other_crop",
            "hay": "grass_fallow",
            "cotton": "cotton",
            "brachiaria": "grass_fallow",
        },
    ),
}


def square(lon: float, lat: float, km: float = BOX_KM) -> list[float]:
    dlat = km / 2 / 110.574
    dlon = km / 2 / (111.320 * math.cos(math.radians(lat)))
    return [round(lon - dlon, 5), round(lat - dlat, 5), round(lon + dlon, 5), round(lat + dlat, 5)]


def grid_centres(bbox, w, h):
    west, south, east, north = bbox
    xs = west + (np.arange(w) + 0.5) * (east - west) / w
    ys = north - (np.arange(h) + 0.5) * (north - south) / h
    return xs, ys


def interior(label: np.ndarray) -> np.ndarray:
    """True where the 3 x 3 neighbourhood has one class (no field edges)."""
    pad = np.pad(label, 1, mode="edge")
    same = np.ones(label.shape, bool)
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            same &= pad[1 + dy : 1 + dy + label.shape[0], 1 + dx : 1 + dx + label.shape[1]] == label
    return same


def sample_raster(classes: np.ndarray, rng: random.Random) -> list[tuple[int, int, str]]:
    """(row, col, class) samples from a class-index raster (-1 = skip), interior pixels only."""
    ok = interior(classes) & (classes >= 0)
    out = []
    for k, name in enumerate(CLASSES):
        rows, cols = np.nonzero(ok & (classes == k))
        idx = list(range(len(rows)))
        rng.shuffle(idx)
        out += [(int(rows[i]), int(cols[i]), name) for i in idx[:PER_CLASS]]
    return out


def cdl_labels(bbox, w, h) -> np.ndarray:
    import rasterio
    from rasterio.warp import reproject, transform_bounds
    from rasterio.transform import from_bounds
    from rasterio.enums import Resampling

    left, bottom, right, top = transform_bounds("EPSG:4326", "EPSG:5070", *bbox)
    q = f"year=2023&bbox={left:.0f},{bottom:.0f},{right:.0f},{top:.0f}"
    reply = (
        urllib.request.urlopen(
            f"https://nassgeodata.gmu.edu/axis2/services/CDLService/GetCDLFile?{q}", timeout=120
        )
        .read()
        .decode()
    )
    url = reply.split("<returnURL>")[1].split("</returnURL>")[0]
    with rasterio.open(url) as src:
        codes = np.zeros((h, w), dtype="int32")
        reproject(
            src.read(1),
            codes,
            src_transform=src.transform,
            src_crs=src.crs,
            dst_transform=from_bounds(*bbox, w, h),
            dst_crs="EPSG:4326",
            resampling=Resampling.mode,
        )
    classes = np.full((h, w), -1, dtype="int32")
    for code in np.unique(codes):
        name = CDL.get(int(code)) or (
            "other_crop" if int(code) in CDL_OTHER and int(code) not in CDL_DOUBLE else None
        )
        if name:
            classes[codes == code] = CLASSES.index(name)
    return classes


def rpg_labels(bbox, w, h) -> np.ndarray:
    from rasterio.features import rasterize
    from rasterio.transform import from_bounds

    west, south, east, north = bbox
    shapes = []
    start = 0
    while True:
        q = urllib.parse.urlencode(
            {
                "SERVICE": "WFS",
                "VERSION": "2.0.0",
                "REQUEST": "GetFeature",
                "TYPENAMES": "RPG.2023:parcelles_graphiques",
                "OUTPUTFORMAT": "application/json",
                "COUNT": 2500,
                "STARTINDEX": start,
                "PROPERTYNAME": "code_group,code_cultu,geom",
                "BBOX": f"{south},{west},{north},{east},urn:ogc:def:crs:EPSG::4326",
            }
        )
        page = json.loads(urllib.request.urlopen(f"https://data.geopf.fr/wfs/ows?{q}", timeout=180).read())
        feats = page.get("features", [])
        for f in feats:
            p = f["properties"]
            group, code = str(p.get("code_group")), p.get("code_cultu")
            name = (
                "soybean"
                if code == "SOJ"
                else RPG_GROUP.get(group) or ("other_crop" if group in RPG_OTHER else None)
            )
            if name and f.get("geometry"):
                shapes.append((f["geometry"], CLASSES.index(name)))
        # The national WFS is slow (~10 KB/s): 2,500 parcels give far more than PER_CLASS samples per class.
        break
    if not shapes:
        return np.full((h, w), -1, dtype="int32")
    return rasterize(shapes, out_shape=(h, w), transform=from_bounds(*bbox, w, h), fill=-1, dtype="int32")


def boxes() -> list[dict]:
    """Every training box: name, country, bbox, last month, label kind."""
    out = []
    for name, lon, lat in USA:
        out.append(
            {
                "name": name,
                "country": "USA",
                "region": name,
                "bbox": square(lon, lat),
                "end": "2023-12",
                "kind": "cdl",
            }
        )
    for name, lon, lat in FRANCE:
        out.append(
            {
                "name": name,
                "country": "FRA",
                "region": name,
                "bbox": square(lon, lat),
                "end": "2023-12",
                "kind": "rpg",
            }
        )
    return out


def point_boxes(data: Path) -> list[dict]:
    """AgriFieldNet fields and CropHarvest points, grouped into 0.1 degree squares (one read per square)."""
    groups: dict[tuple, dict] = {}
    with open(data / "afn" / "fields.csv") as fh:
        for row in csv.DictReader(fh):
            name = AFN.get(int(row["label"]))
            if not name or float(row["purity"]) < 0.9 or int(row["pixels"]) < 6:
                continue
            lon, lat = float(row["lon"]), float(row["lat"])
            key = ("IND", round(lon, 1), round(lat, 1))
            g = groups.setdefault(
                key, {"country": "IND", "region": "India (UP/Bihar)", "end": "2022-06", "points": []}
            )
            g["points"].append((lon, lat, name))
    feats = json.loads((data / "labels.geojson").read_text())["features"]
    for f in feats:
        p = f["properties"]
        spec = CROPHARVEST.get(p.get("dataset"))
        if not spec or not p.get("label"):
            continue
        iso, region, end, mapping = spec
        name = mapping.get(p["label"])
        if not name:
            continue
        key = (iso, round(p["lon"], 1), round(p["lat"], 1))
        g = groups.setdefault(key, {"country": iso, "region": region, "end": end, "points": []})
        g["points"].append((p["lon"], p["lat"], name))
    out = []
    for (iso, lon, lat), g in groups.items():
        if len(g["points"]) < 4:
            continue
        xs = [p[0] for p in g["points"]]
        ys = [p[1] for p in g["points"]]
        pad = 0.003
        bbox = [min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad]
        out.append(
            {"name": f"{iso} {lon:.1f} {lat:.1f}", **g, "bbox": [round(v, 5) for v in bbox], "kind": "points"}
        )
    # Most labelled squares first; cap per country so one country cannot dominate.
    out.sort(key=lambda b: -len(b["points"]))
    capped, seen = [], {}
    for b in out:
        if seen.get(b["country"], 0) < POINT_BOXES.get(b["country"], 3):
            capped.append(b)
            seen[b["country"]] = seen.get(b["country"], 0) + 1
    return capped


def extract(box: dict, out_dir: Path) -> None:
    path = out_dir / (box["name"].replace(" ", "_").replace("/", "-") + ".npz")
    if path.exists():
        return
    started = time.time()
    year, month = map(int, box["end"].split("-"))
    end = date(year, month, 28)
    # Same grid limit as the live crop map (app/crop_world.MAX_SIDE_PX).
    pictures, w, h, pixel, provider = farm_series.monthly_pictures(
        box["bbox"], end, 12, 80, 0.5, max_side=300
    )
    rng = random.Random(7)
    if box["kind"] == "points":
        west, south, east, north = box["bbox"]
        samples = []
        for lon, lat, name in box["points"]:
            col = int((lon - west) / (east - west) * w)
            row = int((north - lat) / (north - south) * h)
            if 0 <= row < h and 0 <= col < w:
                samples.append((row, col, name))
    else:
        labels = cdl_labels(box["bbox"], w, h) if box["kind"] == "cdl" else rpg_labels(box["bbox"], w, h)
        samples = sample_raster(labels, rng)
    if not samples:
        print("no samples", box["name"])
        np.savez_compressed(path, empty=True)
        return
    rows = np.array([s[0] for s in samples])
    cols = np.array([s[1] for s in samples])
    ndvi = np.full((len(samples), 12), np.nan, dtype="float32")
    ndmi = np.full((len(samples), 12), np.nan, dtype="float32")
    months = []
    for m, pic in enumerate(pictures):
        months.append(pic.month)
        if pic.ndvi is None:
            continue
        ok = pic.mask[rows, cols]
        ndvi[ok, m] = pic.ndvi[rows, cols][ok]
        ndmi[ok, m] = pic.ndmi[rows, cols][ok]
    xs, ys = grid_centres(box["bbox"], w, h)
    np.savez_compressed(
        path,
        ndvi=ndvi,
        ndmi=ndmi,
        months=np.array(months),
        lon=xs[cols],
        lat=ys[rows],
        label=np.array([s[2] for s in samples]),
        country=box["country"],
        region=box["region"],
        box=box["name"],
    )
    clear = np.isfinite(ndvi).sum(1).mean()
    print(
        f"{box['name']}: {len(samples)} samples, {clear:.1f} clear months on average, {time.time() - started:.0f} s",
        flush=True,
    )


def main() -> None:
    data = Path(sys.argv[1])
    out_dir = data / "boxes"
    out_dir.mkdir(parents=True, exist_ok=True)
    only = set(sys.argv[2:])
    todo = point_boxes(data) + boxes()  # point countries first: more countries for the held-out test
    (data / "boxes.json").write_text(
        json.dumps(
            [{k: v for k, v in b.items() if k != "points"} | {"n": len(b.get("points", []))} for b in todo],
            indent=1,
        )
    )
    from concurrent.futures import ThreadPoolExecutor

    def run(box):
        try:
            extract(box, out_dir)
        except Exception as exc:  # keep going; rerun picks up the rest
            print("FAILED", box["name"], type(exc).__name__, str(exc)[:200], flush=True)

    with ThreadPoolExecutor(max_workers=5) as pool:
        list(pool.map(run, [b for b in todo if not only or b["name"] in only]))


if __name__ == "__main__":
    main()
