"""Tiny GeoTIFF bytes for model tests."""

import numpy as np
from rasterio.io import MemoryFile
from rasterio.transform import from_origin


def raster(value, shift=0, transparent=False):
    with MemoryFile() as memory:
        with memory.open(driver="GTiff", width=4, height=4, count=4, dtype="uint8", crs="EPSG:4326", transform=from_origin(70+shift, 23, .001, .001)) as ds:
            values = np.full((4, 4, 4), value, dtype="uint8")
            values[3] = 0 if transparent else 255
            ds.write(values)
        return memory.read()
