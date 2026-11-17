"""Dataset adapter: fixed candidates, sparse observations, official stable ties."""
import copy
import hashlib
import math
import numpy as np
from PIL import Image
from fact import prompts as fp
from fact.fact_contract import bound_choice_schema, inspect_bound_choices
from fact.contract import choice_schema, inspect_choices
from verifier.pairs import stable_bit, source_positions, fact_view
from verifier.selection_integrate import eligibility
from util import ROOT, sha, digest


def order(scores):
    if len(scores) < 20 or any(type(s) not in (float, int) or not math.isfinite(s)
                              or not 0 <= s <= 1 for s in scores):
        raise ValueError('Invalid full 2-second score grid')
    return sorted(range(len(scores)), key=lambda i: (-scores[i], i))


def candidates(scores):
    ranked = order(scores)
    chosen = ranked[:5]
    for clip in ranked:
        if clip not in chosen and all(abs(clip-c) >= 10 for c in chosen):
            chosen.append(clip)
        if len(chosen) == 20:
            break
    for clip in ranked:
        if len(chosen) == 20:
            break
        if clip not in chosen:
            chosen.append(clip)
    return chosen


def intended_order(scores, groups):
    original = order(scores)
    ranks = {c:i for i,c in enumerate(original)}
    promoted = []
    for group in groups:
        promoted.extend(sorted(group['clip_ids'], key=ranks.__getitem__))
    if len(set(promoted)) != len(promoted) or len(promoted) > 5:
        raise ValueError('Invalid promoted choices')
    return promoted+[c for c in original if c not in promoted]


def scores_for_order(scores, ranking):
    if sorted(ranking) != list(range(len(scores))):
        raise ValueError('Invalid full permutation')
    native, rank = [0.0]*len(scores), [0.0]*len(scores)
    for i, (c, s) in enumerate(zip(ranking, sorted(scores, reverse=True))):
        native[c], rank[c] = s, (len(scores)-i)/len(scores)
    return dict(native=native, rank_sensitivity=rank, intended_top5=ranking[:5])


def select_body(row, arm, views=None):
    body = fp.selection_prompt(row, arm, views)
    old = 'The images are the same 64 whole-video samples plus old candidate views, deduplicated.'
    assert body.count(old) == 1
    body = body.replace(old,
        'The images contain 64 sparse global instants plus one center frame for each of the '
        '20 fixed candidate clips, deduplicated. Long gaps are unobserved; this is not continuous coverage.')
    # There is no value writer in this experiment. Remove the inherited explanatory
    # sentence, identically in D and F, without changing any highlight criteria.
    body = body.replace('The value writer saw only each local sampling group plus this factual context. '
        'Its contrasts are hypotheses about observed alternatives, not complete-video coverage.\n', '')
    return ('Task: '+row['query']+' This is generic sports highlight selection.\n'+body)


def load_images(row, positions):
    result = []
    for p in positions:
        f = row['frames'][p]
        path = ROOT/f['path']
        if sha(path) != f['file_sha256']:
            raise ValueError('Frame file changed')
        with Image.open(path) as im:
            rgb = im.convert('RGB')
            if hashlib.sha256(np.asarray(rgb).tobytes()).hexdigest() != f['pixel_sha256']:
                raise ValueError('Decoded pixels changed')
            result.append(rgb.copy())
    return result


def prepare_request(processor, row, positions, body, schema, cap, stage, request_id):
    rendered = fp.render(processor, row, positions, body)
    images = load_images(row, positions)
    data = processor(text=[rendered], images=images, do_resize=False, return_tensors='pt')
    ids = data['input_ids'][0].tolist()
    if len(ids)+cap > 16384:
        raise ValueError(f'Context overflow: {len(ids)}+{cap}')
    grids = data['image_grid_thw'].tolist()
    result = dict(request_id=request_id, stage=stage, positions=positions,
        frame_ids=[row['frames'][p]['id'] for p in positions],
        pixel_sha256=[row['frames'][p]['pixel_sha256'] for p in positions],
        body=body, rendered_prompt=rendered, schema=schema, output_cap=cap,
        prompt_tokens_cpu=len(ids), prompt_ids_sha256=digest(ids), image_grid_thw=grids,
        processor_pixels_sha256=hashlib.sha256(data['pixel_values'].numpy().tobytes()).hexdigest())
    result['request_sha256'] = digest(result)
    return result


def build_pairs(row, ranking, record, bank, count):
    anchors = ranking[:5]
    allowed = set(row['candidate_clips'])
    if not set(anchors) <= allowed:
        raise ValueError('Anchor lacks a frozen local view')
    alternatives = [c for c in order(row['scores']) if c in allowed-set(anchors)][:5]
    picks = (record or {}).get('wire_parsed', {}).get('picks', [])
    reasons = {row['choice_map'][p['choice_id']]['clip_id']:p['reason'] for p in picks}
    result = []
    for rank, (anchor, other) in enumerate(zip(anchors, alternatives)):
        key = f"{row['vid']}__pair{rank:02d}"
        side = 'B' if stable_bit(key+'_orientation') else 'A'
        pair = dict(pair_id=key, vid=row['vid'], rank=rank, base_side=side,
            base_clip_id=anchor, alternative_clip_id=other, positions=[])
        for s,c in ((side,anchor), ('B' if side=='A' else 'A', other)):
            local, context = source_positions(row,c)
            if not local:
                raise ValueError('No actual local evidence')
            pair[s] = dict(clip_id=c, interval=[2*c,min(2*(c+1),row['grid_duration'])],
                local_frame_ids=[row['frames'][p]['id'] for p in local],
                context_frame_ids=[row['frames'][p]['id'] for p in context],
                initial_reason=reasons.get(c,''))
            pair['positions'].extend(local+context)
        pair['positions'] = sorted(set(pair['positions']), key=lambda p:row['frames'][p]['pts'])
        result.append(fact_view(row,pair,bank,count))
    if len(result) != 5:
        raise ValueError('Exactly five pairs required')
    return result


def integrate(ranking, pairs, outputs):
    ranking = ranking[:]
    locations = {c:i for i,c in enumerate(ranking)}
    traces = []
    if [p['base_clip_id'] for p in pairs] != ranking[:5]:
        raise ValueError('Mismatched frozen anchors')
    used = [p[k] for p in pairs for k in ('base_clip_id','alternative_clip_id')]
    if len(set(used)) != 10:
        raise ValueError('Overlapping pair slots')
    for pair in pairs:
        accepted, reason = eligibility(pair, outputs.get(pair['pair_id']))
        a,b = pair['base_clip_id'],pair['alternative_clip_id']
        if accepted:
            i,j = locations[a],locations[b]
            ranking[i],ranking[j] = ranking[j],ranking[i]
        traces.append(dict(pair_id=pair['pair_id'],accepted=accepted,reason=reason,
            base_clip_id=a,alternative_clip_id=b,selected_clip_id=b if accepted else a))
    return ranking,traces
