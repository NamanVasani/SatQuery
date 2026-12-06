"""Offline frozen acquisition/provenance audit; no model evaluation or network."""
import collections, json, re, sys
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit
import numpy as np
from rasterio.io import MemoryFile
sys.path.insert(0,str(Path.cwd()/'scripts'))
from independent_landcover import sha, distance
from acquire_dynamicworld import matching_acquisition
out=Path('backend/validation/dynamicworld-20261107T0353Z')
evidence=Path(__file__).resolve().parent
protocol=json.loads((out/'protocol.json').read_text())
manifest=json.loads((out/'development-manifest.json').read_text())
dataset=json.loads((out/'dataset.json').read_text())
assert len(dataset['samples'])==len(manifest['samples'])==176
assert manifest['protocol_sha256']==sha((out/'protocol.json').read_bytes())
assert dataset['manifest_sha256']==sha((out/'development-manifest.json').read_bytes())
assert not manifest['final_test_opened'] and not dataset['final_test_opened']
assert protocol['license']=='CC-BY-4.0' and protocol['attribution']
assert len({s['dw_id'] for s in manifest['samples']})==176
split_tiles={split:{s['tile'] for s in manifest['samples'] if s['split']==split} for split in ['train','validation']}
assert not split_tiles['train'] & split_tiles['validation']
prior=[]
for name,digest in protocol['excluded_manifests'].items():
    path=Path(name); assert sha(path.read_bytes())==digest
    prior.extend(s['centre'] for s in json.loads(path.read_text())['samples'])
pilot=json.loads((out/'pilot-geography-check.json').read_text())
assert pilot['passed'] and not pilot['label_pixels_read']
previous_min=min(distance(s['centre'],p) for s in manifest['samples'] for p in prior)
pilot_min=min(distance(s['centre'],p) for s in manifest['samples'] for p in pilot['pilot_centres'])
assert min(previous_min,pilot_min)>=100
catalogues={}
for directory in [out,Path('backend/validation/resume-20261107T191259Z')]:
    for path in directory.rglob('*.json'):
        catalogues.setdefault(sha(path.read_bytes()),path)
rows=[]; label_hashes=set(); providers=collections.Counter(); reprocessed=0
for frozen,row in zip(manifest['samples'],dataset['samples'],strict=True):
    key=sha(frozen['dw_id'].encode()); path=out/'data'/(key+'.json')
    assert json.loads(path.read_text())==row
    for a,b in [('id','dw_id'),('split','split'),('tile','tile'),('stratum','stratum'),('centre','centre'),('label_product','S2_PRODUCT_ID')]: assert row[a]==frozen[b],(row['id'],a)
    assert matching_acquisition(frozen['S2_PRODUCT_ID'],row['resolved_processing_product'])
    assert row['label_sha256'] not in label_hashes
    label_hashes.add(row['label_sha256'])
    day=datetime.strptime(frozen['dw_id'].rsplit('-',1)[1],'%Y%m%d').date()
    tile_time=datetime.fromisoformat(row['resolved_tile_time'].replace('Z','+00:00'))
    assert tile_time.date()==day
    reprocessed+=row['resolved_processing_product'].removesuffix('.SAFE')!=row['label_product']
    raw=(out/'data'/(key+'.tif')).read_bytes()
    with MemoryFile(raw) as mem,mem.open() as ds:
        values=ds.read(); assert ds.count==8 and ds.shape==(256,256)
        assert list(ds.transform)==row['transform'] and ds.crs.to_string()==row['crs']
    assert np.isfinite(values).all() and set(np.unique(values[7])).issubset({0,1})
    assert np.array_equal(values[6],np.rint(values[6])) and values[6].min()>=0 and values[6].max()<=11
    source=row['source']; provider=source.get('provider','CDSE'); providers[provider]+=1
    if provider=='CDSE':
        assert source['raster_sha256']==row['raw_raster_sha256']
        assert source['sources']
        for item in source['sources']:
            products=re.findall(r'S2[ABC]_MSIL2A_\d{8}T\d{6}_N\d{4}_R\d{3}_T\d{2}[A-Z]{3}_\d{8}T\d{6}',item['data_path'])
            assert len(products)==1 and matching_acquisition(row['label_product'],products[0])
            stamp=datetime.fromisoformat(item['datetime'].replace('Z','+00:00'))
            assert abs((stamp-tile_time).total_seconds())<=900
    else:
        catalogue=catalogues[source['catalogue_sha256']]
        payload=json.loads(catalogue.read_text())
        item=next(f for f in payload['features'] if f['id']==source['item_id'])
        assert item['properties']['s2:product_uri']==row['resolved_processing_product']
        assert len(source['assets'])==7
        for i,asset in enumerate(source['assets']):
            parsed=urlsplit(asset['url']); assert parsed.scheme=='https' and not parsed.query and not parsed.fragment
            assert parsed.hostname in {'sentinel-cogs.s3.us-west-2.amazonaws.com','sentinel2l2a01.blob.core.windows.net'}
            assert asset['url']==item['assets'][asset['band']]['href']
            if provider.startswith('Earth Search'):
                info=asset['raster_metadata']; assert info==item['assets'][asset['band']]['raster:bands'][0]
                if i<6:
                    assert info['scale']==.0001 and info['offset'] in (0,-.1)
                    recovered=np.rint((values[i]-info['offset'])/info['scale']).astype(info['data_type'])
                else: recovered=values[i].astype(info['data_type'])
                assert sha(recovered.tobytes())==asset.get('aligned_window_sha256',asset.get('window_source_pixels_sha256')),(row['id'],asset['band'])
            else:
                metadata=Path('backend/validation/resume-20261107T191259Z/planetary-staged/product-metadata.xml')
                assert sha(metadata.read_bytes())==source['calibration_metadata_sha256']
                recovered=np.rint(values[i]*10000).astype('uint16') if i<6 else values[i].astype('uint8')
                assert sha(recovered.tobytes())==asset.get('aligned_window_sha256',asset.get('window_source_pixels_sha256')),asset['band']
    rows.append({'id':row['id'],'record_sha256':sha(path.read_bytes()),'provider':provider})
report={'verified_samples':len(rows),'providers':dict(providers),'reprocessed_samples':reprocessed,'minimum_previous_km':previous_min,'minimum_pilot_km':pilot_min,'split_tiles':{s:len(v) for s,v in split_tiles.items()},'label_license':protocol['license'],'label_attribution':protocol['attribution'],'imagery_terms':'Copernicus Sentinel data; retain source attribution. Public archive access is not a new data license.','limitations':['Public window hashes verify downloaded aligned windows, not complete remote assets.','CDSE calibration is the provider reflectance contract; raw provider digital numbers were not downloaded.','Spatial grid and exact acquisition identity do not establish expert annotation accuracy.'],'samples':rows,'final_test_opened':False}
with (evidence/'provenance-audit.json').open('x') as stream: json.dump(report,stream,indent=2)
print(json.dumps({k:v for k,v in report.items() if k!='samples'},indent=2))
