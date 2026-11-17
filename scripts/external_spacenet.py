"""Preregistered, one-shot external building evaluation; never trains or replaces weights.

SpaceNet Partners / Planet, SpaceNet7, CC-BY-SA-4.0. Its building-only
annotations cannot validate other land-cover classes or Sentinel-2 performance.
Prepare freezes geography without reading new labels. Evaluate opens them once.
"""
import argparse
import asyncio
import hashlib
import json
import math
import resource
import sys
import time
import xml.etree.ElementTree as ET
from datetime import datetime,timezone
from pathlib import Path
import httpx
import numpy as np
from rasterio.io import MemoryFile
from rasterio.features import rasterize
from rasterio.warp import transform_geom,transform_bounds
from affine import Affine

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'backend'))
from app.landcover import MODEL_PATH,MODEL_SHA256,read_rgb,predict_labels
from app.landcover_metrics import summarize_confusion
from independent_landcover import Data,distance
BASE='https://spacenet-dataset.s3.amazonaws.com/'
PREFIX='spacenet/SN7_buildings/train/'
CLASSES=('nonbuilding','building')
def sha(data):return hashlib.sha256(data).hexdigest()
def write(path,value):path.write_text(json.dumps(value,indent=2,allow_nan=False)+'\n')
def confusion(y,p):return np.bincount(y.astype('int64')*2+p,minlength=4).reshape(2,2)
def metrics(cm):return summarize_confusion(cm,CLASSES)

class Assets:
    def __init__(self,cache):self.cache=cache;cache.mkdir(parents=True,exist_ok=True);self.pins={}
    async def __aenter__(self):
        self.client=httpx.AsyncClient(timeout=httpx.Timeout(30,connect=10),limits=httpx.Limits(max_connections=2),headers={'User-Agent':'SatQuery-AI/0.1 (independent research evaluation)'})
        return self
    async def __aexit__(self,*args):await self.client.aclose()
    async def get(self,key,listing=False):
        name=sha(key.encode())+('.xml' if listing else Path(key).suffix)
        path=self.cache/name
        if not path.exists():
            params={'list-type':'2','prefix':key,'delimiter':'/','max-keys':'1000'} if listing else None
            async with asyncio.timeout(60),self.client.stream('GET',BASE if listing else BASE+key,params=params) as response:
                response.raise_for_status();chunks=[];count=0
                async for chunk in response.aiter_bytes():
                    count+=len(chunk)
                    if count>32*1024*1024:raise ValueError('Asset exceeds fixed 32MiB budget')
                    chunks.append(chunk)
            path.write_bytes(b''.join(chunks))
        data=path.read_bytes();digest=sha(data);pin=path.with_suffix(path.suffix+'.sha256')
        if pin.exists() and pin.read_text()!=digest:raise ValueError('Asset checksum changed')
        if not pin.exists():pin.write_text(digest)
        self.pins[key]=dict(sha256=digest,bytes=len(data),path=str(path));return data
    async def listing(self,prefix):
        tree=ET.fromstring(await self.get(prefix,True));ns={'s':'http://s3.amazonaws.com/doc/2006-03-01/'}
        if tree.findtext('s:IsTruncated',namespaces=ns)=='true':raise ValueError('Catalogue truncated')
        return sorted(x.text for x in tree.findall('s:CommonPrefixes/s:Prefix',ns)),sorted(x.text for x in tree.findall('s:Contents/s:Key',ns))

async def prepare(args):
    path=args.output/'external-protocol.json'
    if path.exists():raise ValueError('Protocol already frozen')
    old=json.loads((ROOT/'backend/validation/completion-20261105T230416/manifest.json').read_text())
    centres=[s['centre'] for s in old['samples']]
    prior_exclusions=[]
    for previous in args.exclude_protocol:
        previous_data=json.loads(previous.read_text())
        centres.extend(s['centre'] for s in previous_data['samples'])
        prior_exclusions.append(dict(path=str(previous),sha256=sha(previous.read_bytes())))
    pilot=json.loads((ROOT/'backend/validation/audit-20261105/sentinel2-new-mask-resume.json').read_text())
    async with Data(ROOT/'qa-output/completion-20261105T230416/independent-data') as existing:
        for sample in pilot['samples']:
            label=next(n for n in sample['assets'] if n.endswith('_LC_10m.tif'))
            _,_,crs,_,bounds=await existing.asset(label)
            w,s,e,n=transform_bounds(crs,'EPSG:4326',*bounds);centres.append([(w+e)/2,(s+n)/2])
    selected=[];rejected=[]
    async with Assets(args.cache) as data:
        regions,_=await data.listing(PREFIX)
        for region in sorted(regions,key=lambda s:sha(('SatQuery-SpaceNet-external-v1'+s).encode())):
            aoi=region.rstrip('/').split('/')[-1];x,y,z=map(int,aoi.split('_')[-3:]);scale=2**z
            centre=[(x+.5)/scale*360-180,math.degrees(math.atan(math.sinh(math.pi*(1-2*(y+.5)/scale))))]
            if any(distance(centre,c)<150 for c in centres+[s['centre'] for s in selected]):
                rejected.append(dict(aoi=aoi,reason='Fixed 150km geographic exclusion'));continue
            _,images=await data.listing(region+'images_masked/');_,labels=await data.listing(region+'labels_match/')
            image=next(n for n in images if n.endswith('.tif')) # lexical first month, never best score/cloud selection
            label=region+'labels_match/'+Path(image).stem+'_Buildings.geojson'
            if label not in labels:raise ValueError('First image lacks matching label; do not substitute')
            blob=await data.get(image)
            with MemoryFile(blob) as memory,memory.open() as ds:
                if ds.count!=4 or any(t!='uint8' for t in ds.dtypes) or not ds.crs:raise ValueError('Unexpected input schema')
                # Metadata only. No new pixel labels or predictions are read here.
                bounds=transform_bounds(ds.crs,'EPSG:4326',*ds.bounds)
                actual=[(bounds[0]+bounds[2])/2,(bounds[1]+bounds[3])/2]
                if distance(actual,centre)>5:raise ValueError('Tile identifier and image geography disagree')
                selected.append(dict(aoi=aoi,image=image,label=label,centre=actual,bounds_wgs84=bounds,width=ds.width,height=ds.height,crs=str(ds.crs),transform=list(ds.transform),month=Path(image).name.split('_')[2:4],image_sha256=sha(blob)))
            print('Prepared external region',aoi,actual,flush=True)
            if len(selected)==8:break
        if len(selected)!=8:raise ValueError('Insufficient fixed geographic support')
        protocol=dict(frozen_at=datetime.now(timezone.utc).isoformat(),dataset='SpaceNet7 public train release (held out for this local model)',license='CC-BY-SA-4.0',attribution='SpaceNet Partners; Planet imagery',license_url='https://www.spacenet.ai/sn7-challenge/',model_sha256=MODEL_SHA256,selection='SHA256 rank SatQuery-SpaceNet-external-v1 + AOI prefix; first available lexical month; >=150km from 66 previously seen regions and other selected regions',samples=selected,rejected=rejected,assets=data.pins,minimum_geographic_separation_km=min(distance(a['centre'],b) for i,a in enumerate(selected) for b in centres+[s['centre'] for s in selected[:i]]),preprocessing='Exact application RGB uint8 bilinear512x512 /255; alpha/nodata nearest512; model class1 building vs every other class; label polygons reprojected and rasterized pixel-centre on same512 grid; no mask tuning',minimum_support=dict(regions=8,total_valid_pixels=500000,building_pixels=5000,nonbuilding_pixels=500000,regions_with_100_building_pixels=6),acceptance=dict(building_iou=.35,building_f1=.50,balanced_accuracy=.65),baselines=['constant nonbuilding fixed before labels','RGB brightness>160 and channel spread<35, fixed heuristic; no tuning','test majority is descriptive only, never a selected model'],metrics=['pixel_accuracy','mean_iou','balanced_accuracy','macro_f1','per_class_precision_recall_iou_f1','confusion_matrices','geographic_breakdown','scene_bootstrap95'],limitations=['Only building/nonbuilding ground truth, not all five original classes or Sentinel-2 accuracy.','Planet monthly mosaics ~4m; production training aerial25–50cm; no six-band candidate comparison because SWIR/NIR absent.','Human polygon labels can omit or misalign small/occluded structures; no object-count validation.','Original model upstream membership unknown; geographic exclusions do not establish upstream independence.','Public train nomenclature belongs to SpaceNet; no SpaceNet data trained/tuned this application model.','One fixed observation per eight geographically independent regions, not a temporal holdout.'],final_labels_opened=False)
        protocol['prior_test_exclusions']=prior_exclusions
        protocol['preprocessing_source_sha256']=sha((ROOT/'backend/app/landcover.py').read_bytes())
        protocol['selection']=protocol['selection'].replace('66 previously seen regions',f'{len(centres)} previously seen regions')
        write(path,protocol)

async def evaluate(args):
    protocol_path=args.output/'external-protocol.json';protocol=json.loads(protocol_path.read_text())
    if sha(MODEL_PATH.read_bytes())!=protocol['model_sha256']:raise ValueError('Model changed after protocol freeze')
    if sha((ROOT/'backend/app/landcover.py').read_bytes())!=protocol['preprocessing_source_sha256']:raise ValueError('Preprocessing changed after freeze')
    lock=args.output/'external-final.lock'
    with lock.open('x') as stream:stream.write(json.dumps(dict(started_at=datetime.now(timezone.utc).isoformat(),protocol_sha256=sha(protocol_path.read_bytes()))))
    rows=[];matrices={name:[] for name in ('existing','constant_nonbuilding','rgb_heuristic')};times=[]
    async with Assets(args.cache) as data:
        for sample in protocol['samples']:
            image=await data.get(sample['image'])
            if sha(image)!=sample['image_sha256']:raise ValueError('Frozen image changed')
            labels=json.loads(await data.get(sample['label']))
            if labels.get('type')!='FeatureCollection':raise ValueError('Invalid label collection')
            crs=labels.get('crs',{}).get('properties',{}).get('name','EPSG:4326')
            if crs.endswith('CRS84'):crs='EPSG:4326'
            rgb,valid=read_rgb(image)
            with MemoryFile(image) as memory,memory.open() as ds:
                transform=ds.transform*Affine.scale(ds.width/512,ds.height/512)
                shapes=[(transform_geom(crs,ds.crs,f['geometry']),1) for f in labels['features'] if f.get('geometry')]
                if not shapes:truth=np.zeros((512,512),dtype='uint8')
                else:truth=rasterize(shapes,out_shape=(512,512),transform=transform,fill=0,dtype='uint8',all_touched=False)
            started=time.perf_counter();pred=(predict_labels(rgb)==1).astype('uint8');times.append(time.perf_counter()-started)
            heuristic=((rgb.mean(axis=0)>160)&(rgb.max(axis=0).astype('int16')-rgb.min(axis=0)<35)).astype('uint8')
            result={}
            for name,values in [('existing',pred),('constant_nonbuilding',np.zeros_like(pred)),('rgb_heuristic',heuristic)]:
                cm=confusion(truth[valid],values[valid]);matrices[name].append(cm);result[name]=metrics(cm)
            row=dict(**sample,valid_pixels=int(valid.sum()),excluded_pixels=int((~valid).sum()),building_polygons=len(shapes),models=result);rows.append(row)
            print('Evaluated fixed external region',sample['aoi'],flush=True)
        aggregate={name:metrics(np.sum(cms,axis=0)) for name,cms in matrices.items()}
        support=aggregate['existing']['class_support'];minimum=protocol['minimum_support'];m=aggregate['existing'];gates=dict(regions=len(rows)>=minimum['regions'],total_valid_pixels=m['pixels']>=minimum['total_valid_pixels'],building_pixels=support['building']>=minimum['building_pixels'],nonbuilding_pixels=support['nonbuilding']>=minimum['nonbuilding_pixels'],regions_with_buildings=sum(r['models']['existing']['class_support']['building']>=100 for r in rows)>=minimum['regions_with_100_building_pixels'],building_iou=m['class_iou']['building']>=protocol['acceptance']['building_iou'],building_f1=m['class_f1']['building']>=protocol['acceptance']['building_f1'],balanced_accuracy=m['balanced_accuracy']>=protocol['acceptance']['balanced_accuracy'])
        intervals={};rng=np.random.default_rng(20261106)
        for name,cms in matrices.items():
            cms=np.array(cms);draws=[]
            for _ in range(1000):
                score=metrics(cms[rng.integers(len(cms),size=len(cms))].sum(0));draws.append([score[k] for k in ('pixel_accuracy','mean_iou','balanced_accuracy','macro_f1')])
            intervals[name]={key:np.percentile(np.array(draws)[:,i],[2.5,97.5]).tolist() for i,key in enumerate(('pixel_accuracy','mean_iou','balanced_accuracy','macro_f1'))}
        result=dict(completed_at=datetime.now(timezone.utc).isoformat(),protocol_sha256=sha(protocol_path.read_bytes()),model_sha256=MODEL_SHA256,qualification=all(gates.values()),gates=gates,metrics=aggregate,bootstrap95_region_intervals=intervals,samples=rows,assets=data.pins,asset_duplicate_hashes=len({a['sha256'] for a in data.pins.values()})!=len(data.pins),inference_seconds=times,median_inference_ms=float(np.median(times)*1000),peak_process_rss_mib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/(1024**2 if sys.platform=='darwin' else 1024),limitations=protocol['limitations'],production_model_replaced=False)
        write(args.output/'external-final.json',result)
        print(json.dumps({k:v for k,v in result.items() if k in ('qualification','gates','metrics','median_inference_ms')},indent=2))

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('stage',choices=['prepare','evaluate']);p.add_argument('--output',type=Path,required=True);p.add_argument('--cache',type=Path,required=True);p.add_argument('--exclude-protocol',type=Path,action='append',default=[]);args=p.parse_args();args.output.mkdir(parents=True,exist_ok=True);asyncio.run(prepare(args) if args.stage=='prepare' else evaluate(args))
