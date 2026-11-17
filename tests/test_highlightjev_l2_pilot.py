"""L2 scientific contracts: query retention, complete export and matched pooling."""

import pytest

from highlightjev.contracts import DIMENSIONS, Interval, ScoredInterval, dense_export, grade
from highlightjev.l2_pilot import CONFIG, export_l2, plan_questions
from highlightjev.pipeline import run_l2
from highlightjev.prompts import score_question


def item(i, level):
    p = [float(j == level) for j in range(7)]
    return ScoredInterval(Interval(f'w{i:05d}', 3.*i, 3.*(i+1)), {d: grade(p) for d in DIMENSIONS})


def test_no_merge_keeps_every_original_window_even_if_unselected():
    l1 = [item(i, i % 6) for i in range(10)]
    assert export_l2(l1, [l1[2]], 30, False)['dense'] == dense_export(l1, 30)


def test_pool_and_rescore_replace_same_range_preserving_unselected_unknown():
    l1 = [item(0, 0), item(1, 4), item(2, 6)]
    event = item(0, 5)
    event.interval = Interval('m:w00000+w00001', 0., 6., ('w00000', 'w00001'))
    pooled, scored = export_l2(l1, [event], 9, True), export_l2(l1, [event], 9, False)
    assert [x['score'] for x in pooled['dense']] == [2., 2., 2., -1., -1.]
    assert [x['score'] for x in scored['dense']] == [5., 5., 5., -1., -1.]
    assert pooled['dense'][-1]['unknown_fraction'] == 1.


def test_unknown_event_is_not_replaced_with_favorable_old_scores():
    l1 = [item(0, 5), item(1, 4)]
    event = item(0, 6)
    event.interval = Interval('m:w00000+w00001', 0., 6., ('w00000', 'w00001'))
    result = export_l2(l1, [event], 6, False)
    assert all(x['score'] == -1 and x['unknown_fraction'] == 1 for x in result['dense'])


def test_overlapping_event_replacements_are_rejected():
    l1 = [item(i, 3) for i in range(3)]
    event = item(0, 4)
    event.interval = Interval('m:w00000+w00001', 0., 6., ('w00000', 'w00001'))
    with pytest.raises(ValueError, match='Overlapping'):
        export_l2(l1, [event, event], 9, False)


def test_gapped_parent_merge_is_rejected():
    l1 = [item(i, 3) for i in range(3)]
    event = item(0, 4)
    event.interval = Interval('m:w00000+w00002', 0., 9., ('w00000', 'w00002'))
    with pytest.raises(ValueError, match='contiguous'):
        export_l2(l1, [event], 9, False)


def test_every_reachable_question_retains_query_and_original_seven_grade_options():
    row, l1 = {'key': 'qv_test', 'query': 'A red ball is thrown.'}, [item(i, 3) for i in range(4)]
    plan = plan_questions(row, l1)
    assert plan['merge_question_ids']
    assert plan['max_formal_calls'] <= 48
    for qid, value in plan['questions'].items():
        q = value['question']
        assert row['query'] in q['query']
        assert q['id'].startswith('qv_test:L2:')
        assert q['task'] == 'choice'
        if ':merge:' not in qid:
            interval_id, d = qid[len('L2:'):].rsplit(':', 1)
            t = plan['possible_merged_intervals'][interval_id]
            expected = score_question(Interval(t['id'], t['start'], t['end'], tuple(t['parents'])), d, 'L2', row['query'])
            assert q['options'] == expected['options'] and q['query'] == expected['query']
    used = []

    def fake(q):
        used.append(q['id'])
        return [1., 0., 0.] if ':merge:' in q['id'] else [0., 0., 0., 1., 0., 0., 0.]

    run_l2(fake, l1, CONFIG)
    assert set(used) <= set(plan['questions']) and len(used) <= plan['max_formal_calls']


def test_unknown_merge_decision_does_not_trigger_rescoring():
    l1 = [item(i, 3) for i in range(4)]
    used = []

    def ask(q):
        used.append(q['id'])
        return [0., 0., 1.]

    events, decisions, _ = run_l2(ask, l1, CONFIG)
    assert all(':merge:' in q for q in used)
    assert all(not d['merge'] for d in decisions)
    assert export_l2(l1, events, 12, False)['dense'] == dense_export(l1, 12)
