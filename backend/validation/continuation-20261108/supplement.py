"""Descriptive post-selection metrics, without tuning or final-test access."""
import json,resource,sys,time
from pathlib import Path
import numpy as np
sys.path.insert(0,'qa-output/spatial-20261106T161616Z/torch-packages')
sys.path.insert(0,'scripts')
import torch
from develop_dynamicworld import load_data
from develop_expanded_satellite_unet import make_model,normalize
from independent_landcover import sha,metrics,confusion,write
out=Path('backend/validation/dynamicworld-20261107T0353Z'); evidence=Path(__file__).resolve().parent
assert not (evidence/'supplement.json').exists()
result=json.loads((out/'results.json').read_text()); selected=result['selected']
assert not result['final_test_opened']
checkpoint=out/f'epoch-{selected}.pt'
assert sha(checkpoint.read_bytes())==result['candidates'][selected]['artifact_sha256']
saved=torch.load(checkpoint,weights_only=True,map_location='cpu')
torch.set_num_threads(2);model=make_model();model.load_state_dict(saved['state_dict']);model.eval()
sets,support,excluded=load_data(out)
frozen={s['dw_id']:s for s in json.loads((out/'development-manifest.json').read_text())['samples']}
split_metrics={};grouped={key:{} for key in ['biome','hemisphere','stratum']};timings=[];exclusions={}
with torch.inference_mode():
 for split,rows in sets.items():
  cm=np.zeros((4,4),dtype='int64');ignored=0
  for x,clear,y,meta in rows:
   start=time.monotonic(); logits=model(torch.from_numpy(normalize(x,clear,saved['mean'].numpy(),saved['std'].numpy())[None]))
   elapsed=time.monotonic()-start;assert torch.isfinite(logits).all()
   pred=logits.argmax(1)[0].numpy();valid=y!=255
   m=confusion(y[valid],pred[valid]);cm+=m;ignored+=int((~valid).sum())
   if split=='validation':
    timings.append(elapsed)
    for key in grouped:
     category=frozen[meta['id']]['biome_name' if key=='biome' else key]
     grouped[key].setdefault(category,np.zeros((4,4),dtype='int64'));grouped[key][category]+=m
  split_metrics[split]=metrics(cm)
  zero=[r for r in excluded if r['split']==split]
  exclusions[split]={'zero_valid_chips':len(zero),'usable_chips':len(rows),'ignored_pixels_in_usable_chips':ignored,'ignored_pixels_in_zero_valid_chips':65536*len(zero),'total_crop_pixels':65536*(len(rows)+len(zero))}
  assert cm.sum()==sum(support[split]['counts'])
assert split_metrics['validation']==result['candidates'][selected]['metrics']
assert all(b['pixels']==split_metrics['validation']['pixels'] for b in result['baselines'].values())
assert all(sum(int(m.sum()) for m in categories.values())==split_metrics['validation']['pixels'] for categories in grouped.values())
summary={'selected':selected,'selected_checkpoint_sha256':sha(checkpoint.read_bytes()),'split_metrics':split_metrics,'validation_groups':{key:{name:metrics(m) for name,m in categories.items()} for key,categories in grouped.items()},'exclusions':exclusions,'median_validation_forward_ms':float(np.median(timings)*1000),'p95_validation_forward_ms':float(np.quantile(timings,.95)*1000),'supplement_peak_rss_mib':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024**2,'source_sha256':sha(Path(__file__).read_bytes()),'final_test_opened':False,'limitations':['Train scores describe fitting, not independent performance.','Validation selected one of the three frozen checkpoints; no hyperparameter adjustment followed.','Biome and hemisphere summaries are descriptive, prevalence-stratified and sometimes small.','Latency is single-process CPU forward timing, not full API or load-test latency.']}
write(evidence/'supplement.json',summary)
print(json.dumps({k:v for k,v in summary.items() if k not in ['validation_groups']},indent=2))
