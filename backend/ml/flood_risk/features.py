"""Step 2: turn the raw data into one feature grid per region (about 1 km cells).

    FLOOD_DATA_DIR=/some/scratch python -m ml.flood_risk.features

Output: FLOOD_DATA_DIR/features/<region>.npz with
  X (features x rows x cols), label, flood_events, valid, and the grid transform.
"""

import json
import math
import zipfile
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import rasterio

from rasterio.features import rasterize
from rasterio.transform import from_origin
from rasterio.warp import Resampling, reproject
from scipy import ndimage

from .config import (
    CELL_DEG,
    FEATURE_DIR,
    NET_THREADS,
    FLOOD_FRACTION_LABEL,
    PERMANENT_WATER_MAX,
    RAW_DIR,
    REGIONS,
    SOURCES,
)

FEATURES = [
    "elevation_m",
    "slope_deg",
    "relief_5km_m",
    "hand_mean_m",
    "hand_low_share",
    "river_distance_km",
    "big_river_distance_km",
    "river_upstream_area_log10_km2",
    "monsoon_rain_mm",
    "cropland_share",
    "built_share",
    "tree_share",
    "wetland_share",
]
WGS84 = "EPSG:4326"
HAND_LOW_M = 5.0
MAX_RIVER_KM = 150.0  # distances are capped (no big river in the region = 150 km)
WORLDCOVER = {"tree_share": [10], "cropland_share": [40], "built_share": [50], "wetland_share": [90, 95]}


# v2: broad-scale relief, derived from the elevation grid when training (no new download).
# Big floodplains (Bihar's Kosi/Ganga) flood far from big rivers, but they are the lowest ground
# for tens of kilometres around; these four inputs describe exactly that.
BROAD_RELIEF = (
    ("relief_27km_m", 25, "min"),
    ("below_mean_27km_m", 25, "mean"),
    ("relief_55km_m", 51, "min"),
    ("below_mean_55km_m", 51, "mean"),
)


def add_broad_relief(X: np.ndarray, features: list[str]) -> tuple[np.ndarray, list[str]]:
    """Append BROAD_RELIEF layers to a (features, rows, cols) stack. Sea/no-data counts as 0 m for the mean."""
    elev = X[features.index("elevation_m")]
    high = np.nan_to_num(elev, nan=9999.0)
    sea_level = np.nan_to_num(elev, nan=0.0)
    layers = []
    for _, size, kind in BROAD_RELIEF:
        if kind == "min":
            layers.append(elev - ndimage.minimum_filter(high, size=size))
        else:
            layers.append(elev - ndimage.uniform_filter(sea_level, size=size))
    return np.concatenate([X, np.stack(layers).astype("float32")]), features + [n for n, _, _ in BROAD_RELIEF]


def grid(bbox, cell=CELL_DEG):
    w, s, e, n = bbox
    width, height = round((e - w) / cell), round((n - s) / cell)
    return from_origin(w, n, cell, cell), (height, width)


def warp_into(dst, transform, src_arr, src_transform, src_crs, resampling, src_nodata=None):
    """Reproject one source array into dst (NaN = not yet filled), filling only gaps."""
    tmp = np.full(dst.shape, np.nan, dtype="float32")
    reproject(
        src_arr.astype("float32"),
        tmp,
        src_transform=src_transform,
        src_crs=src_crs,
        src_nodata=src_nodata,
        dst_transform=transform,
        dst_crs=WGS84,
        dst_nodata=np.nan,
        resampling=resampling,
    )
    fill = np.isnan(dst) & ~np.isnan(tmp)
    dst[fill] = tmp[fill]


def tiles(bbox):
    w, s, e, n = bbox
    for lat in range(math.floor(s), math.ceil(n)):
        for lon in range(math.floor(w), math.ceil(e)):
            yield lat, lon


def tile_name(lat, lon, res):
    return f"Copernicus_DSM_COG_{res}_N{lat:02d}_00_E{lon:03d}_00"


def terrain(bbox, transform, shape):
    """Elevation and slope from Copernicus DEM 90 m (downloaded tiles)."""
    elev = np.full(shape, np.nan, "float32")
    slope = np.full(shape, np.nan, "float32")
    for lat, lon in tiles(bbox):
        path = RAW_DIR / "dem" / f"{tile_name(lat, lon, '30')}_DEM.tif"
        if not path.exists():
            continue  # sea tile
        with rasterio.open(path) as d:
            z = d.read(1).astype("float32")
            t = d.transform
            dy = abs(t.e) * 111_320.0
            dx = t.a * 111_320.0 * math.cos(math.radians(lat + 0.5))
            gy, gx = np.gradient(z, dy, dx)
            s = np.degrees(np.arctan(np.hypot(gx, gy)))
            warp_into(elev, transform, z, t, d.crs, Resampling.average)
            warp_into(slope, transform, s, t, d.crs, Resampling.average)
    return elev, slope


def hand(bbox, transform, shape):
    """Height Above Nearest Drainage (ASF Global HAND, 30 m) read from its 8x overview."""
    fine_t, fine_shape = grid(bbox, CELL_DEG / 4)
    fine = np.full(fine_shape, np.nan, "float32")
    for lat, lon in tiles(bbox):
        url = f"/vsicurl/{SOURCES['hand']}{tile_name(lat, lon, '10')}_HAND.tif"
        try:
            with (
                rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR"),
                rasterio.open(url, overview_level=2) as d,
            ):
                a = d.read(1).astype("float32")
                warp_into(fine, fine_t, a, d.transform, d.crs, Resampling.average)
        except rasterio.errors.RasterioIOError:
            continue  # no tile (sea)
    h, w = shape
    blocks = fine[: h * 4, : w * 4].reshape(h, 4, w, 4)
    with np.errstate(invalid="ignore"):
        mean = np.nanmean(blocks, axis=(1, 3))
        low = np.nanmean(
            (blocks < HAND_LOW_M).astype("float32") + np.where(np.isnan(blocks), np.nan, 0), axis=(1, 3)
        )
    return mean.astype("float32"), low.astype("float32")


def rivers(bbox, transform, shape, lat_mid):
    """Distance to rivers (HydroRIVERS v1.0) and size of the nearest river."""
    import shapefile  # pyshp (training only)

    zpath = RAW_DIR / "rivers" / "HydroRIVERS_v10_as_shp.zip"
    w, s, e, n = bbox
    with zipfile.ZipFile(zpath) as z:
        base = [m for m in z.namelist() if m.endswith(".shp")][0][:-4]
        r = shapefile.Reader(shp=z.open(base + ".shp"), dbf=z.open(base + ".dbf"), shx=z.open(base + ".shx"))
        fields = [f[0] for f in r.fields[1:]]
        i_up, i_dis = fields.index("UPLAND_SKM"), fields.index("DIS_AV_CMS")
        any_geoms, big_geoms, up_geoms = [], [], []
        for sr in r.iterShapeRecords():
            bx = sr.shape.bbox
            if bx[2] < w or bx[0] > e or bx[3] < s or bx[1] > n:
                continue
            up, dis = sr.record[i_up], sr.record[i_dis]
            if up < 100:  # ignore tiny streams (<100 km2 upstream)
                continue
            geom = sr.shape.__geo_interface__
            any_geoms.append(geom)
            up_geoms.append((geom, math.log10(up)))
            if dis >= 300:  # big river: >= 300 m3/s mean flow
                big_geoms.append(geom)
    cell_y = CELL_DEG * 111.32
    cell_x = cell_y * math.cos(math.radians(lat_mid))

    def dist(geoms):
        if not geoms:
            return np.full(shape, MAX_RIVER_KM, "float32")
        m = rasterize(geoms, out_shape=shape, transform=transform, all_touched=True)
        d = ndimage.distance_transform_edt(m == 0, sampling=(cell_y, cell_x))
        return np.minimum(d, MAX_RIVER_KM).astype("float32")

    up_r = rasterize(
        sorted(up_geoms, key=lambda g: g[1]),
        out_shape=shape,
        transform=transform,
        all_touched=True,
        fill=0,
        dtype="float32",
    )
    up_near = ndimage.maximum_filter(up_r, size=5)  # biggest river within ~2 km
    return dist(any_geoms), dist(big_geoms), up_near


def monsoon_rain(transform, shape):
    """June-September mean rainfall (WorldClim 2.1, 1970-2000)."""
    out = np.zeros(shape, "float32")
    zpath = RAW_DIR / "clim" / "wc2.1_5m_prec.zip"
    for month in (6, 7, 8, 9):
        name = f"wc2.1_5m_prec_{month:02d}.tif"
        with rasterio.open(f"/vsizip/{zpath}/{name}") as d:
            a = d.read(1).astype("float32")
            a[a == d.nodata] = np.nan
            tmp = np.full(shape, np.nan, "float32")
            warp_into(tmp, transform, a, d.transform, d.crs, Resampling.bilinear)
            out += tmp
    return fill_nearest(out)


def fill_nearest(a):
    """Fill NaN cells (coast gaps of the ~9 km rain grid) with the nearest valid value."""
    bad = np.isnan(a)
    if not bad.any() or bad.all():
        return a
    idx = ndimage.distance_transform_edt(bad, return_distances=False, return_indices=True)
    return a[tuple(idx)]


def worldcover(bbox, transform, shape):
    """Land-cover shares per cell (ESA WorldCover 2021 v200) from its 8x overview (80 m)."""
    out = {k: np.full(shape, np.nan, "float32") for k in WORLDCOVER}
    w, s, e, n = bbox
    for lat in range(math.floor(s / 3) * 3, math.ceil(n / 3) * 3, 3):
        for lon in range(math.floor(w / 3) * 3, math.ceil(e / 3) * 3, 3):
            url = f"/vsicurl/{SOURCES['worldcover']}ESA_WorldCover_10m_2021_v200_N{lat:02d}E{lon:03d}_Map.tif"
            try:
                with (
                    rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR"),
                    rasterio.open(url, overview_level=2) as d,
                ):
                    # read only the part overlapping this region
                    win = rasterio.windows.from_bounds(
                        max(w, lon), max(s, lat), min(e, lon + 3), min(n, lat + 3), d.transform
                    )
                    win = win.round_offsets().round_lengths()
                    a = d.read(1, window=win)
                    t = d.window_transform(win)
                    for key, classes in WORLDCOVER.items():
                        share = np.isin(a, classes).astype("float32")
                        share[a == 0] = np.nan
                        warp_into(out[key], transform, share, t, d.crs, Resampling.average)
            except rasterio.errors.RasterioIOError:
                continue
    return out


def _event_window(region, key):
    """Read the flooded and permanent-water bands of one event inside the region (None if outside)."""
    # The event zips are stored uncompressed, so GDAL reads just the region's tiles over HTTP.
    url = f"/vsizip//vsicurl/{SOURCES['gfd']}{key}/{key[:-4]}.tif"
    env = dict(
        GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR",
        GDAL_HTTP_MAX_RETRY="5",
        GDAL_HTTP_RETRY_DELAY="3",
        CPL_VSIL_CURL_CHUNK_SIZE="2097152",
    )
    with rasterio.Env(**env), rasterio.open(url) as d:
        bands = list(d.descriptions)
        w, s, e, n = REGIONS[region]["bbox"]
        win = rasterio.windows.from_bounds(w, s, e, n, d.transform).intersection(
            rasterio.windows.Window(0, 0, d.width, d.height)
        )
        win = win.round_offsets().round_lengths()
        if win.width < 1 or win.height < 1:
            return None
        f, p = d.read([bands.index("flooded") + 1, bands.index("jrc_perm_water") + 1], window=win).astype(
            "float32"
        )
        return f, p, d.window_transform(win)


def flood_labels(region, transform, shape):
    """Max flooded share over all Global Flood Database events touching the region."""
    events = [
        ev for ev in json.loads((RAW_DIR / "gfd_events_used.json").read_text()) if region in ev["regions"]
    ]
    max_flood = np.zeros(shape, "float32")
    n_events = np.zeros(shape, "int16")
    perm = np.zeros(shape, "float32")
    used = []
    with ThreadPoolExecutor(NET_THREADS) as pool:
        windows = pool.map(lambda ev: (ev["key"], _event_window(region, ev["key"])), events)
        for key, got in windows:
            if got is None:
                continue
            f, p, t = got
            fl = np.zeros(shape, "float32")
            pw = np.zeros(shape, "float32")
            # NaN (outside the mapped area) is ignored by average resampling; still-empty cells become 0.
            reproject(
                f,
                fl,
                src_transform=t,
                src_crs=WGS84,
                dst_transform=transform,
                dst_crs=WGS84,
                resampling=Resampling.average,
            )
            reproject(
                p,
                pw,
                src_transform=t,
                src_crs=WGS84,
                dst_transform=transform,
                dst_crs=WGS84,
                resampling=Resampling.average,
            )
            fl = np.nan_to_num(fl)
            if fl.max() <= 0:
                continue
            used.append(key)
            perm = np.maximum(perm, np.nan_to_num(pw))
            max_flood = np.maximum(max_flood, fl)
            n_events += (fl >= FLOOD_FRACTION_LABEL).astype("int16")
            print(f"  {region}: {len(used)} events with flooding", flush=True)
    return max_flood, n_events, perm, used


def build(region):
    cfg = REGIONS[region]
    bbox = cfg["bbox"]
    transform, shape = grid(bbox)
    lat_mid = (bbox[1] + bbox[3]) / 2
    print(region, shape, flush=True)
    elev, slope = terrain(bbox, transform, shape)
    relief = elev - ndimage.minimum_filter(np.nan_to_num(elev, nan=9999.0), size=5)
    hand_mean, hand_low = hand(bbox, transform, shape)
    d_any, d_big, up = rivers(bbox, transform, shape, lat_mid)
    rain = monsoon_rain(transform, shape)
    lc = worldcover(bbox, transform, shape)
    cache = FEATURE_DIR / f"labels_{region}.npz"
    if cache.exists():
        z = np.load(cache)
        max_flood, n_events, perm, used = z["max_flood"], z["n_events"], z["perm"], list(z["used"])
    else:
        max_flood, n_events, perm, used = flood_labels(region, transform, shape)
        FEATURE_DIR.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(cache, max_flood=max_flood, n_events=n_events, perm=perm, used=np.array(used))
    cols = {
        "elevation_m": elev,
        "slope_deg": slope,
        "relief_5km_m": relief,
        "hand_mean_m": hand_mean,
        "hand_low_share": hand_low,
        "river_distance_km": d_any,
        "big_river_distance_km": d_big,
        "river_upstream_area_log10_km2": up,
        "monsoon_rain_mm": rain,
        **lc,
    }
    X = np.stack([cols[k] for k in FEATURES]).astype("float32")
    land = ~np.isnan(elev) & ~np.isnan(hand_mean) & ~np.isnan(lc["tree_share"]) & ~np.isnan(rain)
    valid = land & (perm < PERMANENT_WATER_MAX)
    label = (max_flood >= FLOOD_FRACTION_LABEL) & valid
    FEATURE_DIR.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        FEATURE_DIR / f"{region}.npz",
        X=X,
        label=label,
        flood_share=max_flood,
        flood_events=n_events,
        valid=valid,
        transform=np.array(transform[:6]),
        features=np.array(FEATURES),
        events=np.array(used),
    )
    print(
        f"  valid cells {valid.sum()}, flooded {label.sum()} ({label.sum() / max(valid.sum(), 1):.1%}), events {len(used)}",
        flush=True,
    )


if __name__ == "__main__":
    import sys

    for r in sys.argv[1:] or REGIONS:
        build(r)
