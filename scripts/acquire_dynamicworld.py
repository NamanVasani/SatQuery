"""Bounded six-band acquisition for the frozen Dynamic World development manifest."""
import argparse
import asyncio
import json
import re
import sys
import time
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import numpy as np
from rasterio.io import MemoryFile
from rasterio.windows import Window, transform as window_transform, bounds as window_bounds
from rasterio.warp import transform_bounds

from independent_landcover import ROOT, distance, sha, write
from app.config import Settings
from app.cdse import CDSEClient, with_provenance, unpack_processing

MAP = np.array([255, 3, 2, 0, 255, 0, 2, 1, 0, 0, 255], dtype='uint8')
EVAL = '''//VERSION=3
function setup(){return {input:["B02","B03","B04","B08","B11","B12","SCL","dataMask"],output:{bands:8,sampleType:"FLOAT32"}}}
function evaluatePixel(s){return [s.B02,s.B03,s.B04,s.B08,s.B11,s.B12,s.SCL,s.dataMask]}
'''


def tile_markers(tile):
    if not re.fullmatch(r'\d{2}[A-Z]{3}', tile):
        raise ValueError('Invalid MGRS tile')
    # CDSE uses product/GRANULE paths; the public AWS layout uses /tiles/.
    return [f'_T{tile}_', f'/tiles/{int(tile[:2])}/{tile[2]}/{tile[3:]}/']


def matching_acquisition(product, candidate):
    # Reprocessing can change Nxxxx and production date, but not spacecraft,
    # datatake start, relative orbit or MGRS tile.
    pattern = r'(S2[ABC])_MSIL2A_(\d{8}T\d{6})_N\d{4}_(R\d{3})_(T\d{2}[A-Z]{3})_\d{8}T\d{6}(?:\.SAFE)?'
    a, b = re.fullmatch(pattern, product), re.fullmatch(pattern, candidate)
    return a is not None and b is not None and a.groups() == b.groups()


def label_grid(archive, sample):
    raw = archive.read(sample['label_entry'])
    with MemoryFile(raw) as mem, mem.open() as ds:
        if ds.shape != (510, 510) or ds.count != 1 or ds.crs.to_string().lower() != sample['crs'].lower():
            raise ValueError('Unexpected label grid or CRS')
        if not np.allclose([ds.transform.a, ds.transform.e, ds.transform.b, ds.transform.d], [10, -10, 0, 0]):
            raise ValueError('Labels are not on a native north-up 10m grid')
        west, south, east, north = transform_bounds(ds.crs, 'EPSG:4326', *ds.bounds)
        if distance([(west+east)/2, (south+north)/2], sample['centre']) > .1:
            raise ValueError('Label footprint does not match frozen geographic metadata')
        window = Window(127, 127, 256, 256)
        labels = ds.read(1, window=window)
        if labels.max() > 10:
            raise ValueError('Unrecognized label class')
        return labels, window_transform(window, ds.transform), list(window_bounds(window, ds.transform)), ds.crs, sha(raw)


def features(values, labels):
    if values.shape != (8, 256, 256) or labels.shape != (256, 256):
        raise ValueError('Unexpected imagery/label dimensions')
    if not np.issubdtype(labels.dtype, np.integer) or labels.min() < 0 or labels.max() > 10:
        raise ValueError('Unrecognized label values')
    clear = (values[7] > 0) & np.isin(values[6], [4, 5, 6, 7]) & np.isfinite(values).all(axis=0)
    y = np.where(clear, MAP[labels], 255).astype('uint8')
    refl = np.clip(np.nan_to_num(values[:6]), 0, 1).astype('float32')
    _, green, red, nir, swir, _ = refl
    def ratio(a, b):
        return np.divide(a-b, a+b, out=np.zeros_like(a), where=np.abs(a+b) > 1e-6)
    x = np.concatenate([refl, np.stack([ratio(nir, red), ratio(green, nir), ratio(swir, nir)])])
    return x, clear, y


def self_check():
    values = np.full((8, 256, 256), .2, dtype='float32')
    values[6] = 4; values[7] = 1
    labels = np.full((256, 256), 7, dtype='uint8')
    x, clear, y = features(values, labels)
    assert x.shape == (9, 256, 256) and clear.all() and (y == 1).all()
    values[6, :32] = 9; values[0, 32:64] = np.nan; labels[64:96] = 4
    x, clear, y = features(values, labels)
    assert np.isfinite(x).all() and (y[:96] == 255).all()
    assert not clear[:64].any() and clear[64:96].all()
    assert set(MAP.tolist()) == {0, 1, 2, 3, 255}
    markers = tile_markers('43QBF')
    assert any(m in 'creo://eodata/Sentinel-2/MSI/L2A/S2A_MSIL2A_20250314T054241_N0511_R005_T43QBF_20250314T103620.SAFE' for m in markers)
    assert any(m in 's3://sentinel-s2-l2a/tiles/43/Q/BF/2025/3/14/0' for m in markers)
    assert not any(m in 'creo://eodata/L2A_T43QBG_A050796_20250314T054244' for m in markers)
    original = 'S2A_MSIL2A_20190312T031541_N0211_R118_T48PVT_20190312T083550'
    current = 'S2A_MSIL2A_20190312T031541_N0500_R118_T48PVT_20221116T222950.SAFE'
    assert matching_acquisition(original, current)
    assert not matching_acquisition(original, current.replace('R118', 'R119'))
    assert not matching_acquisition(original, current.replace('S2A_', 'S2B_'))
    assert not matching_acquisition(original, current.replace('48PVT', '48PVS'))


async def recover_public(client, out, sample, bounds, crs, day, *, final=False):
    from recover_dynamicworld_cog import run as recover
    key = sha(sample['dw_id'].encode())
    catalogue = out/'data'/(key+'-earthsearch.json')
    if not catalogue.exists():
        response = await client.get('https://earth-search.aws.element84.com/v1/search', params={
            'collections': 'sentinel-2-l2a',
            'bbox': ','.join(map(str, transform_bounds(crs, 'EPSG:4326', *bounds))),
            'datetime': day+'T00:00:00Z/'+day+'T23:59:59Z', 'limit': 100})
        response.raise_for_status()
        write(catalogue, response.json())
    payload = json.loads(catalogue.read_text())
    if type(payload.get('numberMatched')) is not int or not 0 <= payload['numberMatched'] <= 100 or len(payload.get('features', [])) != payload['numberMatched']:
        raise ValueError('Incomplete alternative catalogue; do not replace frozen geography')
    if final:
        recover(out, catalogue, sample['dw_id'], manifest_name='final-manifest.json')
    else:
        recover(out, catalogue, sample['dw_id'])
    return json.loads((out/'data'/(key+'.json')).read_text())


async def run(out, first_only, *, final=False):
    protocol = json.loads((out/'protocol.json').read_text())
    manifest_path = out/('final-manifest.json' if final else 'development-manifest.json')
    manifest = json.loads(manifest_path.read_text())
    assert manifest['protocol_sha256'] == sha((out/'protocol.json').read_bytes())
    assert protocol['archive_sha256'] == sha((out/'Experts_tiles.zip').read_bytes())
    assert manifest['final_test_opened'] is False
    samples = manifest['samples']
    assert len(samples) == (48 if final else 176)
    assert {s['split'] for s in samples} == ({'test'} if final else {'train', 'validation'})
    assert not (final and first_only)
    if first_only:
        samples = [next(s for s in samples if s['split'] == 'train')]
    if not first_only:
        pilot = json.loads((out/'pilot-geography-check.json').read_text())
        if pilot.get('passed') is not True or any(distance(s['centre'], p) < 100 for s in samples for p in pilot['pilot_centres']):
            raise ValueError('Pilot geography exclusion must be verified first')
    destination = out/'data'; destination.mkdir(exist_ok=True)
    config = Settings(_env_file=(ROOT/'backend/.env', ROOT/'backend/API_KEY.env'))
    service = CDSEClient(config)
    rows = []
    async with httpx.AsyncClient(timeout=httpx.Timeout(60, connect=10), trust_env=False) as client:
        with zipfile.ZipFile(out/'Experts_tiles.zip') as archive:
            for sample in samples:
                key = sha(sample['dw_id'].encode())
                record = destination/(key+'.json'); path = destination/(key+'.npz')
                if record.exists():
                    cached = json.loads(record.read_text())
                    if path.exists() and sha(path.read_bytes()) == cached.get('npz_sha256'):
                        rows.append(cached); continue
                    raise ValueError('Cached record is incomplete or changed; do not silently retry')
                started = time.monotonic()
                labels, transform, bounds, crs, label_sha = label_grid(archive, sample)
                stamp = sample['S2_GEE_ID'].split('_')[0]
                product_time = datetime.strptime(stamp, '%Y%m%dT%H%M%S').replace(tzinfo=timezone.utc)
                tile = sample['tile']; markers = tile_markers(tile)
                evaluation = with_provenance(EVAL).replace('if (sample.dataMask &&',
                    'if (('+ ' || '.join('scenes.tiles[i].dataPath.indexOf('+json.dumps(m)+') !== -1' for m in markers)+') && sample.dataMask &&')
                try:
                    catalogue_path = destination/(key+'-catalogue.json')
                    if catalogue_path.exists():
                        catalogue = json.loads(catalogue_path.read_text())
                    else:
                        day = product_time.strftime('%Y-%m-%d')
                        token = await service.token(client)
                        r = await client.post('https://sh.dataspace.copernicus.eu/catalog/v1/search',
                            headers={'Authorization': 'Bearer '+token}, json={'collections': ['sentinel-2-l2a'],
                            'bbox': list(transform_bounds(crs, 'EPSG:4326', *bounds)),
                            'datetime': day+'T00:00:00Z/'+day+'T23:59:59Z', 'limit': 20})
                        if r.status_code != 200:
                            raise RuntimeError('Catalogue HTTP '+str(r.status_code))
                        catalogue = r.json(); write(catalogue_path, catalogue)
                    candidates = [f for f in catalogue.get('features', []) if matching_acquisition(sample['S2_PRODUCT_ID'], f['id'])]
                    if not candidates:
                        if final:
                            row = await recover_public(client, out, sample, bounds, crs, product_time.strftime('%Y-%m-%d'), final=True)
                        else:
                            row = await recover_public(client, out, sample, bounds, crs, product_time.strftime('%Y-%m-%d'))
                        rows.append(row)
                        await asyncio.sleep(.5)
                        continue
                    chosen = max(candidates, key=lambda f: f['id'].rsplit('_', 1)[-1])
                    acquired = datetime.fromisoformat(chosen['properties']['datetime'].replace('Z', '+00:00'))
                    if acquired.date() != product_time.date():
                        raise ValueError('Acquisition date mismatch')
                    start, end = acquired-timedelta(minutes=15), acquired+timedelta(minutes=15)
                    body = {'input': {'bounds': {'bbox': bounds, 'properties': {'crs': f'http://www.opengis.net/def/crs/EPSG/0/{crs.to_epsg()}'}},
                        'data': [{'type': 'sentinel-2-l2a', 'dataFilter': {'timeRange': {'from': start.isoformat(), 'to': end.isoformat()},
                            'maxCloudCoverage': 100, 'mosaickingOrder': 'leastCC'}, 'processing': {'upsampling': 'NEAREST', 'downsampling': 'NEAREST'}}]},
                        'output': {'width': 256, 'height': 256, 'responses': [{'identifier': 'default', 'format': {'type': 'image/tiff'}},
                            {'identifier': 'userdata', 'format': {'type': 'application/json'}}]}, 'evalscript': evaluation}
                    token = await service.token(client)
                    response = await client.post(config.process_url, json=body, headers={'Authorization': 'Bearer '+token, 'Accept': 'multipart/mixed'})
                    if response.status_code != 200:
                        raise RuntimeError('Processing HTTP '+str(response.status_code))
                    raw, provenance = unpack_processing(response, 'image/tiff', 'sentinel-2-l2a', start, end, 'leastCC')
                    if any(not any(m in s.data_path for m in markers) for s in provenance.sources):
                        raise ValueError('Contributing tile does not match annotation imagery')
                    with MemoryFile(raw) as mem, mem.open() as ds:
                        if ds.crs != crs or not ds.transform.almost_equals(transform):
                            raise ValueError('Provider imagery and label grids do not align')
                        values = ds.read()
                    x, clear, y = features(values, labels)
                    np.savez_compressed(path, x=x, clear=clear, y=y)
                    row = {'id': sample['dw_id'], 'split': sample['split'], 'tile': tile,
                        'stratum': sample['stratum'], 'centre': sample['centre'], 'npz_sha256': sha(path.read_bytes()),
                        'label_sha256': label_sha, 'raw_raster_sha256': sha(raw), 'source': provenance.model_dump(mode='json'),
                        'label_product': sample['S2_PRODUCT_ID'], 'valid_pixels': int((y != 255).sum()),
                        'resolved_processing_product': chosen['id'], 'resolved_tile_time': acquired.isoformat(),
                        'class_support': np.bincount(y[y != 255], minlength=4).tolist(), 'seconds': time.monotonic()-started,
                        'transform': list(transform), 'crs': crs.to_string()}
                    (destination/(key+'.tif')).write_bytes(raw)
                    write(record, row); rows.append(row)
                    print('acquired', sample['split'], sample['dw_id'], row['valid_pixels'], flush=True)
                except Exception as exc:
                    # Only a category is recorded: provider bodies and credentials are never evidence.
                    failure = {'id': sample['dw_id'], 'split': sample['split'], 'error': type(exc).__name__,
                        'detail': str(exc) if isinstance(exc, (RuntimeError, ValueError)) else getattr(exc, 'detail', 'Request failed'),
                        'seconds': time.monotonic()-started}
                    suffix = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
                    write(out/(('feasibility-failure-' if first_only else 'acquisition-failure-')+suffix+'.json'), failure)
                    print(json.dumps(failure), flush=True)
                    raise SystemExit(1)
                await asyncio.sleep(.5)
    write(out/('feasibility.json' if first_only else 'dataset.json'), {'script_sha256': sha(Path(__file__).read_bytes()),
          'manifest_sha256': sha(manifest_path.read_bytes()), 'samples': rows, 'final_test_opened': final})


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--first-only', action='store_true')
    parser.add_argument('--self-check', action='store_true')
    args = parser.parse_args(); self_check()
    if not args.self_check:
        if args.output is None:
            parser.error('--output required')
        asyncio.run(run(args.output, args.first_only))
