"""Freeze new final geography, acquire exact inputs, then evaluate once without fitting."""
import argparse,asyncio,collections,json,resource,sys,time,zipfile
from datetime import datetime,timezone
from pathlib import Path
import httpx
import numpy as np
from rasterio.io import MemoryFile
sys.path.insert(0,str(Path.cwd()/'scripts'))
from independent_landcover import sha,write,distance,metrics,confusion,OLD_MAP
from acquire_dynamicworld import label_grid,features,matching_acquisition,run as assemble
from recover_dynamicworld_cog import run as recover
DEV=Path('backend/validation/dynamicworld-20261107T0353Z')
OUT=Path('backend/validation/dynamicworld-final-20261108')
SEED='SatQuery-DW-final-20261108-v1'

def freeze():
 assert not OUT.exists(), 'Preserve existing final experiment'
 result=json.loads((DEV/'results.json').read_text());assert result['ready_for_untouched_test']
 chosen_checkpoint=DEV/f"epoch-{result['selected']}.pt"
 assert sha(chosen_checkpoint.read_bytes())==result['candidates'][result['selected']]['artifact_sha256']
 exclusions={};centres=[]
 paths=['backend/validation/completion-20261105T230416/manifest.json',
 'backend/validation/expanded-geography-20261106T163100Z/development-manifest.json',
 'backend/validation/renewed-20261106T055211Z/tree-development/development-manifest.json',
 'backend/validation/continuation-20261106T010739/external-protocol.json',
 'backend/validation/continuation-20261106T010739/external-corrected/external-protocol.json',
 str(DEV/'development-manifest.json'),str(DEV/'pilot-geography-check.json')]
 for name in paths:
  path=Path(name);exclusions[name]=sha(path.read_bytes());d=json.loads(path.read_text())
  centres.extend(s['centre'] for s in d.get('samples',[]));centres.extend(d.get('pilot_centres',[]))
 with zipfile.ZipFile(DEV/'Experts_tiles.zip') as z:
  entries=[n for n in z.namelist() if n.startswith('Experts/') and n.endswith('.tif')]
  names={Path(n).stem:n for n in entries};assert len(names)==len(entries)
 rows=json.loads((DEV/'training-metadata.json').read_text()); chosen=[]
 for stratum in ['built','water','woody','other']:
  count=0
  for row in sorted(rows,key=lambda r:sha((SEED+r['dw_id']).encode())):
   if row['labeler']!='Experts' or row['dw_id'] not in names or float(row['Clouds'] or 0)>.05:continue
   fractions={'built':float(row['Built_Area'] or 0),'water':float(row['Water'] or 0),'woody':float(row['Trees'] or 0)+float(row['Scrub'] or 0),'other':sum(float(row[k] or 0) for k in ['Grass','Crops','Bare_Ground','Snow_Ice'])}
   category='built' if fractions['built']>=.05 else max(fractions,key=fractions.get)
   if category!=stratum:continue
   tile=row['S2_GEE_ID'].rsplit('_T',1)[-1];centre=[float(row['lon']),float(row['lat'])]
   if any(distance(centre,p)<100 for p in centres):continue
   if any(s['tile']==tile or distance(centre,s['centre'])<100 for s in chosen):continue
   chosen.append({**row,'split':'test','tile':tile,'centre':centre,'stratum':stratum,'label_entry':names[row['dw_id']]});count+=1
   if count==12:break
  assert count==12,(stratum,count)
 assert len(chosen)==48
 original=json.loads((DEV/'protocol.json').read_text())
 protocol={k:original[k] for k in ['source','license','attribution','archive_sha256','metadata_sha256','raster','class_mapping','mask','gates']}
 protocol.update({'frozen_at':datetime.now(timezone.utc).isoformat(),'stage':'one untouched spatial final test; no fitting or candidate reselection','seed':SEED,'selection':'Experts training-archive labels never previously opened at these centres; same metadata strata/cloud rule; SHA256(seed+ID), 12 per built/water/woody/other, distinct MGRS tiles and >=100km from every listed prior centre and each selected centre. No substitutions after acquisition or label outcomes. Filenames/metadata only during selection.','excluded_manifests':exclusions,'script_sha256':sha(Path(__file__).read_bytes()),'shared_source_sha256':{p:sha(Path(p).read_bytes()) for p in ['scripts/acquire_dynamicworld.py','scripts/recover_dynamicworld_cog.py','scripts/develop_expanded_satellite_unet.py','scripts/independent_landcover.py','backend/app/landcover.py','backend/app/landcover_metrics.py']},'development_results_sha256':sha((DEV/'results.json').read_bytes()),'checkpoint':str(chosen_checkpoint),'checkpoint_sha256':sha(chosen_checkpoint.read_bytes()),'support':{'minimum_chips':36,'pixels_per_class':20000,'regions_per_class':8},'training_majority':int(np.argmax(json.loads((DEV/'support.json').read_text())['support']['train']['counts'])),'baselines':['training-majority','preserved production RGB gain2.5/app bilinear512 then nearest256','fixed prior LCN epoch40'],'evaluation':'One pass of selected fixed model on all supported test pixels; no post-test tuning. Per-class precision/recall/F1/IoU, confusion, per-tile/stratum/biome/hemisphere, region-bootstrap95% 2000 draws seed20261108, CPU forward latency and RSS. Same four gates as development; support failure bars qualification. No evaluation on a smaller acquired manifest.','request_limits':'At most48 EarthSearch catalogue requests plus336 public asset windows, serial30s no retries; missing exact acquisitions retained. Only for those missing, at most48 CDSE catalogue/process pairs, serial60s no processing retries; stop on authentication/quota/transport/alignment failure. Cached records reused. No paid services.','limitations':['A new spatial holdout within the same expert-annotated dataset, not an independent annotation campaign or global prevalence estimate.','Single expert annotations may be incomplete. Reprocessed imagery may differ from original label imagery.','Four grouped multispectral classes cannot validate separate building/road classes or replace the RGB upload model.','Original production checkpoint upstream membership is unknown.','Final scores never used for training, checkpoint reselection or threshold changes.']})
 OUT.mkdir();(OUT/'data').mkdir()
 (OUT/'Experts_tiles.zip').symlink_to((DEV/'Experts_tiles.zip').resolve())
 write(OUT/'protocol.json',protocol)
 write(OUT/'final-manifest.json',{'protocol_sha256':sha((OUT/'protocol.json').read_bytes()),'samples':chosen,'counts':dict(collections.Counter(s['stratum'] for s in chosen)),'minimum_previous_km':min(distance(s['centre'],p) for s in chosen for p in centres),'minimum_pairwise_km':min(distance(a['centre'],b['centre']) for i,a in enumerate(chosen) for b in chosen[i+1:]),'final_test_opened':False})
 write(OUT/'pilot-geography-check.json',{'passed':True,'pilot_centres':centres,'label_pixels_read':False})
 print('Frozen 48 new test locations before reading any final labels',flush=True)

def verify_protocol():
 protocol=json.loads((OUT/'protocol.json').read_text());manifest=json.loads((OUT/'final-manifest.json').read_text())
 assert manifest['protocol_sha256']==sha((OUT/'protocol.json').read_bytes())
 assert protocol['script_sha256']==sha(Path(__file__).read_bytes())
 for p,digest in protocol['shared_source_sha256'].items():assert sha(Path(p).read_bytes())==digest,p
 assert sha(Path(protocol['checkpoint']).read_bytes())==protocol['checkpoint_sha256']
 for p,digest in protocol['excluded_manifests'].items():assert sha(Path(p).read_bytes())==digest,p
 assert sha((OUT/'Experts_tiles.zip').read_bytes())==protocol['archive_sha256']
 return protocol,manifest

def acquire():
 protocol,manifest=verify_protocol();unavailable=[]
 ledger=OUT/'labels-opened.json'
 if not ledger.exists():write(ledger,{'at':datetime.now(timezone.utc).isoformat(),'meaning':'Final labels consumed for frozen acquisition/mask/support; never reuse for tuning. Model evaluation still requires complete data and audit.','protocol_sha256':sha((OUT/'protocol.json').read_bytes())})
 with httpx.Client(timeout=httpx.Timeout(30,connect=10),trust_env=False) as client:
  for sample in manifest['samples']:
   key=sha(sample['dw_id'].encode())
   if (OUT/'data'/(key+'.json')).exists():continue
   catalogue=OUT/'data'/(key+'-earthsearch.json')
   if not catalogue.exists():
    lon,lat=sample['centre'];day=datetime.strptime(sample['dw_id'].rsplit('-',1)[1],'%Y%m%d').strftime('%Y-%m-%d')
    response=client.get('https://earth-search.aws.element84.com/v1/search',params={'collections':'sentinel-2-l2a','bbox':f'{lon-.01},{lat-.01},{lon+.01},{lat+.01}','datetime':day+'T00:00:00Z/'+day+'T23:59:59Z','limit':100});response.raise_for_status();write(catalogue,response.json())
   payload=json.loads(catalogue.read_text())
   assert type(payload.get('numberMatched')) is int and 0<=payload['numberMatched']<=100 and len(payload['features'])==payload['numberMatched']
   try:recover(OUT,catalogue,sample['dw_id'],manifest_name='final-manifest.json')
   except ValueError as exc:
    if str(exc)!='No exact matching acquisition in alternative catalogue':raise
    unavailable.append(sample['dw_id']);print('Public exact acquisition unavailable:',sample['dw_id'],flush=True)
 write(OUT/'public-availability.json',{'missing_public':unavailable})
 asyncio.run(assemble(OUT,False,final=True))
 print('All 48 final acquisitions assembled',flush=True)

def evaluate():
 sys.path.insert(0,'qa-output/spatial-20261106T161616Z/torch-packages')
 import torch,base64
 from develop_expanded_satellite_unet import make_model,normalize
 from app.landcover import read_rgb,predict_labels,png_data_uri
 protocol,manifest=verify_protocol();dataset=json.loads((OUT/'dataset.json').read_text())
 assert len(dataset['samples'])==len(manifest['samples'])==48 and dataset['final_test_opened']
 assert dataset['manifest_sha256']==sha((OUT/'final-manifest.json').read_bytes())
 assert not (OUT/'results.json').exists() and not (OUT/'evaluation-started.json').exists()
 arrays=[];input_hashes=set();label_hashes=set();support=np.zeros(4,dtype='int64');regions=np.zeros(4,dtype='int64');excluded=[]
 with zipfile.ZipFile(OUT/'Experts_tiles.zip') as archive:
  for frozen,row in zip(manifest['samples'],dataset['samples'],strict=True):
   key=sha(frozen['dw_id'].encode());assert row==json.loads((OUT/'data'/(key+'.json')).read_text())
   for a,b in [('id','dw_id'),('split','split'),('tile','tile'),('stratum','stratum'),('centre','centre'),('label_product','S2_PRODUCT_ID')]:assert row[a]==frozen[b]
   assert matching_acquisition(row['label_product'],row['resolved_processing_product'])
   raw=(OUT/'data'/(key+'.tif')).read_bytes();assert sha(raw)==row['raw_raster_sha256']
   labels,transform,_,crs,digest=label_grid(archive,frozen);assert digest==row['label_sha256'] and digest not in label_hashes;label_hashes.add(digest)
   with MemoryFile(raw) as mem,mem.open() as ds:
    assert ds.crs==crs and ds.transform.almost_equals(transform) and list(ds.transform)==row['transform'] and ds.crs.to_string()==row['crs'];values=ds.read()
   assert np.isfinite(values).all() and set(np.unique(values[7])).issubset({0,1})
   x,clear,y=features(values,labels);path=OUT/'data'/(key+'.npz');assert sha(path.read_bytes())==row['npz_sha256']
   with np.load(path,allow_pickle=False) as saved:
    for name,value in [('x',x),('clear',clear),('y',y)]:assert np.array_equal(saved[name],value),(row['id'],name)
   counts=np.bincount(y[y!=255],minlength=4);assert counts.tolist()==row['class_support'] and counts.sum()==row['valid_pixels']
   if not counts.sum():excluded.append(row);continue
   fingerprint=sha(values[:6].tobytes());assert fingerprint not in input_hashes;input_hashes.add(fingerprint)
   support+=counts;regions+=counts>0;arrays.append((x,clear,y,row,frozen))
 # Check duplicates against all development inputs, including both training and validation.
 for row in json.loads((DEV/'dataset.json').read_text())['samples']:
  if row['valid_pixels']:
   with MemoryFile((DEV/'data'/(sha(row['id'].encode())+'.tif')).read_bytes()) as mem,mem.open() as ds:assert sha(ds.read()[:6].tobytes()) not in input_hashes
 checks={'chips':len(arrays)>=protocol['support']['minimum_chips'],'class_pixels':bool((support>=protocol['support']['pixels_per_class']).all()),'regions':bool((regions>=protocol['support']['regions_per_class']).all())}
 write(OUT/'audit.json',{'verified_samples':48,'support_checks':checks,'support':support.tolist(),'regions_per_class':regions.tolist(),'usable_chips':len(arrays),'excluded':excluded,'raw_npz_labels_grids_equal':True,'duplicate_inputs':0,'final_test_opened':True})
 assert all(checks.values()),'Final support fails; no model qualification or subset evaluation'
 with (OUT/'evaluation-started.json').open('x') as stream:json.dump({'at':datetime.now(timezone.utc).isoformat(),'checkpoint_sha256':protocol['checkpoint_sha256']},stream)
 torch.set_num_threads(2);model=make_model();saved=torch.load(protocol['checkpoint'],weights_only=True,map_location='cpu');model.load_state_dict(saved['state_dict']);model.eval()
 prior_path=Path('backend/validation/expanded-geography-20261106T163100Z/epoch-40.pt')
 assert sha(prior_path.read_bytes())=='2682b86e79f4175cdcb5747e55b77197f1cbcb3541d02b958faa35d142b25e54'
 prior_saved=torch.load(prior_path,weights_only=True,map_location='cpu');prior=make_model();prior.load_state_dict(prior_saved['state_dict']);prior.eval()
 matrices={name:np.zeros((4,4),dtype='int64') for name in ['candidate','production','training_majority','prior_lcn_epoch40']};rows=[];timings=[];groups={k:{} for k in ['stratum','biome_name','hemisphere']}
 with torch.inference_mode():
  for x,clear,y,meta,frozen in arrays:
   tensor=torch.from_numpy(normalize(x,clear,saved['mean'].numpy(),saved['std'].numpy())[None]);start=time.monotonic();logits=model(tensor);timings.append(time.monotonic()-start);assert torch.isfinite(logits).all()
   pred=logits.argmax(1)[0].numpy();mask=y!=255;m=confusion(y[mask],pred[mask]);matrices['candidate']+=m
   rows.append({**meta,'metrics':metrics(m)})
   for key in groups:
    category=frozen[key];groups[key].setdefault(category,np.zeros((4,4),dtype='int64'));groups[key][category]+=m
   rgb=np.round(np.clip(x[[2,1,0]]*2.5,0,1)*255).astype('uint8');rgba=np.concatenate([rgb,(clear.astype('uint8')*255)[None]])
   rgb512,_=read_rgb(base64.b64decode(png_data_uri(rgba).split(',')[1]));production=OLD_MAP[predict_labels(rgb512)[1::2,1::2]]
   matrices['production']+=confusion(y[mask],production[mask]);matrices['training_majority']+=confusion(y[mask],np.full(mask.sum(),protocol['training_majority']))
   logits=prior(torch.from_numpy(normalize(x,clear,prior_saved['mean'].numpy(),prior_saved['std'].numpy())[None]));assert torch.isfinite(logits).all();p=logits.argmax(1)[0].numpy();matrices['prior_lcn_epoch40']+=confusion(y[mask],p[mask])
 m=metrics(matrices['candidate']);gates={key:m[key]>=threshold for key,threshold in protocol['gates'].items() if key!='every_class_iou'};gates['every_class_iou']=all(v is not None and v>=protocol['gates']['every_class_iou'] for v in m['class_iou'].values());gates['support']=all(checks.values())
 rng=np.random.default_rng(20261108);cms=np.array([r['metrics']['confusion_matrix'] for r in rows]);keys=['pixel_accuracy','mean_iou','balanced_accuracy','macro_f1'];draws=[]
 for _ in range(2000):
  b=metrics(cms[rng.integers(len(cms),size=len(cms))].sum(0));draws.append([b[k] for k in keys])
 assert all(int(cm.sum())==int(support.sum()) for cm in matrices.values())
 write(OUT/'results.json',{'candidate_checkpoint_sha256':protocol['checkpoint_sha256'],'metrics':m,'gates':gates,'statistical_gates_passed':all(gates.values()),'baselines':{k:metrics(cm) for k,cm in matrices.items() if k!='candidate'},'samples':rows,'geographic_groups':{key:{name:metrics(cm) for name,cm in entries.items()} for key,entries in groups.items()},'bootstrap95':dict(zip(keys,np.quantile(draws,[.025,.975],axis=0).T.tolist())),'bootstrap_regions':len(cms),'excluded':excluded,'median_forward_ms':float(np.median(timings)*1000),'p95_forward_ms':float(np.quantile(timings,.95)*1000),'peak_rss_mib':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024**2,'final_test_opened':True,'evaluation_passes':1,'production_model_changed':False,'limitations':protocol['limitations']})
 print(json.dumps({'metrics':m,'gates':gates},indent=2),flush=True)

if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('stage',choices=['freeze','acquire','evaluate']);args=p.parse_args()
 {'freeze':freeze,'acquire':acquire,'evaluate':evaluate}[args.stage]()
