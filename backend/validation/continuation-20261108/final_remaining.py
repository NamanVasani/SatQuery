"""Finish independent frozen final acquisitions; never assemble a reduced dataset."""
import asyncio,json,sys,time,zipfile
from datetime import datetime,timedelta
from pathlib import Path
import httpx,numpy as np
from rasterio.io import MemoryFile
from rasterio.warp import transform_bounds
sys.path.insert(0,str(Path.cwd()/'scripts'))
from independent_landcover import sha,write,ROOT
from acquire_dynamicworld import label_grid,features,matching_acquisition,tile_markers,EVAL,recover_public,run as assemble
from app.config import Settings
from app.cdse import CDSEClient,with_provenance,unpack_processing
from final_experiment import verify_protocol,OUT

async def main():
 protocol,manifest=verify_protocol();addendum=json.loads((OUT/'remaining-addendum.json').read_text())
 assert addendum['script_sha256']==sha(Path(__file__).read_bytes())
 service=CDSEClient(Settings(_env_file=(ROOT/'backend/.env',ROOT/'backend/API_KEY.env')));blocked=[]
 async with httpx.AsyncClient(timeout=httpx.Timeout(60,connect=10),trust_env=False) as client:
  with zipfile.ZipFile(OUT/'Experts_tiles.zip') as archive:
   for sample in manifest['samples']:
    identifier=sample['dw_id'];key=sha(identifier.encode());folder=OUT/'data'
    if (folder/(key+'.json')).exists():continue
    started=time.monotonic();labels,transform,bounds,crs,label_sha=label_grid(archive,sample)
    day=datetime.strptime(identifier.rsplit('-',1)[1],'%Y%m%d').strftime('%Y-%m-%d');path=folder/(key+'-catalogue.json')
    if path.exists():catalogue=json.loads(path.read_text())
    else:
     token=await service.token(client)
     response=await client.post('https://sh.dataspace.copernicus.eu/catalog/v1/search',headers={'Authorization':'Bearer '+token},json={'collections':['sentinel-2-l2a'],'bbox':list(transform_bounds(crs,'EPSG:4326',*bounds)),'datetime':day+'T00:00:00Z/'+day+'T23:59:59Z','limit':20})
     if response.status_code!=200:raise ValueError('Catalogue HTTP '+str(response.status_code))
     catalogue=response.json();write(path,catalogue)
    assert isinstance(catalogue.get('features'),list)
    assert not any(link.get('rel')=='next' for link in catalogue.get('links',[])), 'Incomplete CDSE catalogue'
    candidates=[f for f in catalogue['features'] if matching_acquisition(sample['S2_PRODUCT_ID'],f['id'])]
    if not candidates:
     try:
      async with httpx.AsyncClient(timeout=httpx.Timeout(30,connect=10),trust_env=False) as public_client:
       await recover_public(public_client,OUT,sample,bounds,crs,day,final=True)
     except ValueError as exc:
      if str(exc)!='No exact matching acquisition in alternative catalogue':raise
      blocked.append({'id':identifier,'reason':'No exact matching acquisition in complete location/date catalogues; no substitution','label_product':sample['S2_PRODUCT_ID'],'metadata_grid':sample.get('S2_GRID')});print('Blocked exact acquisition:',identifier,flush=True)
     continue
    chosen=max(candidates,key=lambda f:f['id'].rsplit('_',1)[-1]);acquired=datetime.fromisoformat(chosen['properties']['datetime'].replace('Z','+00:00'));assert acquired.date().isoformat()==day
    start,end=acquired-timedelta(minutes=15),acquired+timedelta(minutes=15);markers=tile_markers(sample['tile'])
    evaluation=with_provenance(EVAL).replace('if (sample.dataMask &&','if (('+' || '.join('scenes.tiles[i].dataPath.indexOf('+json.dumps(m)+') !== -1' for m in markers)+') && sample.dataMask &&')
    body={'input':{'bounds':{'bbox':bounds,'properties':{'crs':f'http://www.opengis.net/def/crs/EPSG/0/{crs.to_epsg()}'}},'data':[{'type':'sentinel-2-l2a','dataFilter':{'timeRange':{'from':start.isoformat(),'to':end.isoformat()},'maxCloudCoverage':100,'mosaickingOrder':'leastCC'},'processing':{'upsampling':'NEAREST','downsampling':'NEAREST'}}]},'output':{'width':256,'height':256,'responses':[{'identifier':'default','format':{'type':'image/tiff'}},{'identifier':'userdata','format':{'type':'application/json'}}]},'evalscript':evaluation}
    token=await service.token(client);response=await client.post(service.settings.process_url,json=body,headers={'Authorization':'Bearer '+token,'Accept':'multipart/mixed'})
    if response.status_code!=200:raise ValueError('Processing HTTP '+str(response.status_code))
    raw,provenance=unpack_processing(response,'image/tiff','sentinel-2-l2a',start,end,'leastCC')
    assert provenance.sources and all(any(m in s.data_path for m in markers) for s in provenance.sources)
    with MemoryFile(raw) as memory,memory.open() as ds:
     assert ds.crs==crs and ds.transform.almost_equals(transform);values=ds.read()
    x,clear,y=features(values,labels);npz=folder/(key+'.npz');tif=folder/(key+'.tif');record=folder/(key+'.json')
    assert all(not p.exists() for p in [npz,tif,record])
    with npz.open('xb') as stream:np.savez_compressed(stream,x=x,clear=clear,y=y)
    with tif.open('xb') as stream:stream.write(raw)
    row={'id':identifier,'split':'test','tile':sample['tile'],'stratum':sample['stratum'],'centre':sample['centre'],'npz_sha256':sha(npz.read_bytes()),'raw_raster_sha256':sha(raw),'label_sha256':label_sha,'label_product':sample['S2_PRODUCT_ID'],'resolved_processing_product':chosen['id'],'resolved_tile_time':acquired.isoformat(),'source':provenance.model_dump(mode='json'),'valid_pixels':int((y!=255).sum()),'class_support':np.bincount(y[y!=255],minlength=4).tolist(),'transform':list(transform),'crs':crs.to_string(),'seconds':time.monotonic()-started}
    with record.open('x') as stream:json.dump(row,stream,indent=2)
    print('acquired test',identifier,row['valid_pixels'],flush=True);await asyncio.sleep(.5)
 write(OUT/'availability-blockers.json',{'blocked':blocked,'no_substitutions':True,'candidate_evaluated':False})
 if not blocked:await assemble(OUT,False,final=True)
 print('Independent final acquisition finished; blocked:',len(blocked),flush=True)

if __name__=='__main__':
 try:asyncio.run(main())
 except Exception as exc:
  print('Stopped:',type(exc).__name__,'; no provider body or credential recorded',flush=True);raise SystemExit(1)
