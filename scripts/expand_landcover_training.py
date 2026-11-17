"""Add preselected training geography, excluding every prior evaluation tile.

prepare reads only imagery/metadata; cache opens training labels after the new
geographic manifest is frozen. Historical final labels are never accessed.
"""
import argparse
import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from independent_landcover import Data, PREFIX, distance, rank, sha, support, transform_bounds, write
from develop_satellite_unet import dense_grid


def scene_screening_eligible(scene_count: int, maximum: int = 100) -> bool:
    """A candidate reference chip must have a nonempty, bounded scene list."""
    return 0 < scene_count <= maximum


async def prepare(args):
    target = args.output/'development-manifest.json'
    if target.exists():
        raise ValueError('Geography already frozen')
    old = json.loads(args.original.read_text())
    parent = json.loads((args.previous/'development-manifest.json').read_text())
    pilot = json.loads(args.pilot.read_text())
    excluded_tiles = {s['tile'].rstrip('/').split('/')[-1] for s in old['samples']} | set(old['historical_tiles'])
    # Only previously published geometry is consulted, never final outcomes/labels.
    excluded_centres = [s['centre'] for s in old['samples']]+[s['centre'] for s in parent['samples']]
    selected, rejected, chosen_centres = [], [], []
    async with Data(args.cache) as data:
        for sample in pilot['samples']:
            red_name = next(n for n in sample['assets'] if '_B04_' in n)
            red = await data.asset(red_name)
            w, s, e, n = transform_bounds(red[2], 'EPSG:4326', *red[4]); excluded_centres.append([(w+e)/2, (s+n)/2])
        for region in ('af', 'as', 'au', 'eu', 'na', 'sa'):
            tiles, _ = await data.listing(PREFIX+f'landcovernet_{region}/data/v1.0/2018/')
            chosen = 0
            for tile in sorted(tiles, key=rank):
                if tile.rstrip('/').split('/')[-1] in excluded_tiles:
                    continue
                chips, _ = await data.listing(tile)
                candidates = sorted(chips, key=rank)[:10]
                dates, _ = await data.listing(candidates[0]+'S2/')
                if not scene_screening_eligible(len(dates)):
                    rejected.append({'tile': tile, 'reason': f'reference chip has {len(dates)} acquisitions; protocol permits 1..100'})
                    continue
                _, first_files = await data.listing(dates[0]); red = await data.asset(next(n for n in first_files if '_B04_' in n))
                w, south, e, north = transform_bounds(red[2], 'EPSG:4326', *red[4]); centre = [(w+e)/2, (south+north)/2]
                if any(distance(centre, c) < 150 for c in excluded_centres+chosen_centres):
                    rejected.append({'tile': tile, 'reason': 'Reference chip within150km of prior geography/new training reference'}); continue
                async def score(date):
                    _, files = await data.listing(date); scl = await data.asset(next(n for n in files if '_SCL_' in n))
                    return float((scl[3]&np.isin(scl[0][0], [4, 5, 6, 7])).mean()), date
                scores = await asyncio.gather(*(score(d) for d in dates))
                date = sorted(scores, key=lambda s: (-s[0], s[1]))[0][1]; stamp = date.rstrip('/').rsplit('_', 1)[1]
                for chip in candidates:
                    dates, _ = await data.listing(chip+'S2/')
                    matching = [d for d in dates if d.rstrip('/').endswith('_'+stamp)]
                    if len(matching) != 1:
                        rejected.append({'chip': chip, 'reason': 'Reference date absent, no substitution'}); continue
                    _, files = await data.listing(matching[0]); red = await data.asset(next(n for n in files if '_B04_' in n))
                    w, south, e, north = transform_bounds(red[2], 'EPSG:4326', *red[4]); cc = [(w+e)/2, (south+north)/2]
                    if any(distance(cc, c) < 100 for c in excluded_centres):
                        rejected.append({'chip': chip, 'reason': 'Actual chip within100km of prior geography'}); continue
                    _, files = await data.listing(chip); label = next(n for n in files if n.endswith('_LC_10m.tif'))
                    selected.append({'region': region, 'tile': tile, 'chip': chip, 'dates': matching,
                        'label': label, 'split': 'train', 'centre': cc, 'bounds_wgs84': [w, south, e, north]})
                chosen_centres.append(centre); chosen += 1
                write(args.output/'selection-progress.json', {'selected': selected, 'rejected': rejected})
                print('Selected new training tile', region, tile, 'totalchips', len(selected), flush=True)
                if chosen == 2:
                    break
            if chosen != 2:
                raise ValueError(f'Insufficient separated {region} tiles; no relaxed geography')
        assert not any(n.endswith('_LC_10m.tif') for n in data.assets), 'Labels read before freeze'
        samples = parent['samples']+selected
        minimum = min(distance(a['centre'], b['centre']) for a in samples if a['split']=='train' for b in samples if b['split']=='validation')
        assert minimum > 100
        write(target, {'at': datetime.now(timezone.utc).isoformat(), 'samples': samples,
            'protocol_sha256': sha((args.output/'protocol.json').read_bytes()),
            'parent_manifest_sha256': sha((args.previous/'development-manifest.json').read_bytes()),
            'geography_verified': True, 'minimum_train_validation_chip_distance_km': minimum,
            'new_training_chips': len(selected), 'new_training_tiles': 12,
            'prior_final_tiles_excluded': True, 'historical_pilot_tiles_excluded': True,
            'geometry_asset_sha256': data.assets, 'excluded': rejected})


async def cache(args):
    target = args.output/'dataset.json'
    if target.exists():
        raise ValueError('Dataset already frozen')
    manifest = json.loads((args.output/'development-manifest.json').read_text())
    assert manifest['protocol_sha256'] == sha((args.output/'protocol.json').read_bytes())
    rows = []; grouped = {'train': {}, 'validation': {}}
    async with Data(args.cache) as data:
        for sample in manifest['samples']:
            _, _, _, meta = await dense_grid(data, sample)
            rows.append(meta); split = sample['split']; tile = sample['tile']
            grouped[split].setdefault(tile, np.zeros(4, dtype='int64')); grouped[split][tile] += meta['class_support']
            print('Cached', split, sample['chip'], meta['class_support'], flush=True)
    assert {s['split'] for s in rows} == {'train', 'validation'}
    supports = {split: support([{'class_support': counts.tolist()} for counts in tiles.values()], split) for split, tiles in grouped.items()}
    parent = json.loads((args.previous/'development-results.json').read_text())
    assert supports['validation'] == parent['support']['validation']
    from independent_landcover import BANDS
    bundles = {'train': set(), 'validation': set()}
    for s in rows:
        names = [next(n for n in data.assets if n.startswith(s['dates'][0]) and '_'+b+'_' in n) for b in BANDS]
        bundles[s['split']].add(tuple(data.assets[n] for n in names))
    assert not bundles['train'] & bundles['validation']
    write(target, {'scope': 'Training expansion dataset metadata, not evaluation outcomes', 'support': supports,
        'samples': rows, 'assets': data.assets, 'final_test_opened': False, 'duplicate_cross_split_bundles': 0})
    print('Frozen dataset support', supports, flush=True)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('stage', choices=['prepare', 'cache'])
    for name in ('output', 'cache', 'previous', 'original', 'pilot'):
        p.add_argument('--'+name, type=Path, required=True)
    args = p.parse_args()
    asyncio.run(asyncio.wait_for(globals()[args.stage](args), timeout=1800))
