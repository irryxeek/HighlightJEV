import copy
from types import SimpleNamespace

import pytest

from highlightjev import valen_score as v
from highlightjev.contracts import DIMENSIONS, windows
from highlightjev.prompts import ANCHORS


def row(dataset='qv'):
    return {'key': 'test', 'dataset': dataset, 'query': 'A player scores a goal.',
            'duration': 7., 'grid_seconds': 2, 'video_path': '/tmp/example.mp4'}


def response(questions, value=2):
    return {key: {'type': 'score', 'score': float(value), 'confidence': 1.,
                 'probabilities': {str(i): float(i == value) for i in range(6)},
                 'legend': {str(i): text for i, text in enumerate(q['criteria'])}}
            for key, q in questions.items()}


def test_score_uses_ordered_five_value_rubrics_without_unknown_numeric_bin():
    request = v.questions(row(), windows(7, 3))
    assert len(request) == 15
    for key, question in request.items():
        dim = key.split(':')[1]
        assert question['type'] == 'score'
        assert question['criteria'] == [f'{i}: {text}' for i, text in enumerate(ANCHORS[dim])]
        assert row()['query'] in question['instructions']
        assert 'select U' not in question['instructions']


def test_generic_dataset_does_not_receive_a_fabricated_content_constraint():
    request = v.questions(row('mrhisum'), windows(3, 3))
    assert all(row()['query'] not in x['instructions'] for x in request.values())


@pytest.mark.parametrize('problem', ['missing', 'nan', 'wrong_expectation', 'unknown_bin', 'reordered_legend'])
def test_bad_score_output_is_not_silently_repaired(problem):
    q = v.questions(row(), windows(3, 3))
    raw = response(q)
    key = next(iter(raw))
    if problem == 'missing':
        del raw[key]
    elif problem == 'nan':
        raw[key]['probabilities']['0'] = float('nan')
    elif problem == 'wrong_expectation':
        raw[key]['score'] = 5.
    elif problem == 'unknown_bin':
        raw[key]['probabilities']['6'] = 0.
    else:
        raw[key]['legend']['0'], raw[key]['legend']['1'] = raw[key]['legend']['1'], raw[key]['legend']['0']
    with pytest.raises(ValueError):
        v.checked_answers(raw, q)


def test_full_timeline_overlap_projection_preserves_different_max_and_mean():
    r = row()
    q = v.questions(r, windows(r['duration'], 3))
    raw = response(q, 0)
    for key in ['w00000:outcome', 'w00001:kinetic']:
        raw[key] = response({key: q[key]}, 5)[key]
    answers = v.checked_answers(raw, q)
    before = copy.deepcopy(answers)
    l1, dense = v.export(r, answers)
    assert len(l1) == 3 and list(l1[0]['dimensions']) == list(DIMENSIONS)
    assert [c['score'] for c in dense['Valen_score_max']] == [5, 5, 5, 0]
    assert [c['score'] for c in dense['Valen_score_mean']] == [1, 1, 1, 0]
    assert [c['score'] for c in dense['outcome']] == [5, 2.5, 0, 0]
    assert answers == before
    del answers[next(iter(answers))]
    with pytest.raises(ValueError, match='Incomplete'):
        v.export(r, answers)


def test_packing_is_chronological_and_never_splits_five_questions(monkeypatch):
    def compile_mock(compiler, r, intervals):
        if len(intervals) > 2:
            raise ValueError('Shared state: 17000 tokens exceed max_length=16384; no truncation')
        return v.questions(r, intervals), SimpleNamespace(logical_tokens=100 * len(intervals))
    monkeypatch.setattr(v, 'compile_questions', compile_mock)
    packed = v.groups(row(), None)
    assert [len(x[0]) for x in packed] == [2, 1]
    assert [t.start for x in packed for t in x[0]] == [0., 3., 6.]
    assert [len(x[1]) for x in packed] == [10, 5]


def test_prepared_processor_refuses_wrong_media_binding():
    p = v.PreparedProcessor(None, {'input_ids': 'sentinel'}, ['frozen'])
    assert p.apply_chat_template(['frozen'], tokenize=True)['input_ids'] == 'sentinel'
    with pytest.raises(ValueError):
        p.apply_chat_template(['other_video'], tokenize=True)
