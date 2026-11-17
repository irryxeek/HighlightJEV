"""Deterministic old-frame candidate construction; no labels or metric inputs."""
import hashlib
import json


def stable_bit(value):
    return int(hashlib.sha256(value.encode()).hexdigest(),16) % 2


def source_positions(row, clip):
    start,end=2*clip,2*(clip+1)
    ordered=sorted(range(len(row['frames'])),key=lambda p:(row['frames'][p]['pts'],p))
    local=[p for p in ordered if start<=row['frames'][p]['pts']<end][:4]
    before=[p for p in ordered if start-2<=row['frames'][p]['pts']<start]
    after=[p for p in ordered if end<=row['frames'][p]['pts']<=end+2]
    context=(before[-1:] if before else [])+(after[:1] if after else [])
    return local,context


def fact_view(row,pair,bank,count):
    shown={row['frames'][i]['id'] for i in pair['positions']}
    owned={}; buckets={}
    for side in ('A','B'):
        clip=pair[side]['clip_id'];start,end=pair[side]['interval']
        def key(f):
            local=all(start-.5<=t<=end+.5 for t in f['pts'])
            distance=min(abs(t-(start+end)/2) for t in f['pts'])
            return (not local,distance,f['id'])
        buckets[side]=sorted(bank,key=key)
    def render(facts):
        lines=['FACTS: ID|PTS seconds|image availability|old visibility|observation (old model, fallible)']
        for f in facts:
            visibility='sources_displayed' if set(f['frame_ids'])<=shown else 'text_only_context'
            lines.append(f"{f['id']}|{','.join(f'{t:.6f}' for t in f['pts'])}|{visibility}|{f['visibility']}|{f['text']}"+
                ('|missing:'+f['missing_evidence'] if f['missing_evidence'] else ''))
        return '\n'.join(lines)
    # Alternating acquisition, deterministic tie order and no per-arm differences.
    for rank in range(len(bank)):
        for side in ('A','B'):
            f=buckets[side][rank]
            if f['id'] in owned: continue
            trial=render(list(owned.values())+[f])
            if count(trial)<=1024: owned[f['id']]=f
    pair['F']=render(list(owned.values()))
    pair['F_tokens']=count(pair['F'])
    pair['facts']=list(owned.values())
    for side in ('A','B'):
        start,end=pair[side]['interval']
        pair[side]['direct_fact_ids']=[f['id'] for f in owned.values()
            if all(start-.5<=t<=end+.5 for t in f['pts']) and set(f['frame_ids'])<=shown
            and set(f['frame_ids']).intersection(pair[side]['local_frame_ids'])]
    return pair


def build(row,scores,raw_record,bank,count):
    import torch
    # Exact old native sort; alternatives use the separately specified ID tie rule.
    anchors=torch.argsort(torch.tensor(scores,dtype=torch.float32),descending=True).tolist()[:5]
    allowed={v['clip_id'] for v in row['choice_map'].values()}
    alternatives=sorted(allowed-set(anchors),key=lambda c:(-row['scores'][c],c))[:5]
    if len(anchors)!=5 or len(alternatives)!=5: raise ValueError('Insufficient fixed candidate slots')
    reasons={row['choice_map'][p['choice_id']]['clip_id']:p['reason']
             for p in raw_record['raw_parsed']['picks']}
    result=[]
    for rank,(anchor,other) in enumerate(zip(anchors,alternatives)):
        key=f"{row['vid']}__pair{rank:02d}"
        base_side='B' if stable_bit(key+'_orientation') else 'A'
        pair=dict(pair_id=key,vid=row['vid'],rank=rank,base_side=base_side,
                  base_clip_id=anchor,alternative_clip_id=other,positions=[])
        for side,clip in ((base_side,anchor),('B' if base_side=='A' else 'A',other)):
            local,context=source_positions(row,clip)
            pair[side]=dict(clip_id=clip,interval=[2*clip,2*(clip+1)],
                local_frame_ids=[row['frames'][p]['id'] for p in local],
                context_frame_ids=[row['frames'][p]['id'] for p in context],
                initial_reason=reasons.get(clip,''))
            pair['positions'].extend(local+context)
        pair['positions']=sorted(set(pair['positions']),key=lambda p:(row['frames'][p]['pts'],p))
        result.append(fact_view(row,pair,bank,count))
    return result
