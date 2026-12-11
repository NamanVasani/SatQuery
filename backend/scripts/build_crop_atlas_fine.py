"""Build the fine (0.05 degree, about 5.5 km) "where is it grown" grids for India.

Offline, one-off. Reads the same CROPGRIDS v1.08 NetCDF maps as build_crop_atlas.py and keeps, for each
crop, the India window as harvested hectares per km² of ground, rounded to 1 decimal and stored as uint16
(value x 10) in one compressed npz. The app turns it into a Full HD picture with a legend.

usage (from backend/): python scripts/build_crop_atlas_fine.py <folder with CROPGRIDSv1.08_<crop>.nc>
Needs netCDF4 (throwaway venv). CROPGRIDS v1.08: Tang et al., Scientific Data 2024, CC BY 4.0.
"""

import ast
import math
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
OUT = HERE.parent / "app" / "crop_atlas_data" / "india_fine.npz"
# India window (west, south, east, north) on the 0.05 degree CROPGRIDS grid
WINDOW = (68.0, 6.0, 98.0, 38.0)
CELL = 0.05


def crop_layers():
    """key -> CROPGRIDS layer names, read from build_crop_atlas.py without importing geopandas."""
    tree = ast.parse((HERE / "build_crop_atlas.py").read_text())
    for node in tree.body:
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "CROPS":
            return {row[0]: row[2] for row in ast.literal_eval(node.value)}
    raise SystemExit("CROPS list not found")


def read_v1(path):
    import netCDF4

    with netCDF4.Dataset(path) as nc:
        a = np.asarray(nc["harvarea"][:].filled(0), dtype="float32")  # hectares per cell
        lat = np.asarray(nc["lat"][:])
        lon = np.asarray(nc["lon"][:])
    if lat[0] < lat[-1]:
        a, lat = a[::-1], lat[::-1]
    return a, lat, lon


def main(folder: Path):
    west, south, east, north = WINDOW
    grids, keys = {}, []
    for key, layers in crop_layers().items():
        total = None
        for layer in layers:
            path = folder / f"CROPGRIDSv1.08_{layer}.nc"
            if not path.exists():
                continue
            a, lat, lon = read_v1(path)
            rows = (lat <= north) & (lat >= south)
            cols = (lon >= west) & (lon <= east)
            win = np.nan_to_num(a[rows][:, cols])
            total = win if total is None else total + win
            lats = lat[rows]
        if total is None:
            print("skip", key)
            continue
        cell_km2 = (111.32 * CELL) ** 2 * np.cos(np.radians(lats))[:, None]
        density = total / cell_km2  # hectares of the crop per km² of ground (max 100)
        grids[key] = np.clip(np.round(density * 10), 0, 65535).astype("uint16")
        keys.append(key)
        print(key, grids[key].shape, float(density.max()))
    np.savez_compressed(OUT, keys=np.array(keys), window=np.array(WINDOW), cell=CELL, **grids)
    print(OUT, OUT.stat().st_size)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
