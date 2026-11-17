"""Mr.HiSum transfer keeps its query-free task and one-second native timeline."""

import pytest

from highlightjev.contracts import DIMENSIONS, Interval, ScoredInterval, dense_export, grade
from highlightjev.l2_mr_pilot import fixed_rows
from highlightjev.l2_pilot import export_l2, plan_questions
from highlightjev.prompts import merge_question, score_question


def item(i, level, end=None):
    p = [float(j == level) for j in range(7)]
    return ScoredInterval(Interval(f'w{i:05d}', 3.*i, end or 3.*(i+1)), {d: grade(p) for d in DIMENSIONS})


def test_mr_event_questions_keep_original_unconditioned_grade_contract():
    l1 = [item(i, 3) for i in range(4)]
    plan = plan_questions({'key': 'mrhisum_test', 'dataset': 'mrhisum',
        'original_L1_query_condition': None, 'query': 'Highlight of this video.'}, l1)
    for qid, entry in plan['questions'].items():
        q = entry['question']
        assert 'User request' not in q['query'] and 'Highlight of this video.' not in q['query']
        if ':merge:' in qid:
            _, _, a, b = qid.split(':')
            expected = merge_question(next(x.interval for x in l1 if x.interval.id == a),
                next(x.interval for x in l1 if x.interval.id == b))
        else:
            interval_id, dimension = qid[len('L2:'):].rsplit(':', 1)
            t = plan['possible_merged_intervals'][interval_id]
            expected = score_question(Interval(t['id'], t['start'], t['end'], tuple(t['parents'])), dimension, 'L2')
        assert q == expected | {'id': 'mrhisum_test:' + expected['id']}


def test_mr_does_not_silently_turn_generic_request_into_an_object_constraint():
    with pytest.raises(ValueError, match='query-free'):
        plan_questions({'key': 'mrhisum_test', 'dataset': 'mrhisum',
            'original_L1_query_condition': 'Highlight of this video.'}, [item(0, 3), item(1, 3)])


def test_one_second_export_keeps_partial_tail_and_unknown_without_resampling():
    l1 = [item(0, 0), item(1, 4), item(2, 6, end=8.)]
    event = item(0, 5)
    event.interval = Interval('m:w00000+w00001', 0., 6., ('w00000', 'w00001'))
    pool, rescore = (export_l2(l1, [event], 8., p, grid_seconds=1.) for p in (True, False))
    assert [x['score'] for x in pool['dense']] == [2.] * 6 + [-1.] * 2
    assert [x['score'] for x in rescore['dense']] == [5.] * 6 + [-1.] * 2
    assert [(x['start'], x['end']) for x in rescore['dense']] == [(i, i+1) for i in range(8)]
    assert export_l2(l1, [], 8., False, grid_seconds=1.)['dense'] == dense_export(l1, 8., 1.)


def test_qv_default_remains_two_seconds():
    l1 = [item(0, 2), item(1, 3)]
    assert export_l2(l1, [], 6., False)['dense'] == dense_export(l1, 6., 2.)


def test_mr_manifest_uses_all_twenty_in_original_order():
    rows = [{'dataset': 'mrhisum', 'vid': f'video_{i}', 'duration': 9,
        'annotation_duration': 9, 'grid_seconds': 1, 'original_L1_query_condition': None} for i in range(20)]
    assert fixed_rows({'cases': [{'dataset': 'qv'}] + rows}) == rows
    with pytest.raises(ValueError, match='unchanged'):
        fixed_rows({'cases': rows[:-1]})
    with pytest.raises(ValueError, match='unchanged'):
        fixed_rows({'cases': rows[:-1] + [rows[0]]})
    with pytest.raises(ValueError, match='unchanged'):
        fixed_rows({'cases': [r | {'grid_seconds': 2} for r in rows]})
