"""Stage one exact legacy acquisition; public anonymous SAS stays only in memory."""
import json
import logging
import sys
import time
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import numpy as np
import rasterio
from rasterio.io import MemoryFile

sys.path.insert(0, str(Path.cwd()/'scripts'))
from independent_landcover import sha, write
from acquire_dynamicworld import label_grid, features, matching_acquisition
from recover_dynamicworld_cog import aligned_window

started = time.monotonic()
evidence = Path(__file__).resolve().parent
out = Path('backend/validation/dynamicworld-20261107T0353Z')
identifier = 'dw_32.7325004460_36.8649917791-20170514'
stage = evidence/'planetary-staged'; stage.mkdir(exist_ok=True)
key = sha(identifier.encode())
assert not (stage/(key+'.json')).exists(), 'Preserve earlier staged evidence'
sample = next(s for s in json.loads((out/'development-manifest.json').read_text())['samples'] if s['dw_id'] == identifier)
catalogue = evidence/'planetary-missing-acquisition.json'
items = [f for f in json.loads(catalogue.read_text())['features'] if matching_acquisition(sample['S2_PRODUCT_ID'], f['properties'].get('s2:product_uri', ''))]
assert len(items) == 1
item = items[0]
assert float(item['properties']['s2:processing_baseline']) < 4, 'Only pre-offset legacy calibration is permitted'
with zipfile.ZipFile(out/'Experts_tiles.zip') as archive:
    labels, transform, bounds, crs, label_sha = label_grid(archive, sample)

def signed(client, href):
    parsed = urlsplit(href)
    assert parsed.scheme == 'https' and parsed.hostname == 'sentinel2l2a01.blob.core.windows.net' and not parsed.query
    response = client.get('https://planetarycomputer.microsoft.com/api/sas/v1/sign', params={'href': href})
    if response.status_code != 200:
        raise ValueError('Anonymous signing failed: HTTP '+str(response.status_code))
    result = response.json()['href']; checked = urlsplit(result)
    assert checked.scheme == parsed.scheme and checked.netloc == parsed.netloc and checked.path == parsed.path
    assert checked.query
    return result

logging.getLogger('rasterio').setLevel(logging.CRITICAL)
bands, masks, assets = [], [], []
with httpx.Client(timeout=httpx.Timeout(30, connect=10), trust_env=False) as client:
    response = client.get(signed(client, item['assets']['product-metadata']['href']))
    if response.status_code != 200:
        raise ValueError('Calibration metadata unavailable: HTTP '+str(response.status_code))
    metadata = response.content; tree = ET.fromstring(metadata)
    quantification = [float(e.text) for e in tree.iter() if e.tag.split('}')[-1] == 'BOA_QUANTIFICATION_VALUE']
    offsets = [float(e.text) for e in tree.iter() if e.tag.split('}')[-1] == 'BOA_ADD_OFFSET']
    assert quantification == [10000.] and all(v == 0 for v in offsets)
    special = {e.findtext('SPECIAL_VALUE_TEXT'): int(e.findtext('SPECIAL_VALUE_INDEX'))
               for e in tree.iter() if e.tag.split('}')[-1] == 'Special_Values'}
    assert special == {'NODATA': 0, 'SATURATED': 65535}
    metadata_path = stage/'product-metadata.xml'
    if metadata_path.exists():
        assert metadata_path.read_bytes() == metadata
    else:
        metadata_path.write_bytes(metadata)
    with rasterio.Env(GDAL_HTTP_TIMEOUT='30', GDAL_HTTP_MAX_RETRY='0', GDAL_DISABLE_READDIR_ON_OPEN='EMPTY_DIR',
                      CPL_VSIL_CURL_ALLOWED_EXTENSIONS='.tif', GDAL_CACHEMAX=64*1024*1024):
        for name in ['B02', 'B03', 'B04', 'B08', 'B11', 'B12', 'SCL']:
            href = item['assets'][name]['href']
            try:
                with rasterio.open(signed(client, href)) as ds:
                    raw, valid = aligned_window(ds, crs, transform)
                    assert ds.nodata in (None, 0)
                    valid &= (raw != special['NODATA']) & (raw != special['SATURATED'])
                    source_crs = ds.crs.to_string()
            except rasterio.errors.RasterioIOError:
                raise ValueError('Public raster read failed; signed URI omitted') from None
            masks.append(valid)
            bands.append(raw.astype('float32') if name == 'SCL' else raw.astype('float32')/10000)
            assets.append({'band': name, 'url': href, 'aligned_window_sha256': sha(raw.tobytes()), 'source_crs': source_crs})
values = np.stack(bands+[np.all(masks, axis=0).astype('float32')])
with MemoryFile() as memory:
    with memory.open(driver='GTiff', width=256, height=256, count=8, dtype='float32', crs=crs, transform=transform) as ds:
        ds.write(values)
    raster = memory.read()
x, clear, y = features(values, labels)
npz = stage/(key+'.npz'); np.savez_compressed(npz, x=x, clear=clear, y=y)
(stage/(key+'.tif')).write_bytes(raster)
row = {'id': identifier, 'split': sample['split'], 'tile': sample['tile'], 'stratum': sample['stratum'],
       'centre': sample['centre'], 'npz_sha256': sha(npz.read_bytes()), 'raw_raster_sha256': sha(raster),
       'label_sha256': label_sha, 'label_product': sample['S2_PRODUCT_ID'],
       'resolved_processing_product': item['properties']['s2:product_uri'], 'resolved_tile_time': item['properties']['datetime'],
       'valid_pixels': int((y != 255).sum()), 'class_support': np.bincount(y[y != 255], minlength=4).tolist(),
       'transform': list(transform), 'crs': crs.to_string(), 'seconds': time.monotonic()-started,
       'source': {'collection': 'sentinel-2-l2a', 'provider': 'Microsoft Planetary Computer public archive',
                  'item_id': item['id'], 'assets': assets, 'catalogue_sha256': sha(catalogue.read_bytes()),
                  'calibration_metadata_sha256': sha(metadata), 'reflectance_scale': .0001, 'reflectance_offset': 0,
                  'description': 'Same acquisition, reprocessed legacy baseline; nearest-neighbour frozen label grid. Window hashes are not full asset hashes.'}}
write(stage/(key+'.json'), row)
print('Staged exact acquisition', identifier, row['valid_pixels'], 'valid pixels; no signed URLs saved', flush=True)
