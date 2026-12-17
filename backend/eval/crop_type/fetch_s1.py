"""Read rabi-season Sentinel-1 radar (VV, VH backscatter) for the labelled fields (resumable).

usage (from backend/): python eval/crop_type/fetch_s1.py <series_dir> [<series_dir> ...] <out_dir>

Source: Microsoft Planetary Computer `sentinel-1-rtc` (terrain-corrected gamma0, free, no Copernicus quota).
Per 20 km field block: one orbit track (the one seen most often, so the viewing angle stays the same),
the first pass in each 20-day window of the season (1 Nov - 30 Apr), VV and VH read once over the
fields' extent from the COG's 4x overview (40 m pixels), then sampled at every field (3x3 mean, in dB).
Reads run one at a time with a pause (SATQ_FETCH_PAUSE, default 1 s) to leave bandwidth for the live app.
Output: <out_dir>/s1_<block>.csv with field_id, day, vv_db, vh_db.
"""

import csv
import os
import sys
import time
from datetime import datetime, timezone

import httpx
import numpy as np
import pandas as pd
import rasterio
from rasterio.warp import transform, transform_bounds

STAC = "https://planetarycomputer.microsoft.com/api/stac/v1/search"
SAS = "https://planetarycomputer.microsoft.com/api/sas/v1/token/sentinel-1-rtc"
SEASON_YEAR = 2022
START = datetime(SEASON_YEAR - 1, 11, 1, tzinfo=timezone.utc)
BIN_DAYS = 20
OVERVIEW = 1  # rasterio overview_level 1 = 4x coarser than 10 m
PAUSE = float(os.environ.get("SATQ_FETCH_PAUSE", "1.0"))
ENV = dict(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", GDAL_HTTP_MAX_RETRY="4", GDAL_HTTP_RETRY_DELAY="2")

*series_dirs, out = sys.argv[1:]
os.makedirs(out, exist_ok=True)
fields = pd.concat([pd.read_csv(os.path.join(s, "fields_used.csv")) for s in series_dirs]).drop_duplicates(
    "field_id"
)
print(len(fields), "fields in", fields.blk.nunique(), "blocks", flush=True)
_token = {"value": "", "at": 0.0}


def token():
    if time.time() - _token["at"] > 600:
        _token["value"] = httpx.get(SAS, timeout=30).json()["token"]
        _token["at"] = time.time()
    return _token["value"]


def pick_scenes(bbox):
    body = {
        "collections": ["sentinel-1-rtc"],
        "bbox": bbox,
        "datetime": "2021-11-01/2022-04-30",
        "limit": 200,
    }
    items = httpx.post(STAC, json=body, timeout=60).json()["features"]
    if not items:
        return []
    tracks = pd.Series(
        [(i["properties"]["sat:orbit_state"], i["properties"]["sat:relative_orbit"]) for i in items]
    )
    track = tracks.value_counts().index[0]
    chosen = {}
    for item in sorted(items, key=lambda i: i["properties"]["datetime"]):
        p = item["properties"]
        if (p["sat:orbit_state"], p["sat:relative_orbit"]) != track:
            continue
        day = (datetime.fromisoformat(p["datetime"].replace("Z", "+00:00")) - START).days
        chosen.setdefault(day // BIN_DAYS, (day, item))
    return list(chosen.values())


def sample(href, lons, lats, bbox):
    with rasterio.Env(**ENV), rasterio.open(f"{href}?{token()}", overview_level=OVERVIEW) as d:
        left, bottom, right, top = transform_bounds("EPSG:4326", d.crs, *bbox)
        win = (
            rasterio.windows.from_bounds(left, bottom, right, top, d.transform)
            .round_offsets()
            .round_lengths()
        )
        a = d.read(1, window=win, boundless=True, fill_value=0).astype("float32")
        t = d.window_transform(win)
        xs, ys = transform("EPSG:4326", d.crs, list(lons), list(lats))
    a[a <= 0] = np.nan
    out = np.full(len(xs), np.nan, "float32")
    for k, (x, y) in enumerate(zip(xs, ys)):
        col, row = ~t * (x, y)
        r, c = int(row), int(col)
        patch = a[max(0, r - 1) : r + 2, max(0, c - 1) : c + 2]
        if patch.size and np.isfinite(patch).any():
            out[k] = 10 * np.log10(np.nanmean(patch))
    return out


for blk, g in fields.groupby("blk"):
    path = os.path.join(out, f"s1_{blk}.csv")
    if os.path.exists(path):
        continue
    bbox = [g.lon.min() - 0.003, g.lat.min() - 0.003, g.lon.max() + 0.003, g.lat.max() + 0.003]
    started = time.time()
    try:
        scenes = pick_scenes(bbox)
        rows = []
        for day, item in scenes:
            vv = sample(item["assets"]["vv"]["href"], g.lon, g.lat, bbox)
            time.sleep(PAUSE)
            vh = sample(item["assets"]["vh"]["href"], g.lon, g.lat, bbox)
            time.sleep(PAUSE)
            rows += [(int(f), day, float(a), float(b)) for f, a, b in zip(g.field_id, vv, vh)]
    except Exception as exc:  # resumable: a failed block is tried again on the next run
        print("ERR", blk, repr(exc)[:200], flush=True)
        continue
    with open(path + ".tmp", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["field_id", "day", "vv_db", "vh_db"])
        w.writerows(rows)
    os.replace(path + ".tmp", path)
    print(blk, len(g), "fields", len(scenes), "dates", f"{time.time() - started:.0f}s", flush=True)
print("FINISHED", flush=True)
