import asyncio
import json
import sys
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from acquire_dynamicworld import recover_public, sha
import recover_dynamicworld_cog
import acquire_dynamicworld


@pytest.mark.parametrize('complete', [True, False])
def test_missing_processing_scene_uses_complete_cached_public_catalogue(tmp_path, monkeypatch, complete):
    (tmp_path/'data').mkdir()
    sample = {'dw_id': 'frozen-sample'}
    calls = []

    def reply(request):
        calls.append(request)
        assert request.url.params['datetime'] == '2019-01-01T00:00:00Z/2019-01-01T23:59:59Z'
        assert request.url.host == 'earth-search.aws.element84.com'
        return httpx.Response(200, json={'numberMatched': 1, 'features': [{}] if complete else []})

    def recover(out, catalogue, identifier):
        assert identifier == sample['dw_id']
        (out/'data'/(sha(identifier.encode())+'.json')).write_text(json.dumps({'id': identifier}))

    monkeypatch.setattr(recover_dynamicworld_cog, 'run', recover)

    async def exercise():
        async with httpx.AsyncClient(transport=httpx.MockTransport(reply)) as client:
            for _ in range(2):
                if complete:
                    assert await recover_public(client, tmp_path, sample, [1, 1, 1.1, 1.1], 'EPSG:4326', '2019-01-01') == {'id': sample['dw_id']}
                else:
                    with pytest.raises(ValueError, match='Incomplete alternative catalogue'):
                        await recover_public(client, tmp_path, sample, [1, 1, 1.1, 1.1], 'EPSG:4326', '2019-01-01')

    asyncio.run(exercise())
    assert len(calls) == 1


def test_cached_missing_scene_can_recover_without_authentication(tmp_path, monkeypatch):
    import zipfile
    from rasterio.crs import CRS

    (tmp_path/'data').mkdir()
    with zipfile.ZipFile(tmp_path/'Experts_tiles.zip', 'w'):
        pass
    protocol = {'archive_sha256': sha((tmp_path/'Experts_tiles.zip').read_bytes())}
    (tmp_path/'protocol.json').write_text(json.dumps(protocol))
    sample = {'dw_id': 'frozen', 'split': 'train', 'S2_GEE_ID': '20190101T000000_x',
              'tile': '31SGT', 'S2_PRODUCT_ID': 'unavailable'}
    samples = [sample]*175 + [{**sample, 'split': 'validation'}]
    (tmp_path/'development-manifest.json').write_text(json.dumps({'samples': samples,
        'protocol_sha256': sha((tmp_path/'protocol.json').read_bytes()), 'final_test_opened': False}))
    (tmp_path/'data'/(sha(b'frozen')+'-catalogue.json')).write_text('{"features": []}')
    monkeypatch.setattr(acquire_dynamicworld, 'label_grid', lambda *_: (None, None, [1, 1, 1.1, 1.1], CRS.from_epsg(4326), 'label-hash'))

    async def forbidden(*_):
        raise AssertionError('Cached public recovery must not request private authentication')

    async def recover(*_):
        return {'id': 'frozen'}

    monkeypatch.setattr(acquire_dynamicworld.CDSEClient, 'token', forbidden)
    monkeypatch.setattr(acquire_dynamicworld, 'recover_public', recover)
    asyncio.run(acquire_dynamicworld.run(tmp_path, True))
    assert json.loads((tmp_path/'feasibility.json').read_text())['samples'] == [{'id': 'frozen'}]


def test_final_cache_uses_separate_manifest_and_marks_labels_opened(tmp_path, monkeypatch):
    import zipfile
    (tmp_path/'data').mkdir()
    with zipfile.ZipFile(tmp_path/'Experts_tiles.zip', 'w'):
        pass
    protocol = {'archive_sha256': sha((tmp_path/'Experts_tiles.zip').read_bytes())}
    (tmp_path/'protocol.json').write_text(json.dumps(protocol))
    samples = []
    for i in range(48):
        sample = {'dw_id': str(i), 'split': 'test', 'centre': [0, 0]}
        samples.append(sample)
        key = sha(str(i).encode())
        (tmp_path/'data'/(key+'.npz')).write_bytes(b'cached')
        (tmp_path/'data'/(key+'.json')).write_text(json.dumps(
            {'id': str(i), 'split': 'test', 'npz_sha256': sha(b'cached')}))
    (tmp_path/'final-manifest.json').write_text(json.dumps({'samples': samples,
        'protocol_sha256': sha((tmp_path/'protocol.json').read_bytes()), 'final_test_opened': False}))
    (tmp_path/'pilot-geography-check.json').write_text('{"passed": true, "pilot_centres": []}')
    async def forbidden(*_):
        raise AssertionError('Complete final cache must not authenticate')
    monkeypatch.setattr(acquire_dynamicworld.CDSEClient, 'token', forbidden)
    asyncio.run(acquire_dynamicworld.run(tmp_path, False, final=True))
    dataset = json.loads((tmp_path/'dataset.json').read_text())
    assert dataset['final_test_opened'] is True and len(dataset['samples']) == 48
    assert dataset['manifest_sha256'] == sha((tmp_path/'final-manifest.json').read_bytes())
