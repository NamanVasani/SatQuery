"""Serial, no-retry public-raster recovery of the existing frozen development split."""
import asyncio
import json
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path.cwd() / 'scripts'))
from independent_landcover import sha, write
from recover_dynamicworld_cog import run
from acquire_dynamicworld import run as assemble

out = Path('backend/validation/dynamicworld-20261107T0353Z')
evidence = Path(__file__).resolve().parent
manifest = json.loads((out / 'development-manifest.json').read_text())
assert manifest['protocol_sha256'] == sha((out / 'protocol.json').read_bytes())
assert manifest['final_test_opened'] is False
missing = [s for s in manifest['samples'] if not (out / 'data' / (sha(s['dw_id'].encode()) + '.json')).exists()]
assert len(missing) <= 76 and len(manifest['samples']) == 176
assert not (out / 'training-protocol.json').exists()
unavailable = []
with httpx.Client(timeout=httpx.Timeout(30, connect=10), trust_env=False) as client:
    for sample in missing:
        key = sha(sample['dw_id'].encode())
        catalogue = evidence / (key + '-earthsearch.json')
        if not catalogue.exists():
            lon, lat = sample['centre']
            day = sample['dw_id'].rsplit('-', 1)[-1]
            day = day[:4] + '-' + day[4:6] + '-' + day[6:]
            response = client.get('https://earth-search.aws.element84.com/v1/search', params={
                'collections': 'sentinel-2-l2a', 'bbox': f'{lon-.01},{lat-.01},{lon+.01},{lat+.01}',
                'datetime': day+'T00:00:00Z/'+day+'T23:59:59Z', 'limit': 100})
            response.raise_for_status()
            write(catalogue, response.json())
        data = json.loads(catalogue.read_text())
        assert isinstance(data.get('numberMatched'), int) and data['numberMatched'] <= 100
        assert len(data['features']) == data['numberMatched'], 'Catalogue incomplete; stop without replacing geography'
        try:
            run(out, catalogue, sample['dw_id'])
        except ValueError as exc:
            if str(exc) != 'No exact matching acquisition in alternative catalogue':
                raise
            unavailable.append(sample['dw_id'])
            print('Exact acquisition unavailable; retained as blocked:', sample['dw_id'], flush=True)
write(evidence/'public-availability.json', {'unavailable': unavailable, 'final_test_opened': False})
if not unavailable:
    asyncio.run(assemble(out, False))
print('Finished available acquisitions; blocked exact acquisitions:', len(unavailable), flush=True)
