"""Step 1: download the free source data for the sample regions.

    FLOOD_DATA_DIR=/some/scratch python -m ml.flood_risk.download

Writes everything under FLOOD_DATA_DIR/raw and a manifest with SHA-256 checksums.
Downloads are cached: running it again only fetches what is missing.
HAND (30 m) and ESA WorldCover (10 m) tiles are large, so they are not downloaded
whole: features.py reads their built-in reduced-resolution overviews over HTTP.
Global Flood Database event zips are stored uncompressed, so features.py also reads
only the region windows of each event over HTTP (no 4 GB download).
"""

import hashlib
import json
import math
import re
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import rasterio

from .config import NET_THREADS, RAW_DIR, REGIONS, SOURCES

UA = {"User-Agent": "flood-risk-research-script"}


def fetch(url, dest):
    """Download url to dest unless it is already there."""
    if dest.exists() and dest.stat().st_size > 0:
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    req = urllib.request.Request(url, headers=UA)
    try:
        with urllib.request.urlopen(req, timeout=300) as r, open(tmp, "wb") as f:
            while chunk := r.read(1 << 20):
                f.write(chunk)
    except urllib.error.HTTPError as e:
        if e.code in (403, 404):  # tile over the sea: no file
            return None
        raise
    tmp.rename(dest)
    return dest


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def overlaps(a, b):
    return a[0] < b[2] and a[2] > b[0] and a[1] < b[3] and a[3] > b[1]


def gfd_events():
    """List every Global Flood Database event and keep those touching a region."""
    index_path = RAW_DIR / "gfd_index.json"
    if not index_path.exists():
        listing = urllib.request.urlopen(urllib.request.Request(SOURCES["gfd"], headers=UA)).read().decode()
        keys = re.findall("<Key>(.*?)</Key>", listing)

        def bounds(key):
            path = f"/vsizip//vsicurl/{SOURCES['gfd']}{key}/{key[:-4]}.tif"
            try:
                with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR"), rasterio.open(path) as d:
                    return {"key": key, "bounds": list(d.bounds), "bands": list(d.descriptions)}
            except Exception as e:  # a broken event file is skipped, not fatal
                return {"key": key, "error": str(e)[:200]}

        with ThreadPoolExecutor(NET_THREADS) as pool:
            index = list(pool.map(bounds, keys))
        RAW_DIR.mkdir(parents=True, exist_ok=True)
        index_path.write_text(json.dumps(index))
    index = json.loads(index_path.read_text())
    keep = []
    for ev in index:
        if "bounds" not in ev:
            continue
        hits = [r for r, cfg in REGIONS.items() if overlaps(ev["bounds"], cfg["bbox"])]
        if hits:
            keep.append({**ev, "regions": hits})
    return keep


def one_degree_tiles(bbox):
    w, s, e, n = bbox
    for lat in range(math.floor(s), math.ceil(n)):
        for lon in range(math.floor(w), math.ceil(e)):
            yield lat, lon


def dem_name(lat, lon, res="30"):
    ns = f"N{lat:02d}" if lat >= 0 else f"S{-lat:02d}"
    ew = f"E{lon:03d}" if lon >= 0 else f"W{-lon:03d}"
    return f"Copernicus_DSM_COG_{res}_{ns}_00_{ew}_00"


def main():
    jobs = []
    events = gfd_events()
    (RAW_DIR / "gfd_events_used.json").write_text(json.dumps(events, indent=1))
    seen = set()
    for cfg in REGIONS.values():
        for lat, lon in one_degree_tiles(cfg["bbox"]):
            dem = dem_name(lat, lon)
            if dem in seen:
                continue
            seen.add(dem)
            d90 = dem_name(lat, lon, "30")
            jobs.append((f"{SOURCES['dem']}{d90}_DEM/{d90}_DEM.tif", RAW_DIR / "dem" / f"{d90}_DEM.tif"))
    jobs.append((SOURCES["rivers"], RAW_DIR / "rivers" / "HydroRIVERS_v10_as_shp.zip"))
    jobs.append((SOURCES["rain"], RAW_DIR / "clim" / "wc2.1_5m_prec.zip"))

    with ThreadPoolExecutor(NET_THREADS) as pool:
        done = list(pool.map(lambda j: (j[0], fetch(*j)), jobs))
    manifest = []
    for url, path in done:
        if path is not None:
            manifest.append(
                {
                    "url": url,
                    "file": str(path.relative_to(RAW_DIR)),
                    "bytes": path.stat().st_size,
                    "sha256": sha256(path),
                }
            )
    (RAW_DIR / "manifest.json").write_text(json.dumps(manifest, indent=1))
    total = sum(m["bytes"] for m in manifest)
    print(f"{len(manifest)} files, {total / 1e9:.2f} GB, {len(events)} flood events")


if __name__ == "__main__":
    main()
