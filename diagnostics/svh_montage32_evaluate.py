"""Measure overlap with official highlights only after both sets of play lists are frozen."""
import os
import csv
import json
from collections import Counter
from itertools import groupby
from pathlib import Path
from statistics import mean

import numpy as np

from svh_montage32_prepare import DOC, ROSTER, RUN, read, save_once, sha

TRUTH=Path(os.environ.get("JEV_BENCHMARK_ROOT", os.path.expanduser("~/.local/share/highlightjev/benchmark_data")) + "/SVHighlights/annotations/label.json")


def runs(indicators,end):
    out=[]
    for flag,seq in groupby(enumerate(indicators),key=lambda z:z[1]):
        idx=[i for i,_ in seq]
        if flag:out.append((2*idx[0],min(end,2*(idx[-1]+1))))
    return out


def score(clips,gts):
    spans=[(c['start'],c['end']) for c in clips]
    # Touching playback intervals constitute one continuous shot of the broadcast.
    union=[]
    for a,b in spans:
        if union and a==union[-1][1]:union[-1]=(union[-1][0],b)
        else:union.append((a,b))
    n=sum(b-a for a,b in union)
    gt=sum(b-a for a,b in gts)
    overlaps=[sum(max(0,min(b,d)-max(a,c)) for a,b in union) for c,d in gts]
    hit=sum(overlaps)
    return dict(seconds=n,segments=len(union),selected=len(clips),nonempty=int(n>0),hit_seconds=hit,
                hit=int(hit>0),coverage_pp=100*hit/gt if gt else None,
                precision_pp=100*hit/n if n else None,touched=sum(x>0 for x in overlaps),
                complete=sum(any(a<=c and d<=b for a,b in union) for c,d in gts))


def average(values):
    valid=[v for v in values if v is not None]
    return mean(valid) if valid else None


def compare(records,base,new):
    arms={r['vid']:{} for r in records}
    for r in records:arms[r['vid']][r['arm']]=r
    rng=np.random.default_rng(20261202)
    out={}
    for metric in ('hit_seconds','coverage_pp','precision_pp','hit','seconds'):
        ds=[row[new][metric]-row[base][metric] for row in arms.values()
            if row[new][metric] is not None and row[base][metric] is not None]
        if not ds:continue
        arr=np.array(ds)
        low,high=np.quantile(rng.choice(arr,(10000,len(ds)),replace=True).mean(axis=1),[.025,.975])
        out[metric]=dict(n=len(ds),mean=float(arr.mean()),ci95=[float(low),float(high)],
                         up=sum(x>0 for x in ds),same=sum(x==0 for x in ds),down=sum(x<0 for x in ds))
    return out


def csv_write(path,rows):
    with path.open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)


def main():
    sealed=read(RUN/'playlists.json')
    assert not sealed['labels_read'] and sealed['manifest_sha256']==sha(RUN/'manifest.json')
    games=read(RUN/'manifest.json')['games']
    for vid,checks in sealed['prediction_hashes'].items():
        assert all(sha(RUN/k/(vid+'.json'))==v for k,v in checks.items())
    assert sha(TRUTH)=='dea5697c5a736a9c7c2a926528ade204d6c75a56f1b9f8862808a76d763992f3'
    truth={x['vid']:x['saliency_scores'] for x in read(TRUTH)}
    with ROSTER.open() as f:
        official={r["vid"]:float(r["official_end"])-float(r["official_start"]) for r in csv.DictReader(f)}
    rows=[];audits=[]
    for g in games:
        v=g['vid']
        prediction=read(Path(g['m3_archive']))
        frozen_end=prediction.get('eval_end',int(g['duration']))
        end=min(official[v],frozen_end,2*len(truth[v]),g['duration'])
        assert 2*(len(truth[v])-1)<end<=2*len(truth[v])
        gt=runs(truth[v],end)
        assert set(truth[v])<={0,1} and gt
        opts={e['id']:e for e in g['events']}
        m5=read(RUN/'m5'/f'{v}.json'); m6=read(RUN/'m6'/f'{v}.json')
        plans=sealed['plans'][v]
        for arm,clips in plans.items():
            assert all(0<=c['start']<c['end']<=end for c in clips)
            rows.append(dict(vid=v,sport=g['sport'],split=g['split'],arm=arm,**score(clips,gt)))
        audits.append(dict(vid=v,sport=g['sport'],split=g['split'],
            changed_boundaries=sum(e['selected_variant_id']!=opts[e['id']]['baseline_variant_id'] for e in m5['events']),
            selected_before_final=len(m6['selected_before_final']),after_final=len(m6['selected_ids']),eval_end=end,
            rejected_by_final=len(m6['rejected_by_final']), identical_AB=plans['A']==plans['B'],
            identical_C_equal=plans['B_equal']==plans['C'],m6_reason='|'.join(m6['reason'])))
    sums={};comparisons={}
    for sp in ['eval','debug','all']:
        subset=[r for r in rows if r['split']==sp or sp=='all'];sums[sp]={}
        for arm in ['A','B','C','B_equal']:
            s=[r for r in subset if r['arm']==arm]
            agg={k:sum(r[k] for r in s) for k in
                 ['seconds','nonempty','selected','segments','hit_seconds','hit','touched','complete']}
            agg.update(n=len(s),mean_coverage_pp=average([r['coverage_pp'] for r in s]),
                       macro_precision_nonempty_pp=average([r['precision_pp'] for r in s]),
                       pooled_precision_pp=100*agg['hit_seconds']/agg['seconds'] if agg['seconds'] else None)
            sums[sp][arm]=agg
        comparisons[sp]={k:compare(subset,lo,hi) for k,lo,hi in [
            ('M5','A','B'),('M6_equal','B_equal','C'),('M6_budget','B','C')]}
        audits_sp=[r for r in audits if sp=='all' or r['split']==sp]
        sums[sp]['audit']=dict(opts_changed=sum(r['changed_boundaries'] for r in audits_sp),
             empty_after_stop=sum(r['selected_before_final']==0 for r in audits_sp),
             empty_after_final=sum(r['selected_before_final']>0 and r['after_final']==0 for r in audits_sp),
             n_before_final=sum(r['selected_before_final'] for r in audits_sp),n_after_final=sum(r['after_final'] for r in audits_sp),
             C_count_hist=dict(Counter(r['after_final'] for r in audits_sp)))
    csv_write(DOC/'montage_per_game.csv',rows);csv_write(DOC/'stage_decisions.csv',audits)
    save_once(DOC/'objective.json',dict(official_labels_sha256=sha(TRUTH),playlist_sha256=sha(RUN/'playlists.json'),
              arm_definitions={'A':'centered continuous greedy','B':'M5 boundary greedy','C':'M5 boundary and M6 choices',
                               'B_equal':'M5 greedy truncated to M6 selected count'},
              summary=sums,paired=comparisons))
    print(json.dumps(sums['eval'],ensure_ascii=False))
    print(json.dumps(comparisons['eval'],ensure_ascii=False))

if __name__=='__main__':
    main()
