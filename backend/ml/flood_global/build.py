"""Build inputs + Global Flood Database labels for every region (cached per region).

    FLOOD_DATA_DIR=/scratch python -m ml.flood_global.build [region ...]

Label: a ~1 km cell "has flooded" when at least 10% of it was flood water in at least one
Global Flood Database v1.4 event (MODIS, 2000-2018). Cells that are mostly permanent water
(rivers, lakes, sea) are dropped.
"""

import json
import os
import re
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import rasterio
from rasterio.enums import Resampling
from rasterio.warp import reproject

from app import flood_features as F

from .regions import TEST, TRAIN

GFD = "https://storage.googleapis.com/gfd_v1_4/"
DATA = Path(os.environ.get("FLOOD_DATA_DIR", "flood-data")).resolve()
ENV = dict(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", GDAL_HTTP_MAX_RETRY="5", GDAL_HTTP_RETRY_DELAY="3",
           CPL_VSIL_CURL_CHUNK_SIZE="2097152")
LABEL_SHARE = 0.10
PERMANENT_MAX = 0.50


def gfd_index():
    path = DATA / "gfd_index.json"
    if path.exists():
        return json.loads(path.read_text())
    keys = re.findall("<Key>(.*?)</Key>", urllib.request.urlopen(GFD).read().decode())

    def bounds(key):
        try:
            with rasterio.Env(**ENV), rasterio.open(f"/vsizip//vsicurl/{GFD}{key}/{key[:-4]}.tif") as d:
                return {"key": key, "bounds": list(d.bounds), "bands": list(d.descriptions)}
        except Exception as e:  # a broken event file is skipped
            return {"key": key, "error": str(e)[:200]}

    with ThreadPoolExecutor(12) as pool:
        index = list(pool.map(bounds, keys))
    DATA.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(index))
    return index


def overlaps(a, b):
    return a[0] < b[2] and a[2] > b[0] and a[1] < b[3] and a[3] > b[1]


def event_window(key, bbox, transform, shape):
    with rasterio.Env(**ENV), rasterio.open(f"/vsizip//vsicurl/{GFD}{key}/{key[:-4]}.tif") as d:
        bands = list(d.descriptions)
        win = rasterio.windows.from_bounds(*bbox, d.transform).intersection(
            rasterio.windows.Window(0, 0, d.width, d.height)).round_offsets().round_lengths()
        if win.width < 1 or win.height < 1:
            return None
        f, p = d.read([bands.index("flooded") + 1, bands.index("jrc_perm_water") + 1], window=win).astype("float32")
        t = d.window_transform(win)
    out = []
    for a in (f, p):
        dst = np.zeros(shape, "float32")
        reproject(a, dst, src_transform=t, src_crs="EPSG:4326", dst_transform=transform, dst_crs="EPSG:4326",
                  resampling=Resampling.average)
        out.append(np.nan_to_num(dst))
    return out


def build(region):
    out = DATA / f"{region}.npz"
    if out.exists():
        return
    name, bbox = {**TRAIN, **TEST}[region]
    print(region, name, flush=True)
    feats = F.build(bbox)
    t = rasterio.Affine(*feats["transform"])
    shape = feats["land"].shape
    events = [ev["key"] for ev in gfd_index() if "bounds" in ev and overlaps(ev["bounds"], bbox)]
    flood = np.zeros(shape, "float32")
    perm = np.zeros(shape, "float32")
    n_events = np.zeros(shape, "int16")
    used = []

    def one(key):
        try:
            return key, event_window(key, bbox, t, shape)
        except Exception as e:
            print("  skip", key, str(e)[:80], flush=True)
            return key, None

    with ThreadPoolExecutor(6) as pool:
        for key, got in pool.map(one, events):
            if got is None or got[0].max() <= 0:
                continue
            used.append(key)
            flood = np.maximum(flood, got[0])
            perm = np.maximum(perm, got[1])
            n_events += (got[0] >= LABEL_SHARE).astype("int16")
    valid = feats["land"] & (perm < PERMANENT_MAX)
    label = (flood >= LABEL_SHARE) & valid
    np.savez_compressed(out, X=feats["X"], valid=valid, label=label, flood_share=flood, n_events=n_events,
                        transform=feats["transform"], features=np.array(feats["features"]), events=np.array(used))
    print(f"  {len(used)} events, valid {valid.sum()}, flooded {label.sum() / max(valid.sum(), 1):.1%}", flush=True)


if __name__ == "__main__":
    for r in sys.argv[1:] or [*TRAIN, *TEST]:
        build(r)
