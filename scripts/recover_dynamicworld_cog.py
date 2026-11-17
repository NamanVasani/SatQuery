"""Recover one frozen acquisition from public COGs when CDSE lacks that tile.

Reads windows only, with no authentication, no automatic retries or new locations.
"""
import argparse
import json
import time
import zipfile
from pathlib import Path
from urllib.parse import urlparse

import numpy as np
import rasterio
from rasterio.enums import Resampling
from rasterio.io import MemoryFile
from rasterio.vrt import WarpedVRT
from rasterio.transform import array_bounds
from rasterio.warp import transform_bounds

from acquire_dynamicworld import label_grid, features, matching_acquisition
from independent_landcover import sha, write


def aligned_window(dataset, crs, transform):
    if dataset.crs is None or dataset.count != 1:
        raise ValueError('Alternative acquisition CRS/bands mismatch')
    bounds = transform_bounds(crs, dataset.crs, *array_bounds(256, 256, transform))
    west, south, east, north = dataset.bounds
    if bounds[0] < west or bounds[1] < south or bounds[2] > east or bounds[3] > north:
        raise ValueError('Acquisition does not cover the complete frozen crop')
    # Expert labels can use the neighbouring UTM zone; keep their frozen grid.
    with WarpedVRT(dataset, crs=crs, transform=transform, width=256, height=256,
                   resampling=Resampling.nearest) as aligned:
        return aligned.read(1), aligned.read_masks(1) > 0


def run(out, catalogue, identifier, *, manifest_name='development-manifest.json'):
    started = time.monotonic()
    manifest = json.loads((out/manifest_name).read_text())
    assert manifest['protocol_sha256'] == sha((out/'protocol.json').read_bytes())
    sample = next(s for s in manifest['samples'] if s['dw_id'] == identifier)
    key = sha(identifier.encode()); folder = out/'data'
    if (folder/(key+'.json')).exists():
        raise ValueError('Refusing to overwrite an acquired chip')
    candidates = [f for f in json.loads(catalogue.read_text())['features']
                  if matching_acquisition(sample['S2_PRODUCT_ID'], f['properties'].get('s2:product_uri', ''))]
    if not candidates:
        raise ValueError('No exact matching acquisition in alternative catalogue')
    # Prefer the exact historical baseline used by the human annotator.
    exact = [f for f in candidates if f['properties']['s2:product_uri'].removesuffix('.SAFE') == sample['S2_PRODUCT_ID']]
    item = max(exact or candidates, key=lambda f: f['properties']['s2:product_uri'].rsplit('_', 1)[-1])
    with zipfile.ZipFile(out/'Experts_tiles.zip') as z:
        labels, transform, bounds, crs, label_sha = label_grid(z, sample)
    bands = []; masks = []; assets = []
    with rasterio.Env(GDAL_HTTP_TIMEOUT='30', GDAL_HTTP_MAX_RETRY='0', GDAL_DISABLE_READDIR_ON_OPEN='EMPTY_DIR',
                      CPL_VSIL_CURL_ALLOWED_EXTENSIONS='.tif', GDAL_CACHEMAX=64*1024*1024):
        for name in ['blue', 'green', 'red', 'nir', 'swir16', 'swir22', 'scl']:
            asset = item['assets'][name]; url = urlparse(asset['href'])
            if url.scheme != 'https' or url.hostname != 'sentinel-cogs.s3.us-west-2.amazonaws.com':
                raise ValueError('Unexpected public raster host')
            with rasterio.open(asset['href']) as ds:
                raw, valid = aligned_window(ds, crs, transform)
                masks.append(valid)
                info = asset['raster:bands'][0]
                if name == 'scl':
                    values = raw.astype('float32')
                else:
                    scale, offset = info['scale'], info['offset']
                    if scale != .0001 or offset not in (0, -.1):
                        raise ValueError('Unsupported reflectance scale/offset')
                    values = raw.astype('float32')*scale+offset
                bands.append(values)
                assets.append({'band': name, 'url': asset['href'], 'aligned_window_sha256': sha(raw.tobytes()),
                               'source_crs': ds.crs.to_string(), 'raster_metadata': info})
    values = np.stack(bands+[np.all(masks, axis=0).astype('float32')])
    with MemoryFile() as mem:
        with mem.open(driver='GTiff', width=256, height=256, count=8, dtype='float32', crs=crs, transform=transform) as ds:
            ds.write(values)
        raw_tif = mem.read()
    x, clear, y = features(values, labels)
    path = folder/(key+'.npz'); np.savez_compressed(path, x=x, clear=clear, y=y)
    (folder/(key+'.tif')).write_bytes(raw_tif)
    row = {'id': identifier, 'split': sample['split'], 'tile': sample['tile'], 'stratum': sample['stratum'],
           'centre': sample['centre'], 'npz_sha256': sha(path.read_bytes()), 'label_sha256': label_sha,
           'raw_raster_sha256': sha(raw_tif), 'source': {'collection': 'sentinel-2-l2a', 'provider': 'Earth Search / public Sentinel COGs',
           'catalogue_sha256': sha(catalogue.read_bytes()), 'item_id': item['id'], 'assets': assets,
           'description': 'Derived native-grid raster windows; window hashes are not hashes of the full remote assets.'},
           'label_product': sample['S2_PRODUCT_ID'], 'resolved_processing_product': item['properties']['s2:product_uri'],
           'resolved_tile_time': item['properties']['datetime'], 'valid_pixels': int((y != 255).sum()),
           'class_support': np.bincount(y[y != 255], minlength=4).tolist(), 'seconds': time.monotonic()-started,
           'transform': list(transform), 'crs': crs.to_string()}
    write(folder/(key+'.json'), row)
    print('Recovered exact acquisition', identifier, row['valid_pixels'], 'valid pixels', flush=True)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output', type=Path, required=True); p.add_argument('--catalogue', type=Path, required=True)
    p.add_argument('--id', required=True); args = p.parse_args()
    run(args.output, args.catalogue, args.id)
