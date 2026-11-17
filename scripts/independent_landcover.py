"""Frozen geographic LandCoverNet experiment; prepare/develop/final are separate stages.

No production weights are modified. No new dependencies are needed. Public data are
cached with SHA256; final labels are not opened until candidate selection is frozen.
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
from datetime import datetime, timezone
from pathlib import Path
import httpx
import numpy as np
from rasterio.io import MemoryFile
from rasterio.warp import transform_bounds

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'backend'))
from app.landcover import MODEL_SHA256, predict_labels, read_rgb, png_data_uri
from app.landcover_metrics import summarize_confusion

BASE='https://radiantearth.blob.core.windows.net/mlhub'
PREFIX='repositories/radiantearth/landcovernet/'
CLASSES=('other_land','artificial_surface','woody_vegetation','water')
TRUTH=np.array([0,3,1,0,0,2,0,0],dtype='uint8')
OLD_MAP=np.array([0,1,2,3,1],dtype='uint8')
BANDS=('B02','B03','B04','B08','B11','B12')

def sha(data): return hashlib.sha256(data).hexdigest()
def write(path,data): path.write_text(json.dumps(data,indent=2,allow_nan=False)+'\n')
def rank(name): return sha(('SatQuery-independent-v1'+name).encode())
def metrics(matrix): return summarize_confusion(matrix,CLASSES)
def confusion(y,p): return np.bincount(y.astype('int64')*4+p,minlength=16).reshape(4,4)
def distance(a,b):
    lat1,lat2=map(math.radians,(a[1],b[1])); dlat=lat2-lat1; dlon=math.radians(b[0]-a[0])
    return 12742.0176*math.asin(min(1,math.sqrt(math.sin(dlat/2)**2+math.cos(lat1)*math.cos(lat2)*math.sin(dlon/2)**2)))

class Data:
    def __init__(self,cache):
        self.cache=cache;cache.mkdir(parents=True,exist_ok=True);self.assets={};self.sem=asyncio.Semaphore(4)
    async def __aenter__(self):
        self.client=httpx.AsyncClient(timeout=httpx.Timeout(45,connect=10),limits=httpx.Limits(max_connections=4,max_keepalive_connections=4))
        return self
    async def __aexit__(self,*args): await self.client.aclose()
    async def get(self,url,**kwargs):
        # One retry only for transient network/5xx; never for authentication/quota.
        for attempt in range(2):
            try:
                async with self.sem:
                    r=await self.client.get(url,**kwargs)
                r.raise_for_status();return r
            except (httpx.TransportError,httpx.HTTPStatusError) as exc:
                if attempt or isinstance(exc,httpx.HTTPStatusError) and exc.response.status_code<500: raise
                await asyncio.sleep(1)
    async def listing(self,prefix):
        key=self.cache/(sha(('listing:'+prefix).encode())+'.xml')
        if not key.exists(): key.write_bytes((await self.get(BASE,params={'restype':'container','comp':'list','prefix':prefix,'delimiter':'/','maxresults':1000})).content)
        tree=ET.fromstring(key.read_bytes())
        if tree.findtext('NextMarker'): raise ValueError('Truncated listing')
        return sorted(x.text for x in tree.findall('.//BlobPrefix/Name')),sorted(x.text for x in tree.findall('.//Blob/Name'))
    async def asset(self,name):
        key=self.cache/(sha(name.encode())+'.tif')
        if not key.exists():
            data=(await self.get(BASE+'/'+name)).content
            if len(data)>2*1024*1024:raise ValueError('Oversized chip')
            key.write_bytes(data)
        data=key.read_bytes();digest=sha(data)
        pin=self.cache/(sha(name.encode())+'.sha256')
        if pin.exists() and pin.read_text()!=digest:raise ValueError('Cached asset hash mismatch')
        if not pin.exists():pin.write_text(digest)
        self.assets[name]=digest
        with MemoryFile(data) as mem,mem.open() as ds:
            if ds.shape!=(256,256) or not ds.crs:raise ValueError('Invalid native grid')
            return ds.read(),ds.transform,ds.crs,ds.read_masks(1)>0,list(ds.bounds)

async def prepare(args):
    if (args.output/'manifest.json').exists():raise ValueError('Manifest already frozen; use next stage')
    old=json.loads((ROOT/'backend/validation/audit-20261105/sentinel2-new-mask-resume.json').read_text())
    excluded={sample['chip'].split('/')[-3] for sample in old['samples']}
    manifest=[];centres=[];old_centres=[];rejected=[]
    async with Data(args.cache) as data:
        for sample in old['samples']:
            labels=[n for n in sample['assets'] if n.endswith('_LC_10m.tif')]
            _,_,crs,_,bounds=await data.asset(labels[0])
            w,s,e,n=transform_bounds(crs,'EPSG:4326',*bounds)
            old_centres.append([(w+e)/2,(s+n)/2])
        for region in ('af','as','au','eu','na','sa'):
            tiles,_=await data.listing(PREFIX+f'landcovernet_{region}/data/v1.0/2018/')
            selected=0
            for tile in sorted(tiles,key=rank):
                if tile.rstrip('/').split('/')[-1] in excluded:continue
                chips,_=await data.listing(tile)
                chip=sorted(chips,key=rank)[0]
                _,files=await data.listing(chip)
                label=next(n for n in files if n.endswith('_LC_10m.tif'))
                dates,_=await data.listing(chip+'S2/')
                # Use source-image geometry only; do not read new label contents.
                _,first_files=await data.listing(dates[0]);red=next(n for n in first_files if '_B04_' in n)
                _,_,crs,_,bounds=await data.asset(red)
                w,s,e,n=transform_bounds(crs,'EPSG:4326',*bounds);centre=[(w+e)/2,(s+n)/2]
                if any(distance(centre,c)<150 for c in centres+old_centres):
                    rejected.append({'chip':chip,'reason':'Geographic separation <150km'});continue
                split='train' if selected<4 else 'validation' if selected<6 else 'test'
                manifest.append(dict(region=region,tile=tile,chip=chip,label=label,split=split,centre=centre,bounds_wgs84=[w,s,e,n],dates=dates))
                centres.append(centre);selected+=1
                print('Prepared',region,split,chip,flush=True)
                if selected==9:break
            if selected!=9:raise ValueError(f'Insufficient geographically separated {region} tiles: {selected}; no relaxed selection allowed')
    result=dict(frozen_at=datetime.now(timezone.utc).isoformat(),protocol_sha256=sha((args.output/'independent-protocol.json').read_bytes()),samples=manifest,rejected=rejected,historical_tiles=sorted(excluded),minimum_separation_km=min(distance(a,b) for i,a in enumerate(centres) for b in centres[i+1:]),metadata_asset_sha256=data.assets)
    write(args.output/'manifest.json',result)

async def sample_data(data,sample):
    candidates=[]
    async def scene(date):
        _,files=await data.listing(date)
        scl_name=next(n for n in files if '_SCL_' in n)
        scl=await data.asset(scl_name);clear=scl[3]&np.isin(scl[0][0],[4,5,6,7])
        return (float(clear.mean()),date,files,clear,scl,scl_name)
    candidates=await asyncio.gather(*(scene(date) for date in sample['dates']))
    _,date,files,clear,scl,scl_name=sorted(candidates,key=lambda c:(-c[0],c[1]))[0]
    names=[next(n for n in files if '_'+band+'_' in n) for band in BANDS]
    bands=await asyncio.gather(*(data.asset(n) for n in names))
    label=await data.asset(sample['label'])
    if label[0].shape!=(2,256,256) or np.any(label[0][0]>7):raise ValueError('Invalid consensus label')
    if any(b[1]!=label[1] or b[2]!=label[2] for b in [scl,*bands]):raise ValueError('Scene/label alignment failure')
    if any(b[0].shape!=(1,256,256) for b in bands):raise ValueError('Unexpected source bands')
    valid=clear & label[3] & (label[0][0]>0)&(label[0][1]>=90)
    for band in bands:valid &= band[3]
    if not valid.any():
        meta={**{k:v for k,v in sample.items() if k!='dates'},'scene':date,'source_assets':[sample['label'],scl_name,*names], 'valid_pixels':0,'excluded_pixels':int(valid.size),'class_support':[0,0,0,0]}
        return np.empty((0,9),dtype='float32'),np.empty(0,dtype='uint8'),np.empty(0,dtype='uint8'),meta
    reflectance=np.clip(np.concatenate([b[0] for b in bands]).astype('float32')/10000,0,1)
    blue,green,red,nir,swir,swir2=reflectance
    ratio=lambda a,b:np.divide(a-b,a+b,out=np.zeros_like(a),where=np.abs(a+b)>1e-6)
    features=np.concatenate([reflectance,np.stack([ratio(nir,red),ratio(green,nir),ratio(swir,nir)])])
    rgb=np.rint(np.clip(reflectance[[2,1,0]]*637.5,0,255)).astype('uint8')
    # Match the application's alpha-aware 512 bilinear preprocessing.
    import base64
    rgba=np.concatenate([rgb,(valid*255).astype('uint8')[None]])
    rgb512,_=read_rgb(base64.b64decode(png_data_uri(rgba).split(',')[1]))
    y=TRUTH[label[0][0][valid]]
    x=features[:,valid].T
    old=OLD_MAP[predict_labels(rgb512)[1::2,1::2]][valid]
    meta={**{k:v for k,v in sample.items() if k!='dates'},'scene':date,'source_assets':[sample['label'],scl_name,*names], 'valid_pixels':int(valid.sum()),'excluded_pixels':int(valid.size-valid.sum()),'class_support':np.bincount(y,minlength=4).tolist()}
    return x,y,old,meta

def train(x,y,hidden):
    rng=np.random.default_rng(20261105);width=x.shape[1];n=len(x)
    weights=[rng.normal(0,.1,(width,hidden or 4)).astype('float32'),np.zeros(hidden or 4,dtype='float32')]
    if hidden:weights += [rng.normal(0,.1,(hidden,4)).astype('float32'),np.zeros(4,dtype='float32')]
    m=[np.zeros_like(w) for w in weights];v=[np.zeros_like(w) for w in weights];step=0
    for epoch in range(30):
        order=rng.permutation(n)
        for start in range(0,n,512):
            ix=order[start:start+512];a=x[ix];z=a@weights[0]+weights[1]
            h=np.maximum(z,0) if hidden else None
            logits=h@weights[2]+weights[3] if hidden else z
            probs=np.exp(logits-logits.max(1,keepdims=True));probs/=probs.sum(1,keepdims=True)
            probs[np.arange(len(ix)),y[ix]]-=1;probs/=len(ix)
            if hidden:
                dz=(probs@weights[2].T)*(z>0)
                grads=[a.T@dz+1e-4*weights[0],dz.sum(0),h.T@probs+1e-4*weights[2],probs.sum(0)]
            else:grads=[a.T@probs+1e-4*weights[0],probs.sum(0)]
            step+=1
            for j,g in enumerate(grads):
                m[j]=.9*m[j]+.1*g;v[j]=.999*v[j]+.001*g*g
                weights[j]-=.003*(m[j]/(1-.9**step))/(np.sqrt(v[j]/(1-.999**step))+1e-8)
    return weights

def predict(x,weights):
    if not np.isfinite(x).all() or any(not np.isfinite(w).all() for w in weights):raise ValueError('Nonfinite candidate input or weights')
    z=x@weights[0]+weights[1]
    if len(weights)==4:z=np.maximum(z,0)@weights[2]+weights[3]
    if not np.isfinite(z).all():raise ValueError('Nonfinite candidate logits; evaluation cannot be scored')
    return z.argmax(1)

def support(samples,split):
    counts=np.sum([m['class_support'] for m in samples],axis=0) if samples else np.zeros(4)
    chips=np.sum([np.array(m['class_support'])>0 for m in samples],axis=0) if samples else np.zeros(4)
    minpix=5000 if split=='train' else 2000;minchips=2 if split=='validation' else 3
    return {'counts':counts.tolist(),'chips_per_class':chips.tolist(),'qualified':bool(np.all(counts>=minpix)&np.all(chips>=minchips))}

async def develop(args):
    if (args.output/'selection.json').exists():raise ValueError('Selection already frozen')
    manifest=json.loads((args.output/'manifest.json').read_text());sets={'train':[],'validation':[]}
    async with Data(args.cache) as data:
        for sample in manifest['samples']:
            if sample['split']=='test':continue
            sets[sample['split']].append(await sample_data(data,sample))
            print('Loaded',sample['split'],sample['chip'],flush=True)
    rng=np.random.default_rng(20261105);xx=[];yy=[]
    for x,y,old,meta in sets['train']:
        chosen=[]
        for c in range(4):
            pool=np.flatnonzero(y==c)
            if len(pool):chosen.extend(rng.choice(pool,min(512,len(pool)),replace=False))
        ix=np.array(chosen,dtype='int64');xx.append(x[ix]);yy.append(y[ix])
    x=np.concatenate(xx);y=np.concatenate(yy);mean=x.mean(0);std=np.maximum(x.std(0),1e-3);x=(x-mean)/std
    centroid=np.stack([x[y==c,:3].mean(0) if np.any(y==c) else np.zeros(3) for c in range(4)])
    majority=int(np.bincount(np.concatenate([s[1] for s in sets['train']]),minlength=4).argmax())
    candidates={};artifacts={}
    for name,hidden in [('spectral-linear',0),('spectral-mlp32',32)]:
        started=time.monotonic();weights=train(x,y,hidden)
        filename=args.output/(name+'.npz');np.savez(filename,mean=mean,std=std,centroid=centroid,majority=majority,**{f'w{i}':w for i,w in enumerate(weights)})
        matrix=np.zeros((4,4),dtype='int64');rows=[]
        for sx,sy,old,meta in sets['validation']:
            if not len(sy):continue
            cm=confusion(sy,predict((sx-mean)/std,weights));matrix+=cm;rows.append({**meta,'metrics':metrics(cm)})
        candidates[name]={'metrics':metrics(matrix),'samples':rows,'training_seconds':time.monotonic()-started}
        artifacts[name]=sha(filename.read_bytes())
    selected=max(candidates,key=lambda n:(candidates[n]['metrics']['mean_iou'],candidates[n]['metrics']['balanced_accuracy'],n=='spectral-linear'))
    result={'frozen_at':datetime.now(timezone.utc).isoformat(),'manifest_sha256':sha((args.output/'manifest.json').read_bytes()),'selected':selected,'artifact_sha256':artifacts,'candidates':candidates,'support':{split:support([s[3] for s in rows],split) for split,rows in sets.items()},'assets':data.assets,'training_membership':'Only new manifest train chips; no pretraining','production_model_sha256':MODEL_SHA256,'final_test_opened':False}
    write(args.output/'selection.json',result)
    print('Frozen selected candidate',selected,flush=True)

async def final(args):
    selection=json.loads((args.output/'selection.json').read_text());manifest=json.loads((args.output/'manifest.json').read_text())
    if sha((args.output/'manifest.json').read_bytes())!=selection['manifest_sha256']:raise ValueError('Manifest changed after selection')
    name=selection['selected'];artifact=args.output/(name+'.npz')
    if sha(artifact.read_bytes())!=selection['artifact_sha256'][name]:raise ValueError('Candidate changed after selection')
    # Exclusive marker enforces a single final-test invocation. Failed runs require
    # documented recovery, never a silent overwrite or selection adjustment.
    marker=args.output/'final-test-opened.json'
    with marker.open('x') as f:json.dump({'at':datetime.now(timezone.utc).isoformat(),'selection_sha256':sha((args.output/'selection.json').read_bytes())},f)
    model=np.load(artifact);mean=model['mean'];std=model['std'];weights=[model[f'w{i}'] for i in range(4 if name.endswith('32') else 2)]
    matrices={n:np.zeros((4,4),dtype='int64') for n in ('candidate','current','majority','rgb_centroid')};rows=[];times=[]
    async with Data(args.cache) as data:
        for sample in manifest['samples']:
            if sample['split']!='test':continue
            x,y,old,meta=await sample_data(data,sample)
            if not len(y):rows.append({**meta,'excluded':'No valid pixels'});continue
            started=time.monotonic();z=(x-mean)/std;p=predict(z,weights);times.append(time.monotonic()-started)
            predictions={'candidate':p,'current':old,'majority':np.full(len(y),int(model['majority'])),'rgb_centroid':np.square(z[:,:3,None]-model['centroid'].T[None]).sum(1).argmin(1)}
            scene={}
            for key,pr in predictions.items():
                cm=confusion(y,pr);matrices[key]+=cm;scene[key]=metrics(cm)
            rows.append({**meta,'models':scene});print('Final evaluated',sample['region'],sample['chip'],flush=True)
            write(args.output/'final-progress.json',{'samples':rows})
    scored=[r for r in rows if 'models' in r];aggregate={n:metrics(m) for n,m in matrices.items()}
    bootstrap=np.random.default_rng(20261105);intervals={}
    for key in ('candidate','current','majority','rgb_centroid'):
        cms=np.array([r['models'][key]['confusion_matrix'] for r in scored]);draws=[]
        for _ in range(2000):
            m=metrics(cms[bootstrap.integers(len(cms),size=len(cms))].sum(0));draws.append([m['pixel_accuracy'],m['mean_iou'],m['balanced_accuracy'],m['macro_f1']])
        intervals[key]=dict(zip(('pixel_accuracy','mean_iou','balanced_accuracy','macro_f1'),np.quantile(draws,[.025,.975],axis=0).T.tolist()))
    test_support=support(rows,'test');m=aggregate['candidate']
    gates={'support':selection['support']['train']['qualified'] and selection['support']['validation']['qualified'] and test_support['qualified'], 'pixel_accuracy':m['pixel_accuracy']>=.70,'mean_iou':m['mean_iou']>=.5,'balanced_accuracy':m['balanced_accuracy']>=.6,'class_iou':all(v is not None and v>=.25 for v in m['class_iou'].values()),'beats_majority':m['pixel_accuracy']>aggregate['majority']['pixel_accuracy'],'beats_current_iou':m['mean_iou']>=aggregate['current']['mean_iou']+.05,'latency':max(times)<1}
    report={'completed_at':datetime.now(timezone.utc).isoformat(),'selected':name,'qualification':all(gates.values()),'gates':gates,'metrics':aggregate,'bootstrap_95_scene_intervals':intervals,'geography':{region:{key:metrics(np.sum([r['models'][key]['confusion_matrix'] for r in scored if r['region']==region],axis=0)) for key in matrices} for region in ('af','as','au','eu','na','sa')},'support':test_support,'samples':rows,'assets':data.assets,'inference_seconds':times,'peak_process_rss_mib':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024**2,'limitations':['One chip per independent geographic tile, 18 geographic units; no calibrated confidence.','Four grouped classes cannot validate five original model classes or individual buildings/roads.','2018 annual consensus labels versus one clear observation; high-consensus mask excludes ambiguity.','Existing checkpoint upstream membership unknown; new candidate has no pretraining.','No production model replacement is performed by this experiment.','Candidate uses six bands plus three indices, unlike production RGB. Operational integration is required even if scientific gates pass.']}
    write(args.output/'independent-final.json',report);print(json.dumps({'qualified':report['qualification'],'gates':gates,'metrics':aggregate},indent=2))

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('stage',choices=('prepare','develop','final'));parser.add_argument('--cache',type=Path,required=True);parser.add_argument('--output',type=Path,required=True);args=parser.parse_args();args.output.mkdir(parents=True,exist_ok=True)
    asyncio.run(globals()[args.stage](args))
