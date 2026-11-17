"""Reproducible small Sentinel-2 domain-shift pilot on human-validated LandCoverNet labels."""
import argparse
import asyncio
import hashlib
import json
import sys
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

import httpx
import numpy as np
from rasterio.io import MemoryFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
from app.landcover import MODEL_SHA256, predict_labels, read_rgb, png_data_uri
from app.landcover_metrics import summarize_confusion

BASE = 'https://radiantearth.blob.core.windows.net/mlhub'
ROOT = 'repositories/radiantearth/landcovernet/'
GROUPS = ('other_land', 'artificial_surface', 'woody_vegetation', 'water')
TRUTH_MAP = np.array([0, 3, 1, 0, 0, 2, 0, 0], dtype='uint8')
MODEL_MAP = np.array([0, 1, 2, 3, 1], dtype='uint8')


def confusion(truth, predicted):
    if truth.shape != predicted.shape or not truth.size or np.any(truth > 3) or np.any(predicted > 3):
        raise ValueError('Invalid grouped labels')
    return np.bincount((truth.astype('int64')*4+predicted).ravel(), minlength=16).reshape(4, 4)


def metrics(matrix):
    return summarize_confusion(matrix, GROUPS)


async def evaluate(cache: Path):
    cache.mkdir(parents=True, exist_ok=True)
    assets = {}
    semaphore = asyncio.Semaphore(4)
    async with httpx.AsyncClient(timeout=60, limits=httpx.Limits(max_connections=4, max_keepalive_connections=4)) as client:
        async def listing(prefix, delimiter='/'):
            response = await client.get(BASE, params={'restype':'container','comp':'list','prefix':prefix,'delimiter':delimiter,'maxresults':1000})
            response.raise_for_status()
            result = ET.fromstring(response.content)
            if result.findtext('NextMarker'): raise ValueError('Dataset listing was truncated')
            return result
        async def download(name):
            path = cache / (hashlib.sha256(name.encode()).hexdigest()+'.tif')
            async with semaphore:
                if not path.exists():
                    response = await client.get(BASE+'/'+name);response.raise_for_status()
                    if len(response.content)>2*1024*1024: raise ValueError('Oversized dataset chip')
                    path.write_bytes(response.content)
            data = path.read_bytes()
            assets[name] = hashlib.sha256(data).hexdigest()
            with MemoryFile(data) as memory, memory.open() as ds:
                if ds.width != 256 or ds.height != 256 or not ds.crs: raise ValueError('Invalid dataset grid')
                return ds.read(), ds.transform, ds.crs, ds.read_masks(1)>0
        matrix = np.zeros((4,4), dtype='int64'); samples=[]
        # Predeclared selection: first chip in the first and middle tile in each continent.
        for region in ('af','as','au','eu','na','sa'):
            prefix = ROOT+f'landcovernet_{region}/data/v1.0/2018/'
            tiles = [x.text for x in (await listing(prefix)).findall('.//BlobPrefix/Name')]
            for tile in (tiles[0], tiles[len(tiles)//2]):
                chip = (await listing(tile)).find('.//BlobPrefix/Name').text
                label_names = [x.text for x in (await listing(chip)).findall('.//Blob/Name') if x.text.endswith('_LC_10m.tif')]
                if len(label_names)!=1: raise ValueError('Missing label')
                truth, transform, crs, label_valid = await download(label_names[0])
                if truth.shape[0]!=2 or np.any(truth[0]>7): raise ValueError('Invalid label/consensus bands')
                dates = [x.text for x in (await listing(chip+'S2/')).findall('.//BlobPrefix/Name')]
                async def source(date):
                    files=[x.text for x in (await listing(date)).findall('.//Blob/Name')]
                    scl_name=next(x for x in files if '_SCL_' in x)
                    scl, grid, projection, valid = await download(scl_name)
                    if grid!=transform or projection!=crs: raise ValueError('Unaligned scene classification')
                    clear=valid & np.isin(scl[0],[4,5,6,7])
                    return float(clear.mean()), date, files, clear, scl_name
                candidates = await asyncio.gather(*(source(date) for date in dates))
                _, date, files, clear, scl_name = sorted(candidates,key=lambda x:(-x[0],x[1]))[0]
                band_names=[next(x for x in files if '_'+band+'_' in x) for band in ('B04','B03','B02')]
                bands = await asyncio.gather(*(download(name) for name in band_names))
                if any(b[1]!=transform or b[2]!=crs for b in bands): raise ValueError('Unaligned RGB')
                rgb=np.concatenate([b[0] for b in bands])
                rgb=np.rint(np.clip(rgb.astype('float32')*(255*2.5/10000),0,255)).astype('uint8')
                rgb512,_ = read_rgb(__import__('base64').b64decode(png_data_uri(rgb).split(',',1)[1]))
                predicted = MODEL_MAP[predict_labels(rgb512)[1::2,1::2]]
                valid = label_valid & clear & (truth[0]>0) & (truth[1]>=90)
                for band in bands: valid &= band[3]
                sample_matrix=confusion(TRUTH_MAP[truth[0][valid]],predicted[valid]);matrix+=sample_matrix
                sample={'region':region,'chip':chip,'scene':date,'evaluated_fraction':float(valid.mean()),
                        'assets':[label_names[0],scl_name,*band_names], 'metrics':metrics(sample_matrix)}
                samples.append(sample)
                print(region, chip.split('/')[-3], sample['metrics']['pixel_accuracy'],flush=True)
    report={'evaluated_at':datetime.now(timezone.utc).isoformat(),'model_sha256':MODEL_SHA256,
            'dataset':'LandCoverNet v1.0, 2018','source':'https://source.coop/radiantearth/landcovernet','license':'CC-BY-4.0',
            'selection':'First chip of first and middle lexicographically sorted tile per continent; clearest SCL observation, earliest date breaks ties.',
            'preprocessing':'Sentinel-2 L2A DN/10000, RGB B04/B03/B02, gain 2.5, round/clamp uint8, bilinear to 512, predictions nearest back to native 256.',
            'mask':'Consensus >=90/100, label !=0, valid RGB, SCL 4/5/6/7 only (same usable-class rule as live optical processing).',
            'class_mapping':{'LandCoverNet':TRUTH_MAP.tolist(),'model':MODEL_MAP.tolist(),'groups':GROUPS},
            'metrics':metrics(matrix),'samples':samples,'asset_sha256':assets,'limitations':[
                'Small 12-chip domain-shift pilot, not a global benchmark or calibrated confidence.',
                'Predeclared geographic sampling is class-imbalanced; pixel agreement is not balanced accuracy and rare-class evidence is limited.',
                'Annual human-consensus labels are compared with one clear observation; seasonal and annotation differences remain.',
                'Artificial ground groups buildings and roads; this does not measure individual-building or road accuracy.',
                'Model background merges natural bare ground, snow/ice and non-woody vegetation; grouped scores cannot validate the original five classes.',
                'The aerial-trained model has no demonstrated reliability for general Sentinel-2 use; results remain experimental.'
            ]}
    manifest_path=cache/'manifest.json'
    if manifest_path.exists():
        previous=json.loads(manifest_path.read_text())
        if previous!=assets: raise ValueError('Dataset assets changed since the pinned local run')
    manifest_path.write_text(json.dumps(assets,indent=2)+'\n')
    return report


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--cache',type=Path,required=True);parser.add_argument('--output',type=Path,required=True);args=parser.parse_args()
    report=asyncio.run(evaluate(args.cache));args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report['metrics'],indent=2))
