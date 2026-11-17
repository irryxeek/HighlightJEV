"""Ordinary verifier unchanged; V answers 15 source-bound questions per side."""
import copy
import json

from . import legacy_contract as legacy

STATES = legacy.STATES
VERDICTS = legacy.VERDICTS
QUESTION_IDS = tuple(prefix + str(i) for prefix in ('O', 'I', 'E', 'A', 'S')
                     for i in (1, 2, 3))
QUESTION_STATES = {'s': 'supported', 'c': 'counterevidenced',
                   'u': 'insufficient', 'n': 'not_applicable'}


def _question_schema(pair, side, qid):
    own = pair[side]
    other = pair['B' if side == 'A' else 'A']
    allowed = own['local_frame_ids'] + own['context_frame_ids']
    if qid.endswith('3'):
        allowed += other['local_frame_ids']
    allowed = list(dict.fromkeys(allowed))
    def answer(states, evidence):
        return dict(type='array', minItems=3, maxItems=3, prefixItems=[
            {'type': 'string', 'enum': states}, evidence, legacy.text(40, False)])
    variants = [answer(['u', 'n'], legacy.refs(allowed, 2))]
    local = list(dict.fromkeys(own['local_frame_ids']))
    comparator = [frame for frame in allowed if frame not in local]
    if local and (not qid.endswith('3') or comparator):
        # A definite answer must begin with own-local evidence. For relative
        # answers the second ID is structurally a distinct observed reference.
        evidence = dict(type='array', minItems=2 if qid.endswith('3') else 1,
            maxItems=2, prefixItems=[{'type':'string','enum':local},
                {'type':'string','enum':comparator if qid.endswith('3') else allowed}])
        variants.append(answer(['s', 'c'], evidence))
    return {'anyOf': variants}


def output_schema(pair, arm='C_verify'):
    if arm == 'C_verify':
        return legacy.output_schema(pair)
    if arm != 'V_verify':
        raise ValueError('Unknown verifier arm')
    schema = legacy.output_schema(pair)
    # Keep the same outer meaning, with short prose to share the old 1536 cap.
    for variant in schema['anyOf']:
        for side in ('A', 'B'):
            q = legacy.obj({qid: _question_schema(pair, side, qid)
                            for qid in QUESTION_IDS})
            for candidate in variant['properties'][side]['anyOf']:
                candidate['properties']['q'] = copy.deepcopy(q)
                candidate['required'].append('q')
                for name in ('observation', 'why', 'missing'):
                    candidate['properties'][name]['maxLength'] = 64
            for name in ('basis', 'missing'):
                variant['properties']['comparison']['properties'][name]['maxLength'] = 80
    return schema


def _validate_questions(parsed, pair):
    audit = []
    for side in ('A', 'B'):
        local = set(pair[side]['local_frame_ids'])
        context = set(pair[side]['context_frame_ids']) - local
        other = 'B' if side == 'A' else 'A'
        other_local = set(pair[other]['local_frame_ids']) - local
        questions = parsed[side]['q']
        for qid in QUESTION_IDS:
            state, frame_ids, note = questions[qid]
            evidence = set(frame_ids)
            if not note.strip():
                raise ValueError(f'{side}.{qid}: basis or evidence gap is empty')
            if state in ('s', 'c'):
                if not evidence.intersection(local):
                    raise ValueError(f'{side}.{qid}: definite answer lacks own local evidence')
                if qid.endswith('2') and questions[qid[0] + '1'][0] != 's':
                    raise ValueError(f'{side}.{qid}: contribution requires supported observation')
                if qid.endswith('3'):
                    if any(questions[qid[0] + str(i)][0] != 's' for i in (1, 2)):
                        raise ValueError(f'{side}.{qid}: relative answer requires supported observation and contribution')
                    if not evidence.intersection(context | other_local):
                        raise ValueError(f'{side}.{qid}: relative answer lacks a distinct supplied comparator')
            audit.append(dict(side=side, question_id=qid, state=QUESTION_STATES[state],
                              compact_state=state, frame_ids=list(frame_ids), basis=note))
        contribution = parsed[side]['contribution']
        contribution_states = [questions[p + '2'][0] for p in ('O', 'I', 'E', 'A', 'S')]
        if contribution == 'supported' and 's' not in contribution_states:
            raise ValueError(f'{side}: supported overall contribution lacks a supported question 2')
        if contribution == 'contradicted' and ('c' not in contribution_states or
                                              any(s not in ('c', 'n') for s in contribution_states)):
            raise ValueError(f'{side}: contradicted overall contribution lacks nonconflicting positive counterevidence')
        observed_refs = set(parsed[side]['frames'])
        if contribution == 'supported' and not any(
                questions[p + '2'][0] == 's' and observed_refs.intersection(questions[p + '2'][1])
                for p in ('O', 'I', 'E', 'A', 'S')):
            raise ValueError(f'{side}: overall observation and supporting contribution references are disjoint')
    comp = parsed['comparison']
    if comp['verdict'] in ('A', 'B'):
        side = comp['verdict']
        other = 'B' if side == 'A' else 'A'
        own_comp = set(comp[side + '_frames'])
        other_comp = set(comp[other + '_frames'])
        if not any(parsed[side]['q'][p + '3'][0] == 's' and
                   own_comp.intersection(parsed[side]['q'][p + '3'][1]) and
                   other_comp.intersection(parsed[side]['q'][p + '3'][1])
                   for p in ('O', 'I', 'E', 'A', 'S')):
            raise ValueError('Preferred side lacks a supported question 3 bound to both comparison references')
    return audit


def inspect(raw, pair, arm='C_verify'):
    if arm == 'C_verify':
        return legacy.inspect(raw, pair)
    if arm != 'V_verify':
        raise ValueError('Unknown verifier arm')
    import jsonschema
    original = None
    try:
        original = json.loads(raw)
        if not isinstance(original, dict):
            raise ValueError('Expected a JSON object')
        normalized = copy.deepcopy(original)
        removed = []
        for side in ('A', 'B'):
            if not isinstance(normalized.get(side), dict):
                raise ValueError('Missing candidate object')
            questions = normalized[side].get('q')
            if not isinstance(questions, dict):
                raise ValueError('Missing complete per-question answer object')
            for qid, entry in questions.items():
                if isinstance(entry, list) and len(entry) == 3 and isinstance(entry[1], list):
                    if any(not isinstance(x, str) for x in entry[1]):
                        raise ValueError('Question references must be ordinary frame IDs')
                    unique = list(dict.fromkeys(entry[1]))
                    if unique != entry[1]:
                        removed.append(f'{side}.q.{qid}.frames')
                        entry[1] = unique
        # Reuse exactly the old validation and ID normalization for common fields.
        outer = copy.deepcopy(normalized)
        for side in ('A', 'B'):
            outer[side].pop('q', None)
        checked = legacy.inspect(json.dumps(outer), pair)
        if checked['status'] != 'complete':
            raise ValueError('Common output contract: ' + str(checked['error']))
        for side in ('A', 'B'):
            questions = normalized[side]['q']
            normalized[side] = checked['parsed'][side]
            normalized[side]['q'] = questions
        normalized['comparison'] = checked['parsed']['comparison']
        removed.extend(checked['normalization']['fields'])
        jsonschema.validate(normalized, output_schema(pair, arm))
        audit = _validate_questions(normalized, pair)
        return dict(status='complete', parsed=normalized, raw_parsed=original,
                    normalization=dict(policy='stable_reference_id_dedup_only', fields=removed),
                    question_audit=audit, error=None)
    except (ValueError, TypeError, KeyError, jsonschema.ValidationError) as exc:
        return dict(status='invalid', parsed=None, raw_parsed=original,
                    normalization=None, error=f'{type(exc).__name__}: {str(exc)[:1000]}')


def mock_response(pair, mode='unknown'):
    """Synthetic format fixtures only: never predictions or semantic evidence."""
    if mode not in ('unknown', 'supported', 'counterevidenced'):
        raise ValueError('Unknown synthetic fixture')
    result = {}
    for side in ('A', 'B'):
        local = pair[side]['local_frame_ids']
        other = pair['B' if side == 'A' else 'A']['local_frame_ids']
        if mode != 'unknown' and (not local or not other):
            raise ValueError('Synthetic definite fixture requires both local images')
        result[side] = dict(state='insufficient', observation='Event unclear', frames=[], facts=[],
            contribution='insufficient', reason_check='insufficient' if pair[side]['initial_reason'] else 'not_provided',
            why='Missing visible detail', missing='Event unresolved',
            q={qid:['u', [], 'Missing visible detail'] for qid in QUESTION_IDS})
        if mode != 'unknown':
            result[side].update(state='supported', observation='Visible event', frames=[local[0]],
                contribution='supported', why='Visible contribution', missing='')
            result[side]['reason_check'] = 'supported' if pair[side]['initial_reason'] else 'not_provided'
            for p in ('O', 'I', 'E', 'A', 'S'):
                result[side]['q'][p+'1'] = ['s', [local[0]], 'Visible event']
                result[side]['q'][p+'2'] = ['s', [local[0]], 'Specific contribution']
                result[side]['q'][p+'3'] = ['s' if side == 'A' else 'c',
                                         [local[0], other[0]], 'Observed comparison']
    result['comparison'] = dict(verdict='insufficient', A_frames=[], B_frames=[],
        basis='Comparison unresolved', missing='Local evidence missing')
    if mode != 'unknown':
        result['comparison'].update(verdict='A', A_frames=[pair['A']['local_frame_ids'][0]],
            B_frames=[pair['B']['local_frame_ids'][0]], basis='Specific visible difference', missing='')
    if mode == 'counterevidenced':
        # Definite absence of contribution is different from an evidence gap.
        result['B'].update(contribution='contradicted', why='Visible routine repetition')
        for p in ('O', 'I', 'E', 'A', 'S'):
            result['B']['q'][p+'2'] = ['c', [pair['B']['local_frame_ids'][0]], 'Visible routine repetition']
            result['B']['q'][p+'3'] = ['n', [], 'No contribution to compare']
    return result


def output_examples(pair):
    """CPU capacity/grammar fixtures, labelled synthetic and never saved as results."""
    examples = {'all_unknown': mock_response(pair)}
    if all(pair[s]['local_frame_ids'] for s in ('A', 'B')):
        single = mock_response(pair, 'supported')
        for side in ('A', 'B'):
            for qid in QUESTION_IDS:
                if not qid.startswith('A'):
                    single[side]['q'][qid] = ['u', [], 'Missing specific detail']
        examples['one_grounded_dimension'] = single
        examples['all_dimensions_grounded'] = mock_response(pair, 'supported')
        examples['positive_counterevidence'] = mock_response(pair, 'counterevidenced')
    return examples
