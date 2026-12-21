"""One direct highlight grade per interval using the native Valen score head."""

import json
from dataclasses import asdict

from .contracts import ScoredInterval, dense_export, windows
from .prompts import COMMON, span
from .valen_score import state_messages

ARM = 'Valen_highlight'
ANCHORS = (
    'Not a highlight; no contribution to retaining this interval.',
    'Very little highlight value; little is lost by omitting this interval.',
    'Some highlight value; an optional supporting moment.',
    'A clear highlight worth retaining.',
    'A strong highlight, among the most worthwhile moments in the video.',
    'An essential highlight; a core moment to retain in this video.',
)


def questions(row, intervals):
    condition = ''
    if row['dataset'] == 'qv':
        query = row['query']
        if not isinstance(query, str) or not query.strip() or '<|' in query:
            raise ValueError('Invalid user query')
        condition = (f'User request: {json.dumps(query, ensure_ascii=False)}. '
                     'Assess contribution ONLY to highlights relevant to this request. '
                     'Unrelated footage contributes level 0, even if it is exciting in general. '
                     'Assess only the available sampled visual evidence. '
                     'The request describes desired content; it is not evidence that this content is visible. ')
    elif row['dataset'] != 'mrhisum':
        raise ValueError('Unfrozen dataset')
    return {f'{interval.id}:highlight': {
        'type': 'score',
        'instructions': COMMON + condition + f'Target interval: {span(interval)}. '
                        'How strongly does this interval qualify as a highlight worth retaining? '
                        'Judge its overall highlight value directly. Select one level.',
        'criteria': [f'{i}: {text}' for i, text in enumerate(ANCHORS)],
    } for interval in intervals}


def compile_questions(compiler, row, intervals):
    request = {'state': {'messages': state_messages(row)}, 'questions': questions(row, intervals)}
    state = compiler.compile({'request': request})
    if state.inputs is None or len(state.questions) != len(intervals):
        raise ValueError('Incomplete single-highlight compilation')
    if any(q.kind != 'score' or q.keys != list(map(str, range(6))) for q in state.questions):
        raise ValueError('Expected six ordered highlight grades')
    return request, state


def frozen_groups(row, contracts):
    """Preserve the predecessor's exact group boundaries, not length-based repacking."""
    flattened = []
    for index, contract in enumerate(contracts):
        intervals = contract['intervals']
        if (contract['index'] != index or not 1 <= len(intervals) <= 3
                or contract['readouts'] != 5 * len(intervals)):
            raise ValueError('Unexpected predecessor group contract')
        flattened.extend(intervals)
    expected = [asdict(t) for t in windows(row['duration'], 3.)]
    if json.loads(json.dumps(flattened)) != json.loads(json.dumps(expected)):
        raise ValueError('Predecessor groups do not cover the fixed timeline exactly')
    return [c['intervals'] for c in contracts]


def export(row, answers):
    intervals = windows(row['duration'], 3.)
    if set(answers) != set(questions(row, intervals)):
        raise ValueError('Incomplete direct highlight coverage')
    items = [ScoredInterval(t, {'highlight': answers[f'{t.id}:highlight']}) for t in intervals]
    # There is no five-dimension dominant field or fusion in this condition.
    l1 = [{'interval': asdict(t), 'highlight': answers[f'{t.id}:highlight']} for t in intervals]
    return l1, {ARM: dense_export(items, row['duration'], row['grid_seconds'])}
