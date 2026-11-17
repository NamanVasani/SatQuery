"""Development diagnostics only; never accesses old final observations."""
import asyncio,json,sys,time
from pathlib import Path
import numpy as np
ROOT=Path(__file__).resolve().parents[3];OUT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/'scripts'));sys.path.insert(0,str(ROOT/'qa-output/spatial-20261106T161616Z/torch-packages'))
import torch
from develop_satellite_unet import dense_grid,normalize,make_model,OfflineData
from independent_landcover import confusion,metrics,write,sha
async def main():
 r=json.loads((OUT/'results.json').read_text()); manifest=json.loads((OUT/'development-manifest.json').read_text()); model=make_model();saved=torch.load(OUT/f"epoch-{r['selected']}.pt",weights_only=True,map_location='cpu');model.load_state_dict(saved['state_dict']);model.eval();torch.set_num_threads(2)
 mean,std=saved['mean'].numpy(),saved['std'].numpy();model.to('mps');cms={s:np.zeros((4,4),dtype='int64') for s in ['train','validation']};raw={s:np.zeros((7,4),dtype='int64') for s in cms};parity={};elapsed=[]
 async with OfflineData(ROOT/'qa-output/completion-20261105T230416/independent-data') as data:
  with torch.inference_mode():
   for s in manifest['samples']:
    x,c,y,meta=await dense_grid(data,s)
    if not meta['valid_pixels']:continue
    a=torch.from_numpy(normalize(x,c,mean,std)[None]);start=time.monotonic();gpu=model(a.to('mps')).cpu();elapsed.append(time.monotonic()-start);pred=gpu.argmax(1)[0].numpy();valid=y!=255;cms[s['split']]+=confusion(y[valid],pred[valid]);label=await data.asset(s['label']);truth=label[0][0];raw[s['split']]+=np.bincount((truth[valid].astype('int64')-1)*4+pred[valid],minlength=28).reshape(7,4)
    if not parity and s['split']=='validation':
     model.cpu();cpu=model(a);model.to('mps');delta=float((cpu-gpu).abs().max());agreement=float((cpu.argmax(1)==gpu.argmax(1)).float().mean());parity={'chip':s['chip'],'max_logit_difference':delta,'argmax_agreement':agreement};assert agreement>.999
 assert cms['validation'].tolist()==r['candidates'][r['selected']]['metrics']['confusion_matrix']
 summaries={}
 for name,row in r['candidates'].items():
  tiles={};regions={}
  for s in row['samples']:
   cm=np.array(s['metrics']['confusion_matrix']);tiles.setdefault(s['tile'],np.zeros((4,4),dtype='int64'));tiles[s['tile']]+=cm;regions.setdefault(s['region'],np.zeros((4,4),dtype='int64'));regions[s['region']]+=cm
  matrices=np.stack(list(tiles.values()));rng=np.random.default_rng(20261106);keys=['pixel_accuracy','mean_iou','balanced_accuracy','macro_f1'];draws=[]
  for _ in range(2000):
   m=metrics(matrices[rng.integers(len(matrices),size=len(matrices))].sum(0));draws.append([m[k] for k in keys])
  summaries[name]={'bootstrap_95':dict(zip(keys,np.quantile(draws,[.025,.975],axis=0).T.tolist())),'tiles':{k:metrics(v) for k,v in tiles.items()},'continents':{k:metrics(v) for k,v in regions.items()},'median_inference_seconds':float(np.median(row['inference_seconds']))}
 write(OUT/'supplement.json',{'selected_split_metrics':{s:metrics(cm) for s,cm in cms.items()},'raw7class_to4prediction_confusions':{s:cm.tolist() for s,cm in raw.items()},'raw_class_order':['water','artificial','natural_bare','snow','woody','cultivated','herbaceous'],'uncertainty':summaries,'mps_cpu_parity':parity,'assets_verified':len(data.assets),'final_test_opened':False})
 print('Selected train',metrics(cms['train']));print('CPU/GPU parity',parity)
asyncio.run(main())
