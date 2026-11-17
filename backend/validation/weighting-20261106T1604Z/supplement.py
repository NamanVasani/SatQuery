"""Development-only baseline and region uncertainty; never opens final labels."""
import asyncio, json, sys, hashlib
from pathlib import Path
import numpy as np
ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/'scripts'))
from independent_landcover import Data,sample_data,confusion,metrics,write,BANDS
OUT=Path(__file__).resolve().parent
CACHE=ROOT/'qa-output/completion-20261105T230416/independent-data'
async def main():
 r=json.loads((OUT/'development-results.json').read_text()); m=json.loads((OUT/'development-manifest.json').read_text())
 assert {s['split'] for s in m['samples']}=={'train','validation'}
 majority=int(np.argmax(r['support']['train']['counts']))
 matrices={n:np.zeros((4,4),dtype='int64') for n in ('production','training_majority')}
 rows=[]
 async with Data(CACHE) as data:
  async def forbidden(*a,**k):raise RuntimeError('Offline-only development comparison: cache miss')
  data.get=forbidden
  for s in m['samples']:
   if s['split']!='validation':continue
   x,y,p,meta=await sample_data(data,s)
   if not len(y):continue
   for n,pred in [('production',p),('training_majority',np.full(len(y),majority))]:matrices[n]+=confusion(y,pred)
   rows.append(meta)
 rng=np.random.default_rng(20261106); summary={}
 for name,c in r['candidates'].items():
  tiles={}; regions={}
  for row in c['samples']:
   if 'metrics' not in row:continue
   cm=np.array(row['metrics']['confusion_matrix']); tiles.setdefault(row['tile'],np.zeros((4,4),dtype='int64'));tiles[row['tile']]+=cm
   regions.setdefault(row['region'],np.zeros((4,4),dtype='int64'));regions[row['region']]+=cm
  cms=np.stack(list(tiles.values())); draws=[]
  for _ in range(2000):
   mm=metrics(cms[rng.integers(len(cms),size=len(cms))].sum(0));draws.append([mm[k] for k in ('pixel_accuracy','mean_iou','balanced_accuracy','macro_f1')])
  summary[name]={'independent_tile_groups':len(cms),'bootstrap_95':dict(zip(('pixel_accuracy','mean_iou','balanced_accuracy','macro_f1'),np.quantile(draws,[.025,.975],axis=0).T.tolist())),'continents':{k:metrics(v) for k,v in regions.items()},'tiles':{k:metrics(v) for k,v in tiles.items()},'median_chip_inference_seconds':float(np.median(c['inference_seconds'])),'training_seconds':c['training_seconds']}
 bundles={'train':set(),'validation':set()}
 for s in m['samples']:
  names=[next(n for n in r['assets'] if n.startswith(s['dates'][0]) and '_'+b+'_' in n) for b in BANDS]
  bundles[s['split']].add(tuple(r['assets'][n] for n in names))
 assert not bundles['train']&bundles['validation']
 assert all(int(cm.sum())==r['candidates'][r['selected']]['metrics']['pixels'] for cm in matrices.values())
 write(OUT/'supplement.json',{'baselines':{k:metrics(v) for k,v in matrices.items()},'candidates':summary,'duplicate_six_band_bundles_across_splits':0,'temporal_scope':'2018 in both splits; temporal generalization not tested','final_test_opened':False,'production_model_sha256':hashlib.sha256((ROOT/'backend/models/landcover.onnx').read_bytes()).hexdigest()})
 print({k:metrics(v)['mean_iou'] for k,v in matrices.items()})
asyncio.run(main())
