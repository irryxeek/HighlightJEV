"""Same source-bound diagnostic output contract for both candidate verifiers."""
import copy
import json

STATES = ('supported', 'contradicted', 'insufficient')
VERDICTS = ('A', 'B', 'tie', 'insufficient', 'incomparable')


def obj(properties):
    return dict(type='object', properties=properties, required=list(properties), additionalProperties=False)


def text(limit, empty=True):
    return dict(type='string', maxLength=limit, minLength=0 if empty else 1)


def refs(ids, maximum, minimum=0):
    if not ids:
        return dict(type='array', items={'type': 'string'}, maxItems=0)
    return dict(type='array', items={'type': 'string', 'enum': list(ids)}, maxItems=maximum, minItems=minimum)


def candidate_schema(side, definite=False, preferred=False, tied=False):
    variants = []
    for state in STATES:
        if definite and state == 'insufficient':
            continue
        if not side['local_frame_ids'] and state != 'insufficient':
            continue
        variants.append(obj(dict(
            state={'type': 'string', 'enum': [state]},
            observation=text(160, False),
            frames=refs(side['local_frame_ids'], 3, int(state != 'insufficient')),
            facts=refs(side['direct_fact_ids'], 2),
            contribution={'type': 'string', 'enum': ['supported'] if preferred else
                ['supported','contradicted'] if tied else list(STATES)},
            reason_check={'type': 'string', 'enum': list(STATES) if side['initial_reason'] else ['not_provided']},
            why=text(180, False), missing=text(140, state != 'insufficient'))))
    return {'anyOf': variants}


def output_schema(pair):
    variants = []
    for verdict in VERDICTS:
        definite = verdict in ('A', 'B', 'tie')
        if definite and any(not pair[s]['local_frame_ids'] for s in ('A','B')):
            continue
        comparison=obj(dict(
            verdict={'type': 'string', 'enum': [verdict]},
            A_frames=refs(pair['A']['local_frame_ids'], 3, int(definite)),
            B_frames=refs(pair['B']['local_frame_ids'], 3, int(definite)),
            basis=text(200, False), missing=text(160, verdict != 'insufficient')))
        variants.append(obj(dict(
            A=candidate_schema(pair['A'],definite,verdict=='A',verdict=='tie'),
            B=candidate_schema(pair['B'],definite,verdict=='B',verdict=='tie'), comparison=comparison)))
    return {'anyOf':variants}


def inspect(raw, pair):
    import jsonschema
    original = None
    try:
        original = json.loads(raw)
        if not isinstance(original,dict):
            raise ValueError('Expected a JSON object')
        normalized = copy.deepcopy(original)
        removed = []
        for side in ('A', 'B'):
            if isinstance(normalized.get(side), dict):
                for field in ('frames', 'facts'):
                    values = normalized[side].get(field)
                    if isinstance(values, list):
                        unique = list(dict.fromkeys(values))
                        if unique != values: removed.append(side + '.' + field)
                        normalized[side][field] = unique
            comp = normalized.get('comparison')
            if isinstance(comp, dict) and isinstance(comp.get(side+'_frames'), list):
                values = comp[side+'_frames']; unique = list(dict.fromkeys(values))
                if unique != values: removed.append('comparison.'+side+'_frames')
                comp[side+'_frames'] = unique
        jsonschema.validate(normalized, output_schema(pair))
        # Invalid semantic dependencies are not repaired into a different verdict.
        comp = normalized['comparison']
        if comp['verdict'] in ('A','B','tie'):
            if any(normalized[s]['state'] == 'insufficient' for s in ('A','B')):
                raise ValueError('Definite comparison with insufficient candidate observation')
        if comp['verdict'] in ('A','B') and normalized[comp['verdict']]['contribution'] != 'supported':
            raise ValueError('Preferred candidate has no supported viewing contribution')
        for side in ('A', 'B'):
            d=normalized[side]
            if 'insufficient' in (d['state'], d['contribution'], d['reason_check']) and not d['missing'].strip():
                raise ValueError('Insufficient judgment must preserve its evidence gap')
        return dict(status='complete', parsed=normalized, raw_parsed=original,
                    normalization=dict(policy='stable_reference_id_dedup_only', fields=removed), error=None)
    except (ValueError, TypeError, KeyError, jsonschema.ValidationError) as exc:
        return dict(status='invalid', parsed=None, raw_parsed=original,
                    normalization=None, error=f'{type(exc).__name__}: {str(exc)[:1000]}')
