"""Source-linked V15; C/old V15 are exact delegates, not repaired predictions."""
import copy
import json
from functools import lru_cache

from . import legacy_contract as legacy
from . import old_value15_contract as old_value15

STATES = legacy.STATES
VERDICTS = legacy.VERDICTS
PREFIXES = ('O', 'I', 'E', 'A', 'S')
QUESTION_IDS = tuple(p + str(i) for p in PREFIXES for i in (1, 2, 3))
QUESTION_STATES = old_value15.QUESTION_STATES
FORMAT_VERSION = 'value15_consistency_v2'


def _tuple(items):
    return dict(type='array', minItems=len(items), maxItems=len(items), prefixItems=items)


def _enum(values):
    return {'type': 'string', 'enum': list(values)}


def _answer(states, source):
    return _tuple([_enum(states), source, legacy.text(40, False)])


def _observation_schema(pair, side, states):
    own = pair[side]
    local = list(dict.fromkeys(own['local_frame_ids']))
    allowed = list(dict.fromkeys(local + own['context_frame_ids']))
    variants = []
    indefinite = [s for s in states if s in ('u', 'n')]
    definite = [s for s in states if s in ('s', 'c')]
    if indefinite:
        variants.append(_answer(indefinite, legacy.refs(allowed, 2)))
    if definite and local:
        variants.append(_answer(definite, dict(type='array', minItems=1, maxItems=2,
            prefixItems=[_enum(local), _enum(allowed)])))
    if not variants:
        raise ValueError('Definite observation has no supplied local image')
    return variants[0] if len(variants) == 1 else {'anyOf': variants}


def _relative_schema(pair, side, states):
    other = 'B' if side == 'A' else 'A'
    local = set(pair[side]['local_frame_ids'])
    comparator = list(dict.fromkeys(f for f in pair[side]['context_frame_ids'] +
        pair[other]['local_frame_ids'] if f not in local))
    variants = []
    indefinite = [s for s in states if s in ('u', 'n')]
    definite = [s for s in states if s in ('s', 'c')]
    if indefinite:
        variants.append(_answer(indefinite, _enum([''])))
    if definite and comparator:
        variants.append(_answer(definite, _enum(comparator)))
    return variants[0] if len(variants) == 1 else {'anyOf': variants}


def _dimension_schema(pair, side, prefix):
    source = _enum([side + '.' + prefix + '1'])

    def branch(first, second, third):
        return _tuple([_observation_schema(pair, side, first),
            _answer(second, source), _relative_schema(pair, side, third)])

    # Branches constrain prerequisites without a cross-dimension schema product.
    variants = [branch(('c', 'u', 'n'), ('u', 'n'), ('u', 'n'))]
    if pair[side]['local_frame_ids']:
        variants.extend([
            branch(('s',), ('u', 'n'), ('u', 'n')),
            branch(('s',), ('c',), ('c', 'u', 'n')),
            branch(('s',), ('s',), ('s', 'c', 'u', 'n')),
        ])
    return {'anyOf': variants}


def _candidate_schema(pair, side):
    own = pair[side]
    variants = []
    for state in STATES:
        if state != 'insufficient' and not own['local_frame_ids']:
            continue
        variants.append(legacy.obj(dict(
            q=legacy.obj({p: _dimension_schema(pair, side, p) for p in PREFIXES}),
            state=_enum([state]), observation=legacy.text(64, False),
            frames=legacy.refs(own['local_frame_ids'], 3, int(state != 'insufficient')),
            facts=legacy.refs(own['direct_fact_ids'], 2),
            reason_check=_enum(STATES if own['initial_reason'] else ['not_provided']),
            missing=legacy.text(64, state != 'insufficient'))))
    return {'anyOf': variants}


def output_schema(pair, arm='C_verify'):
    if arm == 'C_verify':
        return legacy.output_schema(pair)
    if arm == 'V_old':
        return old_value15.output_schema(pair, 'V_verify')
    if arm != 'V_verify':
        raise ValueError('Unknown verifier arm')
    comparisons = []
    for verdict in VERDICTS:
        if verdict in ('A', 'B', 'tie') and any(not pair[s]['local_frame_ids'] for s in ('A', 'B')):
            continue
        comparisons.append(legacy.obj(dict(verdict=_enum([verdict]),
            support=_enum([verdict + '.' + p + '3' for p in PREFIXES]
                          if verdict in ('A', 'B') else ['']),
            basis=legacy.text(80, False), missing=legacy.text(80, verdict != 'insufficient'))))
    return legacy.obj(dict(A=_candidate_schema(pair, 'A'), B=_candidate_schema(pair, 'B'),
                           comparison={'anyOf': comparisons}))


def _dedup(values, path, removed):
    if not isinstance(values, list) or any(not isinstance(v, str) for v in values):
        raise ValueError(path + ': references must be ordinary IDs')
    unique = list(dict.fromkeys(values))
    if unique != values:
        removed.append(path)
    return unique


def _normalize(original):
    normalized, removed = copy.deepcopy(original), []
    for side in ('A', 'B'):
        candidate = normalized[side]
        if not isinstance(candidate, dict) or not isinstance(candidate.get('q'), dict):
            raise ValueError('Missing complete candidate/question object')
        for field in ('frames', 'facts'):
            candidate[field] = _dedup(candidate[field], side + '.' + field, removed)
        for prefix, answers in candidate['q'].items():
            if not isinstance(answers, list) or len(answers) != 3:
                raise ValueError('Each dimension must contain exactly questions 1, 2 and 3')
            first = answers[0]
            if not isinstance(first, list) or len(first) != 3:
                raise ValueError('Malformed observation tuple')
            first[1] = _dedup(first[1], side + '.q.' + prefix + '1.frames', removed)
    return normalized, removed


def _aggregate(q):
    states = {p + '2': q[p + '2'][0] for p in PREFIXES}
    positive = [k for k, state in states.items() if state == 's']
    negative = [k for k, state in states.items() if state == 'c']
    unresolved = [k for k, state in states.items() if state == 'u']
    if positive:
        contribution, source_ids = 'supported', positive
    elif negative and all(s in ('c', 'n') for s in states.values()):
        contribution, source_ids = 'contradicted', negative
    else:
        contribution, source_ids = 'insufficient', unresolved
    why = q[source_ids[0]][2] if source_ids else 'No supported contribution in the five dimensions'
    return contribution, source_ids, states, why


def _expand_candidate(candidate, pair, side):
    flat, facts, edges, audit = {}, {}, [], []
    for prefix in PREFIXES:
        first, second, third = candidate['q'][prefix]
        observation_id = side + '.' + prefix + '1'
        if second[1] != observation_id:
            raise ValueError(f'{side}.{prefix}2: wrong observation dependency')
        own_refs = list(first[1])
        relative_refs = [own_refs[0], third[1]] if third[0] in ('s', 'c') else []
        flat[prefix + '1'] = [first[0], own_refs, first[2]]
        flat[prefix + '2'] = [second[0], own_refs[:], second[2]]
        flat[prefix + '3'] = [third[0], relative_refs, third[2]]
        facts[observation_id] = dict(side=side, interval=pair[side]['interval'],
            state=QUESTION_STATES[first[0]], frame_ids=own_refs, proposition_or_gap=first[2],
            source_scope='Frozen pair frame IDs; PTS resolved from frozen row, not regenerated')
        edges.extend([dict(answer_id=side + '.' + prefix + '2', depends_on=[observation_id]),
            dict(answer_id=side + '.' + prefix + '3',
                 depends_on=[observation_id, side + '.' + prefix + '2'])])
        for number in (1, 2, 3):
            state, refs, note = flat[prefix + str(number)]
            audit.append(dict(side=side, question_id=prefix + str(number),
                state=QUESTION_STATES[state], compact_state=state, frame_ids=refs, basis=note))
    contribution, source_ids, states, why = _aggregate(flat)
    if 'insufficient' in (candidate['state'], candidate['reason_check']) and not candidate['missing'].strip():
        raise ValueError(side + ': event/reason uncertainty must preserve its explicit evidence gap')
    missing = candidate['missing']
    if contribution == 'insufficient' and not missing.strip():
        missing = why
    expanded = {k: copy.deepcopy(candidate[k]) for k in
                ('state', 'observation', 'frames', 'facts', 'reason_check')}
    expanded.update(contribution=contribution, why=why, missing=missing, q=flat)
    derivation = dict(contribution=contribution,
        source_question_ids=[side + '.' + q for q in source_ids],
        all_contribution_states=states, original_event_frames_preserved=True,
        missing_from='raw_event_gap' if candidate['missing'].strip() else
                     'derived_value_gap' if contribution == 'insufficient' else 'empty')
    return expanded, facts, edges, audit, derivation


def validate_canonical(parsed, pair):
    """Validate derived fields without reassigning model states or its verdict.

    Canonical data alone is not a prediction receipt: consumers must also replay
    and bind the original raw response and derivation before accepting it.
    """
    for side in ('A', 'B'):
        other = 'B' if side == 'A' else 'A'
        local = set(pair[side]['local_frame_ids'])
        own_allowed = local | set(pair[side]['context_frame_ids'])
        comparator = (set(pair[side]['context_frame_ids']) | set(pair[other]['local_frame_ids'])) - local
        q = parsed[side]['q']
        if set(q) != set(QUESTION_IDS):
            raise ValueError('Exactly fifteen canonical questions are required per side')
        for prefix in PREFIXES:
            first, second, third = [q[prefix + str(i)] for i in (1, 2, 3)]
            for answer in (first, second, third):
                if not isinstance(answer, list) or len(answer) != 3 or answer[0] not in QUESTION_STATES:
                    raise ValueError('Malformed canonical answer')
                if not isinstance(answer[2], str) or not answer[2].strip() or len(answer[2]) > 40:
                    raise ValueError('Question basis or evidence gap is empty/too long')
                if not isinstance(answer[1], list) or any(not isinstance(f, str) for f in answer[1]):
                    raise ValueError('Malformed canonical references')
            if not set(first[1]) <= own_allowed or len(first[1]) > 2:
                raise ValueError(f'{side}.{prefix}1: observation source leaves allowed scope')
            if first[0] in ('s', 'c') and (not first[1] or first[1][0] not in local):
                raise ValueError(f'{side}.{prefix}1: definite observation lacks own-local first source')
            if second[1] != first[1]:
                raise ValueError(f'{side}.{prefix}2: contribution does not inherit its exact observation')
            if second[0] in ('s', 'c') and first[0] != 's':
                raise ValueError(f'{side}.{prefix}2: unresolved observation dependency')
            if third[0] in ('s', 'c'):
                if first[0] != 's' or second[0] not in (('s',) if third[0] == 's' else ('s', 'c')):
                    raise ValueError(f'{side}.{prefix}3: unresolved or invalid contribution dependency')
                if len(third[1]) != 2 or third[1][0] != first[1][0] or third[1][1] not in comparator:
                    raise ValueError(f'{side}.{prefix}3: wrong inherited local source/comparator')
            elif third[1]:
                raise ValueError('Unresolved relative answer cannot invent inherited comparison evidence')
        contribution, source_ids, _, why = _aggregate(q)
        if parsed[side]['contribution'] != contribution or parsed[side]['why'] != why:
            raise ValueError(side + ': aggregate is not the declared deterministic derivation')
        if contribution == 'supported' and not any(set(parsed[side]['frames']) & set(q[k][1]) for k in source_ids):
            raise ValueError(side + ': event observation and supported contribution references are disjoint')
    comp = parsed['comparison']
    if comp['verdict'] in ('A', 'B'):
        side = comp['verdict']
        other = 'B' if side == 'A' else 'A'
        if not any(parsed[side]['q'][p+'3'][0] == 's' and
                   comp[side+'_frames'] == [parsed[side]['q'][p+'3'][1][0]] and
                   comp[other+'_frames'] == [parsed[side]['q'][p+'3'][1][1]] and
                   parsed[side]['q'][p+'3'][1][1] in pair[other]['local_frame_ids'] for p in PREFIXES):
            raise ValueError('Winner comparison is not an exact expansion of a positive pair-local question3')
    outer = copy.deepcopy(parsed)
    for side in ('A', 'B'):
        outer[side].pop('q')
    checked = legacy.inspect(json.dumps(outer), pair)
    if checked['status'] != 'complete':
        raise ValueError('Common output contract: ' + str(checked['error']))


def _validate_questions(parsed, pair):
    """Compatibility helper for the existing CPU aggregation surface."""
    validate_canonical(parsed, pair)
    return [dict(side=s, question_id=q, state=QUESTION_STATES[v[0]], compact_state=v[0],
                 frame_ids=list(v[1]), basis=v[2]) for s in ('A', 'B') for q, v in parsed[s]['q'].items()]


@lru_cache(maxsize=256)
def _schema_validator(schema_json):
    """Cache schema compilation, never predictions or acceptance decisions."""
    import jsonschema
    schema = json.loads(schema_json)
    validator_class = jsonschema.validators.validator_for(schema)
    validator_class.check_schema(schema)
    return validator_class(schema)


def inspect(raw, pair, arm='C_verify'):
    if arm == 'C_verify':
        return legacy.inspect(raw, pair)
    if arm == 'V_old':
        return old_value15.inspect(raw, pair, 'V_verify')
    if arm != 'V_verify':
        raise ValueError('Unknown verifier arm')
    import jsonschema
    original = None
    try:
        original = json.loads(raw)
        if not isinstance(original, dict):
            raise ValueError('Expected a JSON object')
        normalized, removed = _normalize(original)
        schema_json = json.dumps(output_schema(pair, arm), separators=(',', ':'), sort_keys=True)
        _schema_validator(schema_json).validate(normalized)
        parsed, facts, edges, audit, contributions = {}, {}, [], [], {}
        for side in ('A', 'B'):
            candidate, local_facts, local_edges, local_audit, source = _expand_candidate(normalized[side], pair, side)
            parsed[side] = candidate
            facts.update(local_facts)
            edges.extend(local_edges)
            audit.extend(local_audit)
            contributions[side] = source
        comp = normalized['comparison']
        verdict, support = comp['verdict'], comp['support']
        expanded_comp = {k: comp[k] for k in ('verdict', 'basis', 'missing')}
        if verdict in ('A', 'B'):
            own, qid = support.split('.')
            other = 'B' if own == 'A' else 'A'
            selected = parsed[own]['q'][qid]
            if own != verdict or selected[0] != 's':
                raise ValueError('Winner support must be its existing positive question 3')
            own_refs = [f for f in selected[1] if f in pair[own]['local_frame_ids']]
            other_refs = [f for f in selected[1] if f in pair[other]['local_frame_ids']]
            if not own_refs or not other_refs:
                raise ValueError('Winner support must bind both candidates local images; context alone is insufficient')
            expanded_comp[own + '_frames'] = own_refs
            expanded_comp[other + '_frames'] = other_refs
        else:
            for side in ('A', 'B'):
                expanded_comp[side + '_frames'] = list(parsed[side]['frames'])
        parsed['comparison'] = expanded_comp
        validate_canonical(parsed, pair)
        return dict(status='complete', parsed=parsed, raw_parsed=original,
            normalization=dict(policy='stable_reference_id_dedup_only', fields=removed),
            question_audit=audit,
            derivation_audit=dict(format_version=FORMAT_VERSION, observation_records=facts,
                question_dependencies=edges, aggregate_contribution=contributions,
                comparison_support_id=support, expanded_comparison_frames={
                    s: expanded_comp[s+'_frames'] for s in ('A', 'B')},
                all_30_answers_present=True, model_verdict_unchanged=True,
                comparison_semantics_unchanged=True), error=None)
    except (ValueError, TypeError, KeyError, IndexError, jsonschema.ValidationError) as exc:
        return dict(status='invalid', parsed=None, raw_parsed=original,
                    normalization=None, error=f'{type(exc).__name__}: {str(exc)[:1000]}')


def mock_response(pair, mode='unknown'):
    """Synthetic format fixtures only, never evidence or model predictions."""
    if mode not in ('unknown', 'supported', 'counterevidenced'):
        raise ValueError('Unknown synthetic fixture')
    result = {}
    for side in ('A', 'B'):
        own = pair[side]
        other = pair['B' if side == 'A' else 'A']
        q = {p: [['u', [], 'Missing visible detail'],
                 ['u', side+'.'+p+'1', 'Missing contribution evidence'],
                 ['u', '', 'Missing comparison evidence']] for p in PREFIXES}
        result[side] = dict(q=q, state='insufficient', observation='Event unclear', frames=[], facts=[],
            reason_check='insufficient' if own['initial_reason'] else 'not_provided', missing='Event unresolved')
        if mode != 'unknown':
            if not own['local_frame_ids'] or not other['local_frame_ids']:
                raise ValueError('Synthetic definite fixture requires both local images')
            frame, comparator = own['local_frame_ids'][0], other['local_frame_ids'][0]
            result[side].update(state='supported', observation='Visible event', frames=[frame],
                reason_check='supported' if own['initial_reason'] else 'not_provided', missing='')
            for p in PREFIXES:
                q[p] = [['s', [frame], 'Visible event'],
                        ['s', side+'.'+p+'1', 'Specific contribution'],
                        ['s' if side == 'A' else 'c', comparator, 'Observed comparison']]
            if mode == 'counterevidenced' and side == 'B':
                for p in PREFIXES:
                    q[p][1] = ['c', side+'.'+p+'1', 'Visible routine repetition']
                    q[p][2] = ['c', comparator, 'Routine observed comparison']
    result['comparison'] = dict(verdict='insufficient', support='',
        basis='Comparison unresolved', missing='Local evidence missing')
    if mode != 'unknown':
        result['comparison'].update(verdict='A', support='A.A3',
                                    basis='Specific visible difference', missing='')
    return result


def output_examples(pair):
    examples = {'all_unknown': mock_response(pair)}
    if all(pair[s]['local_frame_ids'] for s in ('A', 'B')):
        single, unknown = mock_response(pair, 'supported'), mock_response(pair)
        for side in ('A', 'B'):
            for p in PREFIXES:
                if p != 'A':
                    single[side]['q'][p] = unknown[side]['q'][p]
        examples.update(one_grounded_dimension=single,
            all_dimensions_grounded=mock_response(pair, 'supported'),
            positive_counterevidence=mock_response(pair, 'counterevidenced'))
    return examples
