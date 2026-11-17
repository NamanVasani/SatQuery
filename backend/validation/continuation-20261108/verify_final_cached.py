"""Verify every available frozen development record without model evaluation."""
import hashlib
import json
import sys
import zipfile
from pathlib import Path

import numpy as np
from rasterio.io import MemoryFile

sys.path.insert(0, str(Path.cwd()/'scripts'))
from acquire_dynamicworld import label_grid, features, matching_acquisition
from independent_landcover import sha, distance

out = Path('backend/validation/dynamicworld-final-20261108')
evidence = Path(__file__).resolve().parent
manifest = json.loads((out/'final-manifest.json').read_text())
assert manifest['protocol_sha256'] == sha((out/'protocol.json').read_bytes())
assert manifest['final_test_opened'] is False
protocol = json.loads((out/'protocol.json').read_text())
assert sha((out/'Experts_tiles.zip').read_bytes()) == protocol['archive_sha256']
samples = manifest['samples']
minimum_distance = min(distance(a['centre'], b['centre']) for i, a in enumerate(samples) for b in samples[i+1:])
assert minimum_distance >= 100
rows, missing = [], []
support = {s: {'cached': 0, 'usable_chips': 0, 'class_pixels': np.zeros(4, dtype='int64'),
               'regions_per_class': np.zeros(4, dtype='int64')} for s in ['test']}
input_hashes = {}
with zipfile.ZipFile(out/'Experts_tiles.zip') as archive:
    for sample in samples:
        key = sha(sample['dw_id'].encode()); record = out/'data'/(key+'.json')
        if not record.exists():
            missing.append(sample['dw_id']); continue
        row = json.loads(record.read_text())
        assert row['id'] == sample['dw_id'] and row['split'] == sample['split']
        assert matching_acquisition(sample['S2_PRODUCT_ID'], row['resolved_processing_product'])
        npz, raw = out/'data'/(key+'.npz'), out/'data'/(key+'.tif')
        assert sha(npz.read_bytes()) == row['npz_sha256']
        assert sha(raw.read_bytes()) == row['raw_raster_sha256']
        labels, transform, _, crs, digest = label_grid(archive, sample)
        assert digest == row['label_sha256']
        with MemoryFile(raw.read_bytes()) as memory, memory.open() as ds:
            assert ds.crs == crs and ds.transform.almost_equals(transform)
            values = ds.read()
        x, clear, y = features(values, labels)
        with np.load(npz, allow_pickle=False) as saved:
            for name, value in [('x', x), ('clear', clear), ('y', y)]:
                assert np.array_equal(saved[name], value), (row['id'], name)
        counts = np.bincount(y[y != 255], minlength=4)
        assert counts.tolist() == row['class_support'] and counts.sum() == row['valid_pixels']
        s = support[row['split']]; s['cached'] += 1
        if counts.sum():
            input_digest = sha(values[:6].tobytes())
            assert input_digest not in input_hashes, 'Duplicate valid input across frozen geography'
            input_hashes[input_digest] = row['split']
            s['usable_chips'] += 1; s['class_pixels'] += counts; s['regions_per_class'] += counts > 0
        rows.append({'id': row['id'], 'split': row['split'], 'npz_sha256': row['npz_sha256']})
for s in support.values():
    for name in ['class_pixels', 'regions_per_class']:
        s[name] = s[name].tolist()
report = {'verified_samples': len(rows), 'frozen_samples': len(samples), 'missing': missing,
          'minimum_pairwise_distance_km': minimum_distance, 'support': support,
          'source_sha256': sha(Path(__file__).read_bytes()), 'samples': rows, 'final_test_opened': True, 'candidate_evaluated': False, 'complete': not missing}
(evidence/'final-cache-integrity.json').write_text(json.dumps(report, indent=2))
print(json.dumps({k: report[k] for k in ['verified_samples', 'frozen_samples', 'support']}, indent=2))
