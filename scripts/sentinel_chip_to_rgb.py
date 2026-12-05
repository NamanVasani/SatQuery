"""Convert a cached 8-band Sentinel-2 L2A chip to an 8-bit RGB GeoTIFF for the upload demo.

Input bands: B02, B03, B04, B08, B11, B12, SCL, dataMask (as fetched from CDSE by
scripts/prepare_dynamicworld.py). Output keeps the CRS and transform, uses true
colour B04/B03/B02 with the same 2.5x gain as the land-cover baseline, and turns
the data mask into an alpha band.

Usage: python scripts/sentinel_chip_to_rgb.py INPUT.tif OUTPUT.tif
"""
import sys, numpy as np, rasterio
from rasterio.enums import ColorInterp
src, dst = sys.argv[1], sys.argv[2]
with rasterio.open(src) as r:
    x = r.read(); profile = r.profile
rgb = np.round(np.clip(x[[2, 1, 0]] * 2.5, 0, 1) * 255).astype("uint8")
valid = (x[7] > 0) & np.isfinite(x[:6]).all(0)
alpha = np.where(valid, 255, 0).astype("uint8")
profile.update(count=4, dtype="uint8", nodata=None, photometric="RGB", alpha="YES")
with rasterio.open(dst, "w", **profile) as w:
    w.write(np.concatenate([rgb, alpha[None]]))
    w.colorinterp = [ColorInterp.red, ColorInterp.green, ColorInterp.blue, ColorInterp.alpha]
print(dst, rgb.shape, "valid", round(float(valid.mean()), 3), "max", x[:3].max())
