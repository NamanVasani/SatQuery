"""Build one row per labelled AgriFieldNet field: majority label, pixel count, centroid lon/lat, chip id."""

import glob, os, sys, csv
from collections import defaultdict, Counter
import numpy as np, rasterio
from rasterio.warp import transform

src = sys.argv[1]
out = sys.argv[2]
acc = defaultdict(lambda: {"labels": Counter(), "xs": [], "ys": [], "crs": None, "chips": set()})
for lab in sorted(glob.glob(os.path.join(src, "*_labels_train_?????.tif"))):
    chip = lab[-9:-4]
    with rasterio.open(lab) as d:
        y = d.read(1)
        tr = d.transform
        crs = d.crs
    with rasterio.open(lab[:-4] + "_field_ids.tif") as d:
        f = d.read(1)
    for fid in np.unique(f[f > 0]):
        m = f == fid
        rr, cc = np.nonzero(m)
        xs, ys = rasterio.transform.xy(tr, rr, cc)
        a = acc[int(fid)]
        a["labels"].update(y[m].tolist())
        a["xs"] += list(xs)
        a["ys"] += list(ys)
        a["crs"] = crs
        a["chips"].add(chip)
with open(out, "w", newline="") as fh:
    w = csv.writer(fh)
    w.writerow(["field_id", "label", "purity", "pixels", "lon", "lat", "utm_epsg", "chips"])
    for fid, a in sorted(acc.items()):
        lab, n = a["labels"].most_common(1)[0]
        tot = sum(a["labels"].values())
        cx, cy = float(np.mean(a["xs"])), float(np.mean(a["ys"]))
        lon, lat = transform(a["crs"], "EPSG:4326", [cx], [cy])
        w.writerow(
            [
                fid,
                lab,
                round(n / tot, 3),
                tot,
                round(lon[0], 6),
                round(lat[0], 6),
                a["crs"].to_epsg(),
                "|".join(sorted(a["chips"])),
            ]
        )
print(len(acc), "fields")
