"""Deterministic candidate/time coverage reader over immutable old facts.

No value text, scores, labels, new embeddings or model calls enter this reader.
The old time-group/uncertainty floor and old rendering order remain unchanged.
"""
import copy
from .fact_contract import render_facts as _render_facts

POLICY = 'candidate_temporal_coverage_v1'


def evidence_roles(facts, candidates, tolerance=0.5):
    """Use actual observed PTS, never the interval between two sparse samples."""
    roles = {f['id']: set() for f in facts}
    points = sorted({p for f in facts for p in f['pts']})
    for clip in sorted(set(candidates)):
        lo, hi = 2*clip-tolerance, 2*(clip+1)+tolerance
        before = max((p for p in points if p < lo), default=None)
        after = min((p for p in points if p > hi), default=None)
        for fact in facts:
            pts = fact['pts']
            if any(lo <= p <= hi for p in pts):
                roles[fact['id']].add((clip, 'local'))
            if before is not None and before in pts:
                roles[fact['id']].add((clip, 'before'))
            if after is not None and after in pts:
                roles[fact['id']].add((clip, 'after'))
    return roles


def read_facts(old, candidates, token_count, limit=1024):
    if type(limit) is not int or limit < 1:
        raise ValueError('Positive token budget required')
    if len(candidates)!=5 or len(set(candidates))!=5 or any(type(c) is not int or c<0 for c in candidates):
        raise ValueError('Five frozen distinct candidate clip IDs required')
    facts = old['bank']['facts']
    by_id = {f['id']: f for f in facts}
    if len(by_id)!=len(facts): raise ValueError('Duplicate fact IDs')
    mandatory = list(old['packing_audit']['minimum_F_ids'])
    if len(set(mandatory))!=len(mandatory) or not set(mandatory)<=by_id.keys():
        raise ValueError('Invalid historical mandatory facts')
    expected=[]
    for group in old['bank']['groups']:
        group_facts=[f for f in facts if f['group_id']==group]
        if group_facts: expected.append(group_facts[0]['id'])
    uncertain=[f['id'] for f in facts if f['visibility']=='uncertain']
    if uncertain and not any(i in uncertain for i in expected): expected.append(uncertain[0])
    if mandatory!=expected: raise ValueError('Historical coverage floor changed')
    selected=set(mandatory)
    roles=evidence_roles(facts,candidates)
    centers=[2*c+1 for c in candidates]
    def ordered(ids): return [f for f in facts if f['id'] in ids]
    def count(ids):
        n=token_count(_render_facts(ordered(ids)))
        if type(n) is not int or n<0: raise ValueError('Invalid tokenizer count')
        return n
    if count(selected)>limit: raise ValueError('Mandatory coverage exceeds budget')
    steps=[]
    while True:
        covered=set().union(*(roles[i] for i in selected)) if selected else set()
        families={by_id[i]['event_family'] for i in selected}
        frames={f for i in selected for f in by_id[i]['frame_ids']}
        feasible=[]
        for fact in facts:
            key=fact['id']
            if key in selected: continue
            tokens=count(selected|{key})
            if tokens>limit: continue
            new=roles[key]-covered
            # Lexicographic, predeclared priorities, no fitted weights.
            priority=(sum(side=='local' for _,side in new),
                      sum(side!='local' for _,side in new),
                      int(fact['event_family'] not in families),
                      len(set(fact['frame_ids'])-frames),
                      -min(abs(p-c) for p in fact['pts'] for c in centers))
            feasible.append((priority,key,tokens))
        if not feasible: break
        priority,key,tokens=sorted(feasible,key=lambda x:(tuple(-v for v in x[0]),x[1]))[0]
        selected.add(key)
        steps.append(dict(fact_id=key,priority=list(priority),tokens_after=tokens))
    text=_render_facts(ordered(selected))
    old_ids=set(old['fact_ids'])
    audit=dict(policy=POLICY,limit=limit,candidates=list(candidates),minimum_F_ids=mandatory,
        steps=steps,old_fact_ids=old['fact_ids'],new_fact_ids=[f['id'] for f in ordered(selected)],
        added_ids=sorted(selected-old_ids),removed_ids=sorted(old_ids-selected),
        changed=text!=old['F'],old_F_tokens=token_count(old['F']),new_F_tokens=token_count(text),
        roles={k:[list(r) for r in sorted(v)] for k,v in roles.items()},
        nearest_context_is_not_causality=True)
    # V is deliberately absent from the final prompt; the original full bank is
    # preserved only as provenance. Do not rebuild it or synthesize new facts.
    return dict(F=text,fact_ids=audit['new_fact_ids'],bank=copy.deepcopy(old['bank']),read_audit=audit)
