"""Atomic observed facts and per-pick local citations, never semantic truth labels.

The complete bank retains exact source pixels/PTS upstream. Compact reading
removes repeated metadata, not uncertainty, observations or source attribution.
"""
import copy
import json
import math
from collections import defaultdict
from .contract import (_object, _text, _ids, _inspect, _keys, _list, _string,
                      _dedup, inspect_choices, choice_schema)

FACT_LIMIT = 4
SOURCE_SPAN = 2.1
TOLERANCE = 0.5


def checked_frames(frames):
    if not isinstance(frames, dict) or not frames:
        raise ValueError('Expected actual source frame metadata')
    for fid, frame in frames.items():
        t = frame['pts']
        if not isinstance(fid, str) or type(t) not in (int, float) or not math.isfinite(t) or t < 0:
            raise ValueError('Invalid source ID/PTS')
    return frames


def fact_schema(frames):
    checked_frames(frames)
    source_branches = []
    for fid, frame in frames.items():
        later = [k for k, v in frames.items() if
                 frame['pts'] <= v['pts'] <= frame['pts'] + SOURCE_SPAN]
        source_branches.append({'type': 'array', 'prefixItems': [
            {'type': 'string', 'enum': [fid]}],
            'items': {'type': 'string', 'enum': later}, 'minItems': 1, 'maxItems': 3})
    variants = []
    for state in ('clear', 'uncertain'):
        variants.append(_object(dict(
            frame_ids={'anyOf': source_branches}, event_family=_text(32, nonempty=True),
            text=_text(120, nonempty=True), visibility={'type': 'string', 'enum': [state]},
            missing_evidence=_text(64, nonempty=True) if state == 'uncertain'
            else {'type': 'string', 'enum': ['']})))
    return _object({'facts': {'type': 'array', 'items': {'anyOf': variants}, 'maxItems': FACT_LIMIT}})


def inspect_facts(raw, frames):
    checked_frames(frames)
    def check(data, audit):
        _keys(data, ('facts',), 'memory')
        _list(data['facts'], FACT_LIMIT, 'facts')
        for i, fact in enumerate(data['facts']):
            path = f'facts[{i}]'
            _keys(fact, ('frame_ids', 'event_family', 'text', 'visibility', 'missing_evidence'), path)
            fact['frame_ids'] = _dedup(fact['frame_ids'], set(frames), 3,
                path + '.frame_ids', audit, minimum=1)
            times = [frames[k]['pts'] for k in fact['frame_ids']]
            if times[0] != min(times) or max(times) - min(times) > SOURCE_SPAN + 1e-9:
                raise ValueError(path + ': sources must start at the earliest PTS within 2.1 seconds')
            _string(fact['event_family'], 32, path + '.event_family', nonempty=True)
            _string(fact['text'], 120, path + '.text', nonempty=True)
            _string(fact['missing_evidence'], 64, path + '.missing_evidence')
            if fact['visibility'] not in ('clear', 'uncertain'):
                raise ValueError(path + ': invalid visibility')
            if (fact['visibility'] == 'uncertain') != bool(fact['missing_evidence'].strip()):
                raise ValueError(path + ': uncertainty and missing evidence must agree')
            if fact['text'].strip().lower() in {
                'visible fact', 'the required evidence is not available.',
                'the required evidence is not established.'}:
                raise ValueError(path + ': placeholder is not a visible observation')
    return _inspect(raw, check)


def local_to_clip(fact, clip):
    """All actual observed PTS must be local; never fill the temporal envelope."""
    return bool(fact['pts']) and all(
        2 * clip - TOLERANCE <= t <= 2 * (clip + 1) + TOLERANCE for t in fact['pts'])


def local_clips(fact, choice_map):
    return sorted({c['clip_id'] for c in choice_map.values() if local_to_clip(fact, c['clip_id'])})


def render_facts(facts):
    lines = ['FACT_MEMORY: id|observed seconds|local clip_ids (ctx=context only)|visibility|observation.']
    for f in facts:
        times = ','.join(f'{t:.6f}'.rstrip('0').rstrip('.') for t in f['pts'])
        clips = ','.join(map(str, f['local_clip_ids'])) or 'ctx'
        line = f"{f['id']}|{times}s|{clips}|{f['visibility']}|{f['text']}"
        if f['missing_evidence']:
            line += '|missing:' + f['missing_evidence']
        lines.append(line)
    return '\n'.join(lines)


def assemble_facts(row, records):
    expected = [f'g{i:02d}' for i in range(8)]
    if len(records) != 8 or [r['group_id'] for r in records] != expected:
        raise ValueError('Every factual source group must be valid')
    facts = []
    for group_index, record in enumerate(records):
        domain = {row['frames'][p]['id']: {'pts': row['frames'][p]['pts']}
                  for p in row['groups'][group_index]}
        if record['frame_meta'] != domain:
            raise ValueError('Factual group does not match frozen source PTS')
        checked = inspect_facts(json.dumps(record['parsed']), domain)
        if checked['status'] != 'complete':
            raise ValueError('Invalid factual source: ' + checked['error'])
        for index, observed in enumerate(checked['parsed']['facts']):
            fact = dict(id=f"{record['group_id']}.f{index:02d}", group_id=record['group_id'],
                source_call=record['source_call'], **copy.deepcopy(observed))
            fact['pts'] = [domain[f]['pts'] for f in fact['frame_ids']]
            fact['local_clip_ids'] = local_clips(fact, row['choice_map'])
            facts.append(fact)
    minimum = []
    for gid in expected:
        first = next((f['id'] for f in facts if f['group_id'] == gid), None)
        if first is not None:
            minimum.append(first)
    uncertain = [f['id'] for f in facts if f['visibility'] == 'uncertain']
    if uncertain and not set(uncertain).intersection(minimum):
        minimum.append(uncertain[0])
    # Same minimum and candidate/time-coverage priorities as the old F reader.
    # No preliminary V is generated; the independently frozen V writer follows.
    return dict(F=render_facts([f for f in facts if f['id'] in minimum]),
        fact_ids=list(minimum), bank=dict(groups=expected, facts=facts,
        value_evidence=[], context_links=[]),
        packing_audit=dict(minimum_F_ids=minimum))


def bound_choice_schema(row, views):
    by_id = {f['id']: f for f in views['bank']['facts'] if f['id'] in views['fact_ids']}
    if set(by_id) != set(views['fact_ids']):
        raise ValueError('Unknown active fact')
    choices_by_evidence = defaultdict(list)
    for choice, bound in row['choice_map'].items():
        local = tuple(k for k, f in by_id.items() if local_to_clip(f, bound['clip_id']))
        choices_by_evidence[local].append(choice)
    if not choices_by_evidence:
        return choice_schema([], ())
    variants = []
    for local, choices in choices_by_evidence.items():
        variants.append(_object(dict(choice_id={'type': 'string', 'enum': choices},
            tier={'type': 'integer', 'minimum': 0, 'maximum': 4},
            fact_ids=_ids(local, maximum=2), reason=_text(100, nonempty=True))))
    return _object(dict(picks={'type': 'array', 'items': {'anyOf': variants}, 'maxItems': 5},
                        missing_evidence=_text(120)))


def inspect_bound_choices(raw, row, views):
    result = inspect_choices(raw, row['choice_map'], row['clip_count'], views['fact_ids'])
    if result['status'] != 'complete':
        return result
    by_id = {f['id']: f for f in views['bank']['facts']}
    audit = []
    # Validate each wire pick BEFORE the legacy exporter merges tied groups.
    # Otherwise facts from tied but distant clips would contaminate one another.
    for pick in result['wire_parsed']['picks']:
        clip = row['choice_map'][pick['choice_id']]['clip_id']
        if any(not local_to_clip(by_id[f], clip) for f in pick['fact_ids']):
            result.update(status='invalid', parsed=None, error='Nonlocal fact used as direct selection evidence')
            return result
        audit.append(dict(choice_id=pick['choice_id'], clip_id=clip,
            direct_fact_ids=pick['fact_ids'], local_visual_anchor=True,
            independent_semantic_verification=False))
    result['direct_fact_binding'] = audit
    return result
