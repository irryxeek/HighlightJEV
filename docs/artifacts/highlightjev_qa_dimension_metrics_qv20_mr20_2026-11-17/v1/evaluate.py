"""Recover original ordinal-QA single-dimension metrics; no model inference."""
import csv,json,math,os
from pathlib import Path
import numpy as np
from highlightjev.contracts import DIMENSIONS,Interval,ScoredInterval,dense_export,file_digest,grade,write_json
from highlightjev.evaluate_l1 import validate_dense
from highlightjev.query_transfer_analysis import checked_runtime,official_case_metrics

assert os.environ.get('CUDA_VISIBLE_DEVICES') == ''
ROOT=Path('/ssd/linyifei/highlightjev/runs/l1_decision_qv20_mr20_20261116_v1')
OUT=Path(__file__).resolve().parent
assert not (OUT/'results.json').exists(), 'Preserve already completed CPU evaluation'
scope=json.loads((ROOT/'scope.json').read_text())
old=json.loads((ROOT/'results.json').read_text())
rows=scope['cases']
assert len(rows)==40 and sum(r['dataset']=='qv' for r in rows)==20
ARMS=list(DIMENSIONS)+['QA5_max','TG_single']
protocol={'scope':'same fixed QV20 + Mr.HiSum20, full timelines','original_QA_grade':'0..5 plus U, seven-choice conditional expectation; U wins ties','original_QA_window_seconds':3,'arms':ARMS,'projection':'unchanged overlap-weighted export; QV2s / Mr1s; unknown=-1 with masks','metrics':'native QV VeryGood mAP/Hit1; Mr 5s AP50/AP15 and unchanged KTS15% summary F1','selection':'all original40, no label- or score-based subset','new_model_API_calls':0,'new_tokens':0,'new_GPU_seconds':0}
write_json(OUT/'protocol.json',protocol)
protected={str(ROOT/n):file_digest(ROOT/n) for n in ['scope.json','results.json','complete.json','evaluation_binding.json','metric_sources.json']}
curves={};details={}
for row in rows:
 key=row['key'];qa=Path(row['qa_source']);tg=Path(row['single_tg_source'])
 done=json.loads((qa/'complete.json').read_text())
 assert done['status']=='complete'
 for name in ['l1.json','dense.json']:
  assert file_digest(qa/name)==done['files'][name]
 for base,names in [(qa,['l1.json','dense.json','complete.json']),(tg,['dense.json','complete.json'])]:
  for n in names:protected[str(base/n)]=file_digest(base/n)
 l1=json.loads((qa/'l1.json').read_text())
 assert len(l1)==math.ceil(row['duration']/3)
 full=[]
 for i,w in enumerate(l1):
  assert w['status']=='complete' and set(w['dimensions'])==set(DIMENSIONS)
  assert w['interval']['start']==3*i and w['interval']['end']==min(3*i+3,row['duration'])
  assert all(grade(w['dimensions'][d]['probabilities'])==w['dimensions'][d] for d in DIMENSIONS)
  item=ScoredInterval(Interval(**w['interval']),w['dimensions'],w['status'])
  assert item.score==w['score']
  full.append(item)
 aggregate=dense_export(full,row['duration'],row['grid_seconds'])
 assert aggregate==json.loads((qa/'dense.json').read_text()), 'Original full max curve must exactly reproduce'
 curves[key]={'QA5_max':validate_dense(aggregate,row['duration'],row['grid_seconds']),
              'TG_single':validate_dense(json.loads((tg/'dense.json').read_text()),row['duration'],row['grid_seconds'])}
 details[key]={}
 for d in DIMENSIONS:
  items=[ScoredInterval(Interval(**w['interval']),{d:w['dimensions'][d]},w['status']) for w in l1]
  exported=dense_export(items,row['duration'],row['grid_seconds'])
  curves[key][d]=validate_dense(exported,row['duration'],row['grid_seconds'])
  unknown_seconds=sum((w['interval']['end']-w['interval']['start']) for w in l1 if w['dimensions'][d]['score'] is None)
  details[key][d]={'source_windows':len(l1),'unknown_source_windows':sum(w['dimensions'][d]['score'] is None for w in l1),
                  'unknown_seconds':unknown_seconds,'duration':row['duration'],'all_unknown':unknown_seconds==row['duration']}
write_json(OUT/'frozen_curves.json',curves)
write_json(OUT/'source_hashes_before.json',protected)
# Only after complete derived curves have been frozen, open annotation values.
binding,qv,helpers,h5py,_=checked_runtime(ROOT)
labels={str(x['qid']):x for x in map(json.loads,Path(binding['qv_labels']).read_text().splitlines())}
per_case={}
with h5py.File(binding['mr_labels'],'r') as mr:
 for row in rows:
  key=row['key'];per_case[key]=official_case_metrics(row,curves[key],labels,mr,qv,helpers)
  for arm,prior in [('QA5_max','QA5_original'),('TG_single','TG_single')]:
   assert all(abs(v-old['per_case'][key][prior][m])<1e-8 for m,v in per_case[key][arm].items()), (key,arm,'baseline metric mismatch')
summary={};unknown={}
for ds in ['qv','mrhisum']:
 own=[r for r in rows if r['dataset']==ds]
 metrics=list(per_case[own[0]['key']]['QA5_max'])
 summary[ds]={a:{m:float(np.mean([per_case[r['key']][a][m] for r in own])) for m in metrics} for a in ARMS}
 unknown[ds]={d:{'unknown_source_windows':sum(details[r['key']][d]['unknown_source_windows'] for r in own),
                 'source_windows':sum(details[r['key']][d]['source_windows'] for r in own),
                 'unknown_seconds_pct':100*sum(details[r['key']][d]['unknown_seconds'] for r in own)/sum(r['duration'] for r in own),
                 'all_unknown_videos':sum(details[r['key']][d]['all_unknown'] for r in own)} for d in DIMENSIONS}
assert all(file_digest(p)==sha for p,sha in protected.items())
assert not helpers['torch'].cuda.is_initialized()
result={'scope':protocol['scope'],'summary':summary,'per_case':per_case,'unknown':unknown,'details':details,'original_baselines_exactly_reproduced':True,'new_model_calls':0,'new_GPU_seconds':0,'interpretation':'Use each original dimension alone for HD ranking and unchanged summary selector, not a semantic dimension classification accuracy; previously viewed subsets; no cross-dataset comparison of metric definitions.'}
write_json(OUT/'results.json',result)
with (OUT/'per_case_metrics.csv').open('w') as f:
 writer=csv.writer(f);writer.writerow(['dataset','key','arm','metric','value'])
 for row in rows:
  for arm,ms in per_case[row['key']].items():
   for m,v in ms.items():writer.writerow([row['dataset'],row['key'],arm,m,v])
write_json(OUT/'verification_receipt.json',{'protected_sources':len(protected),'source_hashes_unchanged':True,'reparsed_original_grade_probabilities':True,'original_max_curves_equal':True,'original_QA_TG_per_video_metrics_equal':True,'new_model_calls':0,'new_experiment_tokens':0,'GPU_allocations':0,'new_GPU_seconds':0,'CUDA_initialized':False,'script_sha256':file_digest(__file__),'result_sha256':file_digest(OUT/'results.json')})
print(json.dumps({'summary':summary,'unknown':unknown},indent=2))
