"""One exact CDSE crop for the frozen final sample with truncated public coverage."""
import asyncio,json,sys,time,zipfile
from datetime import datetime,timedelta
from pathlib import Path
import httpx,numpy as np
from rasterio.io import MemoryFile
sys.path.insert(0,str(Path.cwd()/'scripts'))
from independent_landcover import sha,write,ROOT
from acquire_dynamicworld import label_grid,features,matching_acquisition,tile_markers,EVAL
from app.config import Settings
from app.cdse import CDSEClient,with_provenance,unpack_processing
out=Path('backend/validation/dynamicworld-final-20261108')
identifier='dw_76.2713827046_9.9420312087-20190102'
async def run():
 started=time.monotonic();protocol=json.loads((out/'protocol.json').read_text());manifest=json.loads((out/'final-manifest.json').read_text())
 assert manifest['protocol_sha256']==sha((out/'protocol.json').read_bytes())
 addendum=json.loads((out/'coverage-addendum.json').read_text());assert addendum['recovery_script_sha256']==sha(Path(__file__).read_bytes())
 sample=next(s for s in manifest['samples'] if s['dw_id']==identifier);key=sha(identifier.encode())
 paths=[out/'data'/(key+ext) for ext in ['.npz','.tif','.json']];assert all(not p.exists() for p in paths)
 with zipfile.ZipFile(out/'Experts_tiles.zip') as z:labels,transform,bounds,crs,label_sha=label_grid(z,sample)
 config=Settings(_env_file=(ROOT/'backend/.env',ROOT/'backend/API_KEY.env'));service=CDSEClient(config)
 from rasterio.warp import transform_bounds
 async with httpx.AsyncClient(timeout=httpx.Timeout(60,connect=10),trust_env=False) as client:
  token=await service.token(client);day='2019-01-02'
  r=await client.post('https://sh.dataspace.copernicus.eu/catalog/v1/search',headers={'Authorization':'Bearer '+token},json={'collections':['sentinel-2-l2a'],'bbox':list(transform_bounds(crs,'EPSG:4326',*bounds)),'datetime':day+'T00:00:00Z/'+day+'T23:59:59Z','limit':20})
  if r.status_code!=200:raise ValueError('Catalogue HTTP '+str(r.status_code))
  catalogue=r.json();write(out/'data'/(key+'-catalogue.json'),catalogue)
  candidates=[f for f in catalogue.get('features',[]) if matching_acquisition(sample['S2_PRODUCT_ID'],f['id'])];assert candidates,'No exact acquisition; no replacement allowed'
  chosen=max(candidates,key=lambda f:f['id'].rsplit('_',1)[-1]);acquired=datetime.fromisoformat(chosen['properties']['datetime'].replace('Z','+00:00'));assert acquired.date().isoformat()==day
  start,end=acquired-timedelta(minutes=15),acquired+timedelta(minutes=15);markers=tile_markers(sample['tile'])
  evaluation=with_provenance(EVAL).replace('if (sample.dataMask &&','if (('+' || '.join('scenes.tiles[i].dataPath.indexOf('+json.dumps(m)+') !== -1' for m in markers)+') && sample.dataMask &&')
  body={'input':{'bounds':{'bbox':bounds,'properties':{'crs':f'http://www.opengis.net/def/crs/EPSG/0/{crs.to_epsg()}'}},'data':[{'type':'sentinel-2-l2a','dataFilter':{'timeRange':{'from':start.isoformat(),'to':end.isoformat()},'maxCloudCoverage':100,'mosaickingOrder':'leastCC'},'processing':{'upsampling':'NEAREST','downsampling':'NEAREST'}}]},'output':{'width':256,'height':256,'responses':[{'identifier':'default','format':{'type':'image/tiff'}},{'identifier':'userdata','format':{'type':'application/json'}}]},'evalscript':evaluation}
  r=await client.post(config.process_url,json=body,headers={'Authorization':'Bearer '+token,'Accept':'multipart/mixed'})
  if r.status_code!=200:raise ValueError('Processing HTTP '+str(r.status_code))
  raw,provenance=unpack_processing(r,'image/tiff','sentinel-2-l2a',start,end,'leastCC')
  assert provenance.sources and all(any(m in s.data_path for m in markers) for s in provenance.sources)
  with MemoryFile(raw) as mem,mem.open() as ds:
   assert ds.crs==crs and ds.transform.almost_equals(transform);values=ds.read()
  assert np.isfinite(values).all() and set(np.unique(values[7])).issubset({0,1})
  x,clear,y=features(values,labels)
  with paths[0].open('xb') as stream:np.savez_compressed(stream,x=x,clear=clear,y=y)
  with paths[1].open('xb') as stream:stream.write(raw)
  row={'id':identifier,'split':'test','tile':sample['tile'],'stratum':sample['stratum'],'centre':sample['centre'],'npz_sha256':sha(paths[0].read_bytes()),'raw_raster_sha256':sha(raw),'label_sha256':label_sha,'label_product':sample['S2_PRODUCT_ID'],'resolved_processing_product':chosen['id'],'resolved_tile_time':acquired.isoformat(),'source':provenance.model_dump(mode='json'),'valid_pixels':int((y!=255).sum()),'class_support':np.bincount(y[y!=255],minlength=4).tolist(),'transform':list(transform),'crs':crs.to_string(),'seconds':time.monotonic()-started}
  with paths[2].open('x') as stream:json.dump(row,stream,indent=2)
  print('Recovered exact frozen CDSE crop',identifier,row['valid_pixels'],'valid pixels',flush=True)
if __name__=='__main__':
 try:asyncio.run(run())
 except Exception as exc:
  print('Stopped:',type(exc).__name__,'; no provider body or credential recorded',flush=True);raise SystemExit(1)
