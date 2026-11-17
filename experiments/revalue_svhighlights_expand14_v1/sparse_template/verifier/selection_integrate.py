"""Conservative slot replacement. This module never reads ground truth."""
import math


def native_order(scores):
    import torch
    if len(scores) < 5 or any(type(s) not in (int,float) or not math.isfinite(s) or not 0 <= s <= 1 for s in scores):
        raise ValueError('Invalid score vector')
    return torch.argsort(torch.tensor(scores, dtype=torch.float32), descending=True).tolist()


def rank_scores(order):
    n = len(order)
    if sorted(order) != list(range(n)) or n < 5:
        raise ValueError('Expected a full unique permutation')
    result = [0.0]*n
    for rank, clip in enumerate(order):
        result[clip] = (n-rank)/n
    if native_order(result) != order:
        raise ValueError('Rank encoding loses precision')
    return result


def eligibility(pair, output):
    """Only definite preferences with independently supported sides may replace."""
    if output is None or output.get('technical_status') != 'complete':
        return False, 'technical_unavailable'
    parsed = output.get('parsed')
    if not isinstance(parsed, dict):
        return False, 'missing_parsed_output'
    verdict = parsed['comparison']['verdict']
    if verdict not in ('A','B'):
        return False, 'undecided_'+verdict
    if verdict == pair['base_side']:
        return False, 'preferred_base'
    for side in ('A','B'):
        candidate = parsed[side]
        if candidate['state'] != 'supported':
            return False, 'event_not_supported_'+side
        if candidate['contribution'] != 'supported':
            return False, 'contribution_not_supported_'+side
        local = set(pair[side]['local_frame_ids'])
        observed = set(candidate['frames'])
        compared = set(parsed['comparison'][side+'_frames'])
        if not observed or not compared or not observed <= local or not compared <= local:
            return False, 'nonlocal_or_missing_visual_refs_'+side
        if not observed.intersection(compared):
            return False, 'comparison_observation_refs_disjoint_'+side
    return True, 'accepted_alternative'


def integrate_video(scores, pairs, outputs):
    old_order = native_order(scores)
    if len(pairs) != 5 or sorted(p['rank'] for p in pairs) != list(range(5)):
        raise ValueError('Exactly five fixed ranked pairs required')
    pairs = sorted(pairs, key=lambda p:p['rank'])
    if [p['base_clip_id'] for p in pairs] != old_order[:5]:
        raise ValueError('Frozen anchor ranking differs from native baseline')
    all_ids = []
    for p in pairs:
        side = p['base_side']
        if side not in ('A','B'):
            raise ValueError('Invalid orientation')
        other = 'B' if side == 'A' else 'A'
        if p[side]['clip_id'] != p['base_clip_id'] or p[other]['clip_id'] != p['alternative_clip_id']:
            raise ValueError('Pair identity/orientation mismatch')
        all_ids += [p['base_clip_id'],p['alternative_clip_id']]
    if len(set(all_ids)) != 10 or any(type(c) is not int or not 0 <= c < len(scores) for c in all_ids):
        raise ValueError('Pairs overlap or leave the frozen clip grid')
    positions = {clip:i for i,clip in enumerate(old_order)}
    new_order = old_order[:]
    swapped = list(scores)
    traces = []
    for p in pairs:
        accepted, reason = eligibility(p,outputs.get(p['pair_id']))
        base, alt = p['base_clip_id'],p['alternative_clip_id']
        if accepted:
            i,j = positions[base],positions[alt]
            new_order[i],new_order[j] = new_order[j],new_order[i]
            swapped[base],swapped[alt] = swapped[alt],swapped[base]
        traces.append(dict(pair_id=p['pair_id'],rank=p['rank'],base_clip=base,alternative_clip=alt,
            accepted=accepted,reason=reason,base_score=scores[base],alternative_score=scores[alt],
            equal_original_scores=scores[base] == scores[alt],
            selected_clip=alt if accepted else base))
    if new_order[:5] != [t['selected_clip'] for t in traces] or len(set(new_order)) != len(scores):
        raise ValueError('Replacement broke fixed slots')
    if sorted(swapped) != sorted(scores):
        raise ValueError('Native swap changed score multiset')
    return dict(baseline_order=old_order,order=new_order,slot_scores=rank_scores(new_order),
        native_swap_scores=swapped,traces=traces)
