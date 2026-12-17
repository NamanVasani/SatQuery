"""Download Sentinel-2 boxes + ESA WorldCover 2021 labels for the land-cover model.

Uses only the free fallback providers (Microsoft Planetary Computer), never Copernicus.
Each box is the same size the app uses for a city (0.13 x 0.107 degrees, 512 x 512 pixels).

Run from backend/:  python -m eval.landcover.build_dataset  (writes eval/landcover/cache/*.npz)
ESA WorldCover 2021 (c) ESA WorldCover project, CC BY 4.0. Contains modified Copernicus Sentinel data 2021.
"""

import json
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from app import providers as P

HERE = Path(__file__).resolve().parent
CACHE = HERE / "cache"
PLACES = json.loads((HERE / "places.json").read_text())
BANDS = ("B02", "B03", "B04", "B08", "B11", "B12")
SIZE = 512
# Two looks per place: one dry-ish and one green-ish season, so the model sees both.
WINDOWS = {"a": ("2021-02-01", "2021-04-30"), "b": ("2021-09-15", "2021-12-15")}


def bbox_of(lat, lon, delta=0.065):
    return (lon - delta, lat - delta * 0.82, lon + delta, lat + delta * 0.82)


def worldcover(bbox):
    import rasterio
    from rasterio.enums import Resampling
    from rasterio.transform import from_bounds
    from rasterio.warp import reproject

    items = P._stac_search(P.PC_STAC, {"collections": ["esa-worldcover"], "bbox": list(bbox), "limit": 10})
    items = [
        i
        for i in items
        if "2021" in i["properties"].get("esa_worldcover:product_version", "") or "2021" in i["id"]
    ]
    out = np.zeros((SIZE, SIZE), dtype="uint8")
    for item in items:
        href = item["assets"]["map"]["href"] + "?" + P.SAS.get("esa-worldcover")
        with rasterio.Env(**P.GDAL_ENV), rasterio.open(href) as src:
            win = rasterio.windows.from_bounds(*bbox, src.transform).round_offsets().round_lengths()
            data = src.read(1, window=win, boundless=True, fill_value=0)
            dst = np.zeros((SIZE, SIZE), dtype="uint8")
            reproject(
                data,
                dst,
                src_transform=src.window_transform(win),
                src_crs=src.crs,
                src_nodata=0,
                dst_transform=from_bounds(*bbox, SIZE, SIZE),
                dst_crs="EPSG:4326",
                dst_nodata=0,
                resampling=Resampling.mode,
            )
            out = np.where(out == 0, dst, out)
    return out


def build(place, key):
    path = CACHE / f"{place['id']}-{key}.npz"
    if path.exists():
        return path, "cached"
    bbox = bbox_of(place["lat"], place["lon"])
    start, end = (datetime.fromisoformat(d).replace(tzinfo=timezone.utc) for d in WINDOWS[key])
    items = P.optical_items(P.PLANETARY, bbox, start, end, 20, 40)[:2]
    values = {b: np.full((SIZE, SIZE), np.nan, dtype="float32") for b in BANDS}
    mask = np.zeros((SIZE, SIZE), dtype=bool)
    sources = []
    # Up to 2 clearest scenes; stop at 85 % clear (cloud specks are simply left out of training).
    P.fill_optical(
        items, P.PLANETARY, BANDS, bbox, SIZE, SIZE, "nearest", values, mask, sources, stop_fraction=0.15
    )
    if mask.mean() < 0.6:
        return path, f"skip clear={mask.mean():.2f}"
    wc = worldcover(bbox)
    refl = np.stack([np.where(mask, np.nan_to_num(values[b]), 0) for b in BANDS]).astype("float16")
    np.savez_compressed(
        path,
        refl=refl,
        clear=mask,
        wc=wc,
        bbox=np.array(bbox),
        sources=json.dumps([s["id"] for s in sources]),
    )
    return path, f"ok clear={mask.mean():.2f}"


if __name__ == "__main__":
    CACHE.mkdir(exist_ok=True)
    only = set(sys.argv[1:])
    # Held-out places get both seasons; training places alternate one season each (download time).
    jobs = [
        (p, k)
        for i, p in enumerate(PLACES)
        if not only or p["id"] in only
        for k in (WINDOWS if p["split"] == "test" else ["ab"[i % 2]])
    ]
    # Keep network use light (one box at a time, two band reads) so a live app on the same link stays fast.
    from concurrent.futures import ThreadPoolExecutor as _Pool

    P._executor = _Pool(max_workers=2, thread_name_prefix="cog")

    def run(job):
        try:
            return job[0]["id"], job[1], build(*job)[1]
        except Exception as exc:  # keep going; a place with no clear look is just skipped
            return job[0]["id"], job[1], f"error {type(exc).__name__}: {exc}"[:200]

    with ThreadPoolExecutor(1) as pool:
        for pid, key, status in pool.map(run, jobs):
            print(pid, key, status, flush=True)
