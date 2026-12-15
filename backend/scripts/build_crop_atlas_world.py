"""Worldwide fine (0.05 degree, about 5.5 km) "where is it grown" grids, plus extra worldwide crops.

Offline, one-off. Replaces the India-only india_fine.npz:

* crop_atlas_data/fine/<crop>.npz: the whole world for one crop on CROPGRIDS' native 0.05 degree grid,
  as harvested hectares per km² of ground, stored log-scaled in one byte per square (0 = under 0.1;
  1..255 = 0.1 .. 100 ha/km², see FINE_LOG_* below). One byte keeps the world under ~1.5 MB a crop.
* Extra crops that matter outside India (grapes, olives, apples, oats, rye, sugar beet, sweet potato, yam)
  get their state / province totals added to stats.json from the same grid (no suitability layer).
* Crop names become plain worldwide English (local Indian names such as "makka" or "aloo" removed).

usage (from backend/): python scripts/build_crop_atlas_world.py <folder with CROPGRIDSv1.08_<crop>.nc>
Reads NetCDF4 with h5py. CROPGRIDS v1.08: Tang et al., Scientific Data 2024, CC BY 4.0.
"""

from __future__ import annotations

import ast
import json
import sys
from pathlib import Path

import h5py
import numpy as np
from rasterio.features import rasterize
from rasterio.transform import from_origin

HERE = Path(__file__).resolve().parent
DATA = HERE.parent / "app" / "crop_atlas_data"
CELL = 0.05
H, W = 3600, 7200
FINE_LOG_MIN = 0.1  # ha/km² for code 1
FINE_LOG_DECADES = 3.0  # code 255 = 100 ha/km² (every hectare is this crop)

# key, worldwide English label, CROPGRIDS layers, note
EXTRA = [
    ("grape", "Grapes", ["grape"], "No free suitability layer for grapes, so only 'grown now' is shown."),
    ("olive", "Olives", ["olive"], "No free suitability layer for olives, so only 'grown now' is shown."),
    ("apple", "Apples", ["apple"], "No free suitability layer for apples, so only 'grown now' is shown."),
    ("oats", "Oats", ["oats"], "No free suitability layer for oats, so only 'grown now' is shown."),
    ("rye", "Rye", ["rye"], "No free suitability layer for rye, so only 'grown now' is shown."),
    ("sugar_beet", "Sugar beet", ["sugarbeet"], "No free suitability layer for sugar beet, so only 'grown now' is shown."),
    ("sweet_potato", "Sweet potato", ["sweetpotato"], "No free suitability layer for sweet potato, so only 'grown now' is shown."),
    ("yam", "Yam", ["yam"], "No free suitability layer for yam, so only 'grown now' is shown."),
]

# Worldwide English names (the old list used Indian names: makka, sarson, aloo, pyaz, jau, til, ...).
LABELS = {
    "rice": "Rice",
    "maize": "Maize (corn)",
    "bajra_millets": "Millets (pearl, finger and small millets)",
    "jowar": "Sorghum",
    "barley": "Barley",
    "mustard": "Rapeseed, canola and mustard",
    "groundnut": "Groundnut (peanut)",
    "sesame": "Sesame",
    "chana": "Chickpea",
    "tur": "Pigeon pea",
    "moong_urad": "Dry beans (incl. mung bean and black gram)",
    "lentil": "Lentil",
    "potato": "Potato",
    "onion": "Onion",
    "citrus": "Citrus (orange, lemon, lime, tangerine)",
    "cassava": "Cassava",
}
NOTES = {
    "bajra_millets": "Area data groups pearl, finger and other small millets together. Suitability uses pearl millet.",
    "moong_urad": "FAO groups mung bean and black gram under 'beans, dry'. Suitability uses cowpea, the closest crop GAEZ models.",
}


def old_layers() -> dict[str, list[str]]:
    tree = ast.parse((HERE / "build_crop_atlas.py").read_text())
    for node in tree.body:
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "CROPS":
            return {row[0]: row[2] for row in ast.literal_eval(node.value)}
    raise SystemExit("CROPS list not found")


def read(folder: Path, layer: str) -> np.ndarray | None:
    path = folder / f"CROPGRIDSv1.08_{layer}.nc"
    if not path.exists():
        return None
    with h5py.File(path) as f:
        a = np.nan_to_num(f["harvarea"][:].astype("float32"))
        south_up = f["lat"][0] < f["lat"][-1]
    a[a < 0] = 0
    return a[::-1] if south_up else a  # north-up rows, hectares per square


def cell_km2() -> np.ndarray:
    lat = 90 - (np.arange(H) + 0.5) * CELL
    return ((111.32 * CELL) ** 2 * np.cos(np.radians(lat)))[:, None]


def encode(density: np.ndarray) -> np.ndarray:
    with np.errstate(divide="ignore"):
        code = np.round(np.log10(np.maximum(density, 1e-9) / FINE_LOG_MIN) / FINE_LOG_DECADES * 254) + 1
    return np.where(density >= FINE_LOG_MIN, np.clip(code, 1, 255), 0).astype("uint8")


def label_grid(shapes: list[tuple[dict, int]]) -> np.ndarray:
    return rasterize(shapes, out_shape=(H, W), transform=from_origin(-180, 90, CELL, CELL), fill=-1, dtype="int32")


def main(folder: Path) -> None:
    crops = json.loads((DATA / "crops.json").read_text())
    stats = json.loads((DATA / "stats.json").read_text())
    regions = json.loads((DATA / "regions.json").read_text())
    layers = old_layers()
    for key, label, lays, note in EXTRA:
        layers[key] = lays
        if key not in {c["key"] for c in crops}:
            crops.append({"key": key, "label": label, "has_suitability": False, "has_production": False, "note": note})
    for c in crops:
        c["label"] = LABELS.get(c["key"], c["label"])
        if c["key"] in NOTES:
            c["note"] = NOTES[c["key"]]

    adm1_shapes, adm2_shapes = [], []
    for iso in regions["adm1"]:
        for shape in json.loads((DATA / "geo" / f"{iso}_adm1.json").read_text()):
            adm1_shapes.append((shape["g"], int(shape["id"])))
    for shape in json.loads((DATA / "geo" / "IND_adm2.json").read_text()):
        adm2_shapes.append((shape["g"], int(shape["id"])))
    adm1 = label_grid(adm1_shapes)
    adm2 = label_grid(adm2_shapes)
    area = cell_km2()

    out_dir = DATA / "fine"
    out_dir.mkdir(exist_ok=True)
    total = 0
    for c in crops:
        key = c["key"]
        ha = None
        for layer in layers[key]:
            a = read(folder, layer)
            if a is not None:
                ha = a if ha is None else ha + a
        if ha is None:
            print("missing", key)
            continue
        density = ha / 100 / area * 100  # hectares of crop per km² of ground
        path = out_dir / f"{key}.npz"
        np.savez_compressed(path, q=encode(density))
        total += path.stat().st_size
        if key in {k for k, *_ in EXTRA}:
            for level, labels, store in (("adm1", adm1, stats["adm1"]), ("adm2", adm2, stats["ind_adm2"])):
                ok = labels >= 0
                sums = np.bincount(labels[ok], weights=ha[ok].astype("float64"))
                store[key] = {str(i): [int(round(v)), None, None] for i, v in enumerate(sums) if v >= 1}
        print(key, path.stat().st_size // 1024, "KB")
    (DATA / "crops.json").write_text(json.dumps(crops, indent=1, ensure_ascii=False))
    (DATA / "stats.json").write_text(json.dumps(stats, separators=(",", ":")))
    print("total", total // 1024 // 1024, "MB")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
