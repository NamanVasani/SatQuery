import sys
import json
from pathlib import Path

import numpy as np
import pytest
from rasterio.crs import CRS
from rasterio.io import MemoryFile
from rasterio.transform import from_bounds
from rasterio.warp import transform_bounds

sys.path.insert(0, str(Path(__file__).resolve().parent))
from recover_dynamicworld_cog import aligned_window


def test_explicit_final_manifest_retains_protocol_check(tmp_path):
    from recover_dynamicworld_cog import run
    from independent_landcover import sha
    (tmp_path/'protocol.json').write_text('{}')
    manifest = {'protocol_sha256': sha(b'{}'), 'samples': [
        {'dw_id': 'untouched', 'S2_PRODUCT_ID': 'unavailable'}]}
    path = tmp_path/'final-manifest.json'
    path.write_text(json.dumps(manifest))
    catalogue = tmp_path/'catalogue.json'
    catalogue.write_text('{"features": []}')
    with pytest.raises(ValueError, match='No exact matching acquisition'):
        run(tmp_path, catalogue, 'untouched', manifest_name=path.name)
    manifest['protocol_sha256'] = 'changed'
    path.write_text(json.dumps(manifest))
    with pytest.raises(AssertionError):
        run(tmp_path, catalogue, 'untouched', manifest_name=path.name)


@pytest.mark.parametrize("source_epsg", [32631, 32632])
def test_frozen_label_grid_can_cross_utm_zone(source_epsg):
    target = CRS.from_epsg(32632)
    bounds = (229000, 3781000, 231560, 3783560)
    source = CRS.from_epsg(source_epsg)
    west, south, east, north = transform_bounds(target, source, *bounds)
    with MemoryFile() as memory:
        with memory.open(driver="GTiff", width=300, height=300, count=1, dtype="uint16",
                         crs=source, transform=from_bounds(west-100, south-100, east+100, north+100, 300, 300)) as dataset:
            dataset.write(np.full((1, 300, 300), 1234, dtype="uint16"))
        with memory.open() as dataset:
            raw, valid = aligned_window(dataset, target, from_bounds(*bounds, 256, 256))
            assert raw.shape == valid.shape == (256, 256)
            assert valid.all() and (raw == 1234).all()
            with pytest.raises(ValueError, match="complete frozen crop"):
                aligned_window(dataset, target, from_bounds(0, 0, 2560, 2560, 256, 256))
