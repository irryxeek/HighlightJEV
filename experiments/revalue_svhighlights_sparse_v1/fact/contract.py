"""CPU contracts and deterministic exports for the highlight-memory pilot.

Reference normalization only removes repeated source IDs. It never repairs
claims, guesses missing IDs, changes unknown to false, or rewrites predictions.
"""

import copy
import hashlib
import itertools
import json
import math
import numbers
import re


DIMENSIONS = ('outcome', 'information', 'emotion', 'action', 'sensory')
STATES = ('supported', 'unknown', 'not_applicable')
NORMALIZATION_POLICY = 'stable_reference_dedup_v1'


def _object(properties):
    return {'type': 'object', 'properties': properties,
            'required': list(properties), 'additionalProperties': False}


def _text(length, *, nonempty=False):
    return {'type': 'string', 'minLength': int(nonempty), 'maxLength': length}


def _ids(ids, *, minimum=0, maximum=4):
    values = list(ids)
    if len(set(values)) != len(values) or any(not isinstance(x, str) or not x for x in values):
        raise ValueError('Input source IDs must be unique nonempty strings')
    if not values:
        if minimum:
            raise ValueError('Nonempty source IDs required')
        return {'type': 'array', 'items': {'type': 'string'}, 'maxItems': 0}
    return {'type': 'array', 'items': {'type': 'string', 'enum': values},
            'minItems': minimum, 'maxItems': maximum}


def memory_schema(frame_ids):
    """Encode fact existence and visibility before value-reference generation.

    There are 1+2+4+8=15 layouts for zero through three clear/uncertain
    observations. Each layout fixes the fact tuple and the eligible indices for
    every value state. Post-generation acceptance remains inspect_memory's
    unchanged v1 policy; this schema prevents known dependency failures earlier.
    """
    def indices(allowed, minimum=0):
        allowed = list(allowed)
        item = {'type': 'integer', 'enum': allowed} if allowed else {'type': 'integer'}
        return {'type': 'array', 'items': item, 'minItems': minimum,
                'maxItems': 3 if allowed else 0}

    def value_schema(clear, existing):
        branches = [
            _object({'state': {'type': 'string', 'enum': ['unknown']},
                     'fact_indices': indices(existing), 'why_watch': _text(120),
                     'missing_evidence': _text(80, nonempty=True)}),
            _object({'state': {'type': 'string', 'enum': ['not_applicable']},
                     'fact_indices': indices([]), 'why_watch': _text(120),
                     'missing_evidence': _text(80)}),
        ]
        if clear:
            branches.insert(0, _object({
                'state': {'type': 'string', 'enum': ['supported']},
                'fact_indices': indices(clear, minimum=1),
                'why_watch': _text(120, nonempty=True), 'missing_evidence': _text(80),
            }))
        return {'anyOf': branches}

    layouts = []
    for length in range(4):
        for visibility in itertools.product(('clear', 'uncertain'), repeat=length):
            facts = []
            for state in visibility:
                facts.append(_object({
                    'frame_ids': _ids(frame_ids, minimum=1, maximum=4),
                    'event_family': _text(40, nonempty=True), 'text': _text(140, nonempty=True),
                    'visibility': {'type': 'string', 'enum': [state]},
                    'missing_evidence': _text(80, nonempty=state == 'uncertain'),
                }))
            clear = [i for i, state in enumerate(visibility) if state == 'clear']
            value = value_schema(clear, range(length))
            fact_array = {'type': 'array', 'items': False, 'minItems': length, 'maxItems': length}
            if facts:
                fact_array['prefixItems'] = facts
            layouts.append(_object({
                'facts': fact_array,
                'values': _object({key: copy.deepcopy(value) for key in DIMENSIONS}),
            }))
    return {'$schema': 'https://json-schema.org/draft/2020-12/schema', 'anyOf': layouts}


def selection_schema(frame_ids, clip_count, fact_ids=()):
    if type(clip_count) is not int or clip_count < 1:
        raise ValueError('clip_count must be a positive integer')
    group = _object({
        'clip_ids': {'type': 'array', 'items': {'type': 'integer', 'minimum': 0,
                                             'maximum': clip_count - 1},
                     'minItems': 1, 'maxItems': 5},
        'frame_ids': _ids(frame_ids, maximum=8),
        'fact_ids': _ids(fact_ids, maximum=8),
        'reason': _text(200, nonempty=True),
    })
    return _object({'groups': {'type': 'array', 'items': group, 'maxItems': 5},
                    'missing_evidence': _text(200)})


def choice_schema(choice_ids, fact_ids=()):
    """Compact wire output: a model selects prebound clip/frame choices."""
    choices = list(choice_ids)
    # Reuse input vocabulary checks while keeping an empty choice vocabulary
    # expressible as an abstention-only schema (JSON Schema disallows enum=[]).
    _ids(choices)
    choice = {'type': 'string', 'enum': choices} if choices else {'type': 'string'}
    pick = _object({
        'choice_id': choice,
        'tier': {'type': 'integer', 'minimum': 0, 'maximum': 4},
        'fact_ids': _ids(fact_ids, maximum=2),
        'reason': _text(100, nonempty=True),
    })
    return _object({'picks': {'type': 'array', 'items': pick, 'maxItems': 5 if choices else 0},
                    'missing_evidence': _text(120)})


def _unique_json_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Duplicate JSON field: ' + key)
        result[key] = value
    return result


def _reject_constant(value):
    raise ValueError('Nonfinite JSON constant: ' + value)


def _loads(raw):
    if not isinstance(raw, str):
        raise ValueError('Expected raw JSON text')
    return json.loads(raw, object_pairs_hook=_unique_json_pairs, parse_constant=_reject_constant)


def _keys(value, expected, path):
    if not isinstance(value, dict) or set(value) != set(expected):
        raise ValueError(path + ': missing or unexpected fields')


def _string(value, maximum, path, *, nonempty=False):
    if not isinstance(value, str) or len(value) > maximum or (nonempty and not value.strip()):
        raise ValueError(path + ': invalid text')


def _list(value, maximum, path, *, minimum=0):
    if not isinstance(value, list) or not minimum <= len(value) <= maximum:
        raise ValueError(path + ': invalid array length')


def _dedup(value, allowed, maximum, path, audit, *, minimum=0, integer=False):
    # Validate against the raw bound before normalization; no unlimited payloads.
    _list(value, maximum, path, minimum=minimum)
    result = []
    for position, item in enumerate(value):
        valid_type = type(item) is int if integer else isinstance(item, str)
        if not valid_type or item not in allowed:
            raise ValueError(path + ': unknown or malformed source reference')
        if item in result:
            audit['removed_references'].append({'path': path, 'position': position, 'value': item})
        else:
            result.append(item)
    if len(result) < minimum:
        raise ValueError(path + ': too few unique references')
    return result


def _inspect(raw_text, checker):
    audit = {'policy': NORMALIZATION_POLICY, 'changed': False,
             'removed_references': [],
             'raw_text_sha256': hashlib.sha256(raw_text.encode()).hexdigest()
             if isinstance(raw_text, str) else None}
    raw = None
    try:
        raw = _loads(raw_text)
        parsed = copy.deepcopy(raw)
        checker(parsed, audit)
        audit['changed'] = bool(audit['removed_references'])
        return {'status': 'complete', 'parsed': parsed, 'raw_parsed': raw,
                'normalization': audit, 'error': None}
    except (ValueError, TypeError, KeyError, IndexError) as exc:
        audit['changed'] = bool(audit['removed_references'])
        return {'status': 'invalid', 'parsed': None, 'raw_parsed': raw,
                'normalization': audit, 'error': str(exc)}


def inspect_memory(raw_text, frame_ids):
    allowed = set(frame_ids)

    def check(data, audit):
        _keys(data, ('facts', 'values'), 'memory')
        _list(data['facts'], 3, 'facts')
        for i, fact in enumerate(data['facts']):
            path = f'facts[{i}]'
            _keys(fact, ('frame_ids', 'event_family', 'text', 'visibility', 'missing_evidence'), path)
            fact['frame_ids'] = _dedup(fact['frame_ids'], allowed, 4, path + '.frame_ids', audit, minimum=1)
            _string(fact['event_family'], 40, path + '.event_family', nonempty=True)
            _string(fact['text'], 140, path + '.text', nonempty=True)
            _string(fact['missing_evidence'], 80, path + '.missing_evidence')
            if fact['visibility'] not in ('clear', 'uncertain'):
                raise ValueError(path + ': unknown visibility')
            if fact['visibility'] == 'uncertain' and not fact['missing_evidence'].strip():
                raise ValueError(path + ': uncertain observation requires missing evidence')
            if fact['text'].strip().lower() in {
                'visible fact', 'the required evidence is not available.',
                'the required evidence is not established.',
            }:
                raise ValueError(path + ': placeholder is not an observable fact')
        _keys(data['values'], DIMENSIONS, 'values')
        for dimension in DIMENSIONS:
            value = data['values'][dimension]
            path = 'values.' + dimension
            _keys(value, ('state', 'fact_indices', 'why_watch', 'missing_evidence'), path)
            if value['state'] not in STATES:
                raise ValueError(path + ': unknown value state')
            value['fact_indices'] = _dedup(value['fact_indices'], set(range(len(data['facts']))),
                                            3, path + '.fact_indices', audit, integer=True)
            _string(value['why_watch'], 120, path + '.why_watch')
            _string(value['missing_evidence'], 80, path + '.missing_evidence')
            if value['state'] == 'supported':
                if not value['fact_indices'] or not value['why_watch'].strip():
                    raise ValueError(path + ': supported value needs evidence and a viewing reason')
                if any(data['facts'][i]['visibility'] != 'clear' for i in value['fact_indices']):
                    raise ValueError(path + ': supported value depends on uncertain observations')
            elif value['state'] == 'not_applicable' and value['fact_indices']:
                raise ValueError(path + ': not_applicable cannot cite supporting facts')
            elif value['state'] == 'unknown' and not value['missing_evidence'].strip():
                raise ValueError(path + ': unknown requires missing evidence')

    return _inspect(raw_text, check)


def inspect_selection(raw_text, frame_ids, clip_count, fact_ids=()):
    if type(clip_count) is not int or clip_count < 1:
        raise ValueError('clip_count must be a positive integer')
    frames, facts = set(frame_ids), set(fact_ids)

    def check(data, audit):
        _keys(data, ('groups', 'missing_evidence'), 'selection')
        _list(data['groups'], 5, 'groups')
        _string(data['missing_evidence'], 200, 'missing_evidence')
        selected = []
        for index, group in enumerate(data['groups']):
            path = f'groups[{index}]'
            _keys(group, ('clip_ids', 'frame_ids', 'fact_ids', 'reason'), path)
            _list(group['clip_ids'], 5, path + '.clip_ids', minimum=1)
            for clip in group['clip_ids']:
                if type(clip) is not int or not 0 <= clip < clip_count or clip in selected:
                    raise ValueError(path + ': duplicate, malformed or out-of-grid clip ID')
                selected.append(clip)
            group['frame_ids'] = _dedup(group['frame_ids'], frames, 8, path + '.frame_ids', audit)
            group['fact_ids'] = _dedup(group['fact_ids'], facts, 8, path + '.fact_ids', audit)
            _string(group['reason'], 200, path + '.reason', nonempty=True)
            if not group['frame_ids'] and not group['fact_ids']:
                raise ValueError(path + ': recommendation requires an available source')
        if len(selected) > 5:
            raise ValueError('At most five total clips may be recommended')

    return _inspect(raw_text, check)


def _checked_choice_map(choice_map, clip_count):
    """Validate frozen mapping metadata, not the semantic truth of an image."""
    if type(clip_count) is not int or clip_count < 1:
        raise ValueError('clip_count must be a positive integer')
    if not isinstance(choice_map, dict):
        raise ValueError('choice_map must be a dictionary')
    clips = set()
    result = {}
    for choice_id, binding in choice_map.items():
        if not isinstance(choice_id, str) or not choice_id.strip():
            raise ValueError('Choice IDs must be nonempty strings')
        _keys(binding, ('clip_id', 'frame_id', 'pts'), 'choice_map.' + choice_id)
        clip = binding['clip_id']
        frame = binding['frame_id']
        pts = binding['pts']
        if type(clip) is not int or not 0 <= clip < clip_count:
            raise ValueError('choice_map: out-of-grid or malformed clip ID')
        if clip in clips:
            raise ValueError('choice_map: each clip must have one frozen local choice')
        if not isinstance(frame, str) or not re.fullmatch(r'f[0-9]{4}', frame):
            raise ValueError('choice_map: malformed frozen frame ID')
        if isinstance(pts, bool) or not isinstance(pts, numbers.Real) or not math.isfinite(pts) or pts < 0:
            raise ValueError('choice_map: nonfinite, negative or malformed source PTS')
        if not 2 * clip - 0.5 <= pts <= 2 * (clip + 1) + 0.5:
            raise ValueError('choice_map: source PTS does not meet the frozen 0.5-second clip rule')
        # Named cNNNN_fNNNN keys must agree with their payload; opaque frozen
        # choice names are also allowed and obtain meaning only from the map.
        named = re.fullmatch(r'c([0-9]+)_(f[0-9]{4})', choice_id)
        if named and (int(named.group(1)) != clip or named.group(2) != frame):
            raise ValueError('choice_map: named choice ID and source binding disagree')
        clips.add(clip)
        result[choice_id] = dict(clip_id=clip, frame_id=frame, pts=pts)
    return result


def _join_reasons(reasons):
    """Keep every short reason's characters while bounding the derived display."""
    total = sum(len(reason) for reason in reasons)
    if total > 500:
        raise ValueError('Canonical tied-group reasons exceed 500 characters')
    joins = len(reasons) - 1
    separator = ' | ' if total + 3 * joins <= 500 else ' ' if total + joins <= 500 else ''
    return separator.join(reasons)


def inspect_choices(raw_text, choice_map, clip_count, fact_ids=()):
    """Decode model-selected pairs into the legacy group export structure.

    The CPU adds a frame ID solely by dereferencing a frozen choice ID chosen
    by the model. source_bindings explicitly retains that provenance boundary;
    this is not a model-generated free citation or independent semantic check.
    """
    try:
        bindings = _checked_choice_map(choice_map, clip_count)
        fact_ids = tuple(fact_ids)
        allowed_facts = set(fact_ids)
        _ids(fact_ids, maximum=2)
    except (ValueError, TypeError, KeyError) as exc:
        result = _inspect(raw_text, lambda data, audit: None)
        result.update(status='invalid', parsed=None, error='choice_map/input: ' + str(exc),
                      wire_parsed=None, source_bindings=[])
        return result

    def check(data, audit):
        _keys(data, ('picks', 'missing_evidence'), 'choices')
        _list(data['picks'], 5, 'picks')
        _string(data['missing_evidence'], 120, 'missing_evidence')
        selected = set()
        last_tier = -1
        for index, pick in enumerate(data['picks']):
            path = f'picks[{index}]'
            _keys(pick, ('choice_id', 'tier', 'fact_ids', 'reason'), path)
            choice_id = pick['choice_id']
            if not isinstance(choice_id, str) or choice_id not in bindings:
                raise ValueError(path + ': unknown or forged choice ID')
            clip = bindings[choice_id]['clip_id']
            if clip in selected:
                raise ValueError(path + ': duplicate recommended clip')
            selected.add(clip)
            tier = pick['tier']
            if type(tier) is not int or not last_tier <= tier <= 4 or tier < 0:
                raise ValueError(path + ': tiers must be integers 0..4 in nondecreasing order')
            last_tier = tier
            pick['fact_ids'] = _dedup(pick['fact_ids'], allowed_facts, 2, path + '.fact_ids', audit)
            _string(pick['reason'], 100, path + '.reason', nonempty=True)

    result = _inspect(raw_text, check)
    result['wire_parsed'] = result['parsed']
    result['source_bindings'] = []
    if result['status'] != 'complete':
        return result
    groups, reasons, current_tier = [], [], None
    for index, pick in enumerate(result['wire_parsed']['picks']):
        source = bindings[pick['choice_id']]
        if pick['tier'] != current_tier:
            if groups:
                groups[-1]['reason'] = _join_reasons(reasons)
            groups.append(dict(clip_ids=[], frame_ids=[], fact_ids=[], reason=''))
            reasons = []
            current_tier = pick['tier']
        group = groups[-1]
        group['clip_ids'].append(source['clip_id'])
        if source['frame_id'] not in group['frame_ids']:
            group['frame_ids'].append(source['frame_id'])
        for fact in pick['fact_ids']:
            if fact not in group['fact_ids']:
                group['fact_ids'].append(fact)
        reasons.append(pick['reason'])
        result['source_bindings'].append(dict(
            pick_index=index, model_selected_choice_id=pick['choice_id'], tier=pick['tier'],
            clip_id=source['clip_id'], frame_id=source['frame_id'], pts=source['pts'],
            tolerance_seconds=0.5,
            provenance='model_selected_frozen_pair_CPU_lookup_not_free_model_frame_citation',
            independent_semantic_verification=False,
        ))
    if groups:
        groups[-1]['reason'] = _join_reasons(reasons)
    result['parsed'] = dict(groups=groups, missing_evidence=result['wire_parsed']['missing_evidence'])
    return result


def export_scores(base_scores, groups):
    """Stable promotion followed by assignment of the unchanged B0 multiset."""
    base = list(base_scores)
    if not base or any(isinstance(x, bool) or not isinstance(x, numbers.Real) or
                       not math.isfinite(x) for x in base):
        raise ValueError('B0 scores must be a nonempty finite numeric vector')
    _list(groups, 5, 'groups')
    order = sorted(range(len(base)), key=lambda i: (-base[i], i))
    ranks = {clip: rank for rank, clip in enumerate(order)}
    promoted = []
    for group in groups:
        if not isinstance(group, dict) or 'clip_ids' not in group:
            raise ValueError('Expected groups with clip_ids')
        ids = group['clip_ids']
        _list(ids, 5, 'clip_ids', minimum=1)
        if any(type(i) is not int or not 0 <= i < len(base) or i in promoted for i in ids):
            raise ValueError('Invalid or repeated recommended clip')
        if len(set(ids)) != len(ids):
            raise ValueError('Duplicate clip within group')
        promoted.extend(sorted(ids, key=ranks.__getitem__))
    if len(promoted) > 5:
        raise ValueError('At most five total recommended clips')
    if not groups:
        return base
    final_order = promoted + [i for i in order if i not in set(promoted)]
    result = [None] * len(base)
    for clip, value in zip(final_order, sorted(base, reverse=True)):
        result[clip] = value
    return result


def _round_robin(groups):
    for index in range(max((len(g) for g in groups), default=0)):
        for group in groups:
            if index < len(group):
                yield group[index]


def _fact_line(fact):
    span = f"{min(fact['pts']):.6f}..{max(fact['pts']):.6f}"
    return (f"{fact['id']}|t={span}|frames={','.join(fact['frame_ids'])}|"
            f"{fact['visibility']}|{fact['event_family']}|{fact['text']}|"
            f"missing={fact['missing_evidence']}")


def _value_line(value):
    return (f"{value['id']}|{value['dimension']}|{value['state']}|"
            f"facts={','.join(value['source_fact_ids'])}|why={value['why_watch']}|"
            f"missing={value['missing_evidence']}")


def _render_facts(facts):
    lines = ['FACT_MEMORY (model observations, not ground truth; unknown is not false).',
             'Displayed PTS rounded to 6 decimals; exact source PTS retained in bank.']
    lines.extend(_fact_line(fact) for fact in facts)
    links = []
    ordered = sorted(facts, key=lambda f: (min(f['pts']), max(f['pts']), f['id']))
    for left, right in zip(ordered, ordered[1:]):
        if max(left['pts']) < min(right['pts']):
            links.append(left['id'] + '<' + right['id'])
    if links:
        lines.append('PTS_ORDER_ONLY (not causality or same-event proof): ' + ','.join(links))
    return '\n'.join(lines)


def _render_values(values):
    header = 'VALUE_EVIDENCE (model hypotheses; no fixed dimension weights).'
    return '\n'.join([header] + [_value_line(value) for value in values])


def build_memory_views(records, token_count, limit=1024):
    """Pack complete source-bound entries; preserve time coverage and uncertainty.

    Mandatory F entries: first fact from each nonempty group, and the earliest
    uncertain fact if the former selection contains none. Mandatory V entries:
    earliest eligible supported and unknown entries, if present. Remaining entries
    are considered by group round-robin in their fixed source/dimension order.
    No labels or downstream metrics are read. Mandatory overflow is an error.
    """
    if type(limit) is not int or limit < 1:
        raise ValueError('Memory token limit must be a positive integer')
    if not callable(token_count):
        raise ValueError('An explicit native tokenizer counting function is required')
    facts, values, group_ids, by_group = [], [], [], []
    for record in records:
        gid = record['group_id']
        if not isinstance(gid, str) or not re.fullmatch(r'[A-Za-z0-9_-]+', gid) or gid in group_ids:
            raise ValueError('Duplicate or unsafe group ID')
        group_ids.append(gid)
        frame_meta = record['frame_meta']
        if not isinstance(frame_meta, dict):
            raise ValueError('frame_meta must map provided IDs to true PTS')
        checked = inspect_memory(json.dumps(record['parsed']), frame_meta)
        if checked['status'] != 'complete':
            raise ValueError('Invalid source memory: ' + checked['error'])
        parsed = checked['parsed']
        group_facts = []
        for i, observation in enumerate(parsed['facts']):
            pts = [frame_meta[fid]['pts'] for fid in observation['frame_ids']]
            if any(isinstance(t, bool) or not isinstance(t, numbers.Real) or not math.isfinite(t) or t < 0
                   for t in pts):
                raise ValueError('Nonfinite or negative source PTS')
            fact = dict(id=f'{gid}.f{i:02d}', group_id=gid, pts=list(pts),
                        source_call=record.get('source_call', gid), **copy.deepcopy(observation))
            facts.append(fact)
            group_facts.append(fact)
        by_group.append(group_facts)
        for dimension in DIMENSIONS:
            item = parsed['values'][dimension]
            values.append(dict(id=f'{gid}.v.{dimension}', group_id=gid, dimension=dimension,
                               state=item['state'],
                               source_fact_ids=[group_facts[i]['id'] for i in item['fact_indices']],
                               why_watch=item['why_watch'], missing_evidence=item['missing_evidence']))
    if group_ids != sorted(group_ids):
        raise ValueError('Source groups must have a frozen sorted order')

    def count(text):
        n = token_count(text)
        if type(n) is not int or n < 0:
            raise ValueError('token_count must return a nonnegative integer')
        return n

    mandatory = [group[0] for group in by_group if group]
    uncertain = [fact for fact in facts if fact['visibility'] == 'uncertain']
    if uncertain and not any(fact['visibility'] == 'uncertain' for fact in mandatory):
        mandatory.append(uncertain[0])
    selected_ids = {fact['id'] for fact in mandatory}

    def selected_facts(ids):
        return [fact for fact in facts if fact['id'] in ids]

    if count(_render_facts(selected_facts(selected_ids))) > limit:
        raise ValueError('Minimum group/unknown fact coverage exceeds token limit')
    for fact in _round_robin(by_group):
        if fact['id'] not in selected_ids:
            trial = selected_ids | {fact['id']}
            if count(_render_facts(selected_facts(trial))) <= limit:
                selected_ids = trial
    active_facts = selected_facts(selected_ids)
    f_text = _render_facts(active_facts)
    eligible = [value for value in values if set(value['source_fact_ids']) <= selected_ids]
    minimum_v = []
    for state in ('supported', 'unknown'):
        match = next((value for value in eligible if value['state'] == state), None)
        if match is not None:
            minimum_v.append(match)
    v_ids = {value['id'] for value in minimum_v}

    def selected_values(ids):
        return [value for value in values if value['id'] in ids]

    if count(_render_values(selected_values(v_ids))) > limit:
        raise ValueError('Minimum supported/unknown value coverage exceeds token limit')
    eligible_by_group = [[value for value in eligible if value['group_id'] == gid] for gid in group_ids]
    for value in _round_robin(eligible_by_group):
        if value['id'] not in v_ids:
            trial = v_ids | {value['id']}
            if count(_render_values(selected_values(trial))) <= limit:
                v_ids = trial
    active_values = selected_values(v_ids)
    v_text = _render_values(active_values)
    chronology = []
    ordered = sorted(facts, key=lambda f: (min(f['pts']), max(f['pts']), f['id']))
    for left, right in zip(ordered, ordered[1:]):
        chronology.append(dict(source=left['id'], target=right['id'],
                               relation='earlier_observation' if max(left['pts']) < min(right['pts'])
                               else 'overlapping_observation_times',
                               basis='source_PTS_only_not_causal_or_event_identity'))
    fact_audit = [dict(id=fact['id'], kept=fact['id'] in selected_ids,
                       reason='selected' if fact['id'] in selected_ids else 'budget',
                       visibility=fact['visibility']) for fact in facts]
    value_audit = []
    for value in values:
        reason = ('selected' if value['id'] in v_ids else
                  'not_in_active_F' if not set(value['source_fact_ids']) <= selected_ids else 'budget')
        value_audit.append(dict(id=value['id'], kept=value['id'] in v_ids,
                                reason=reason, state=value['state']))
    return dict(F=f_text, V=v_text, FV=f_text + '\n\n' + v_text,
                fact_ids=[fact['id'] for fact in active_facts],
                bank=dict(groups=group_ids, facts=facts, value_evidence=values,
                          context_links=chronology),
                packing_audit=dict(policy='group_round_robin_complete_entries_v1',
                                   limit_per_view=limit,
                                   minimum_F_ids=[fact['id'] for fact in mandatory],
                                   minimum_V_ids=[value['id'] for value in minimum_v],
                                   facts=fact_audit, values=value_audit),
                token_counts=dict(F=count(f_text), V=count(v_text), FV=count(f_text + '\n\n' + v_text)))
