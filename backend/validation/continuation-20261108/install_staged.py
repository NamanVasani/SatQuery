"""Validate the preserved staged acquisition before exclusive cache installation."""
import hashlib, json, sys, zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
import numpy as np
from rasterio.io import MemoryFile
sys.path.insert(0, str(Path.cwd()/'scripts'))
from acquire_dynamicworld import label_grid, features, matching_acquisition
out = Path('backend/validation/dynamicworld-20261107T0353Z')
stage = Path('backend/validation/resume-20261107T191259Z/planetary-staged')
sha = lambda b: hashlib.sha256(b).hexdigest()
identifier = 'dw_32.7325004460_36.8649917791-20170514'
key = sha(identifier.encode())
manifest = json.loads((out/'development-manifest.json').read_text())
assert manifest['protocol_sha256'] == sha((out/'protocol.json').read_bytes())
assert len(manifest['samples']) == 176 and not manifest['final_test_opened']
sample = next(s for s in manifest['samples'] if s['dw_id'] == identifier)
row = json.loads((stage/(key+'.json')).read_text())
for a,b in [('id','dw_id'),('split','split'),('tile','tile'),('stratum','stratum'),('centre','centre'),('label_product','S2_PRODUCT_ID')]:
    assert row[a] == sample[b], a
assert matching_acquisition(sample['S2_PRODUCT_ID'], row['resolved_processing_product'])
metadata = (stage/'product-metadata.xml').read_bytes()
assert sha(metadata) == row['source']['calibration_metadata_sha256']
tree = ET.fromstring(metadata)
assert [float(e.text) for e in tree.iter() if e.tag.split('}')[-1]=='BOA_QUANTIFICATION_VALUE'] == [10000.]
assert all(float(e.text)==0 for e in tree.iter() if e.tag.split('}')[-1]=='BOA_ADD_OFFSET')
assert {e.findtext('SPECIAL_VALUE_TEXT'):int(e.findtext('SPECIAL_VALUE_INDEX')) for e in tree.iter() if e.tag.split('}')[-1]=='Special_Values'} == {'NODATA':0,'SATURATED':65535}
assert row['source']['reflectance_scale']==.0001 and row['source']['reflectance_offset']==0
with zipfile.ZipFile(out/'Experts_tiles.zip') as z:
    labels, transform, bounds, crs, digest = label_grid(z,sample)
assert digest == row['label_sha256']
raw = (stage/(key+'.tif')).read_bytes()
assert sha(raw)==row['raw_raster_sha256']
assert sha((stage/(key+'.npz')).read_bytes())==row['npz_sha256']
with MemoryFile(raw) as mem, mem.open() as ds:
    assert ds.crs==crs and ds.transform.almost_equals(transform) and ds.shape==(256,256)
    values=ds.read()
assert list(transform)==row['transform'] and crs.to_string()==row['crs']
x, clear, y=features(values,labels)
with np.load(stage/(key+'.npz'),allow_pickle=False) as saved:
    for name,value in [('x',x),('clear',clear),('y',y)]: assert np.array_equal(saved[name],value),name
assert int((y!=255).sum())==row['valid_pixels']==59919
assert np.bincount(y[y!=255],minlength=4).tolist()==row['class_support']
paths=[(stage/(key+ext),out/'data'/(key+ext)) for ext in ['.npz','.tif','.json']]
assert all(not dest.exists() for _,dest in paths)
for src,dest in paths:
    with dest.open('xb') as stream: stream.write(src.read_bytes())
report={'id':identifier,'installed_files':{str(dest):sha(dest.read_bytes()) for _,dest in paths},'calibration_metadata_sha256':sha(metadata),'valid_pixels':row['valid_pixels'],'final_test_opened':False}
with (Path(__file__).parent/'staged-install.json').open('x') as stream: json.dump(report,stream,indent=2)
print('Verified and installed staged record; staging and XML retained.')
