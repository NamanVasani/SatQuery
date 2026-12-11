"""Find which Sentinel-2 date the AgriFieldNet chip imagery comes from (correlate B04 with Earth Search scenes)."""

import sys, httpx, numpy as np, rasterio
from rasterio.warp import transform
from rasterio.windows import from_bounds

chip = sys.argv[1]
with rasterio.open(chip) as d:
    ref = d.read(1).astype(float)
    b = d.bounds
    crs = d.crs
lon, lat = transform(crs, "EPSG:4326", [(b.left + b.right) / 2], [(b.top + b.bottom) / 2])
body = {
    "collections": ["sentinel-2-l2a"],
    "intersects": {"type": "Point", "coordinates": [lon[0], lat[0]]},
    "datetime": sys.argv[2],
    "limit": 200,
    "query": {"eo:cloud_cover": {"lt": 20}},
}
feats = httpx.post("https://earth-search.aws.element84.com/v1/search", json=body, timeout=60).json()[
    "features"
]
res = []
for f in feats:
    with rasterio.open(f["assets"]["red"]["href"]) as d:
        if d.crs != crs:
            continue
        w = from_bounds(*b, transform=d.transform)
        a = d.read(1, window=w, out_shape=ref.shape, out_dtype="float32")
    m = (a > 0) & (ref > 0)
    if m.sum() < 1000:
        continue
    r = np.corrcoef(a[m], ref[m])[0, 1]
    res.append((r, f["id"]))
    print(f["id"], round(r, 3), flush=True)
print("BEST", sorted(res)[-3:])
