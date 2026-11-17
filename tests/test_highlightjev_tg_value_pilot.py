"""Five value queries keep native TG outputs, query constraints and bounded scope."""

import copy

import pytest

from highlightjev.contracts import DIMENSIONS
from highlightjev.tg_pilot import project_curve
from highlightjev.tg_value_pilot import (
    VALUE_DESCRIPTIONS,
    cache_checks,
    check_plan,
    fuse_max,
    value_questions,
)


def test_QV_value_queries_retain_original_request_and_native_grounding_task():
    row = {'key': 'qv_1', 'dataset': 'qv', 'query': 'A person attempts a difficult jump.'}
    questions = value_questions(row)
    assert len(questions) == 5 and len({q['id'] for q in questions}) == 5
    assert [q['id'].rsplit(':', 1)[1] for q in questions] == list(DIMENSIONS)
    assert all(q['task'] == 'grounding' and 'options' not in q and row['query'] in q['query'] for q in questions)
    assert all('do not infer unheard speech or audio' in q['query'] for q in questions)


def test_generic_dataset_does_not_invent_an_annotated_event_query():
    q = value_questions({'key': 'mr_1', 'dataset': 'mrhisum', 'query': 'Highlight of this video.'})
    assert all(x['query'].startswith('Within this video, locate highlight moments') for x in q)
    assert 'polite smile' in q[2]['query']
    assert 'branding' in q[1]['query']


def test_fusion_preserves_independent_probability_semantics_and_order_before_projection():
    curves = dict.fromkeys(DIMENSIONS, [0., 0.])
    curves['outcome'], curves['affect'] = [.9, 0.], [0., .8]
    values = fuse_max(curves)
    assert values == [.9, .8]
    assert sum(values) > 1
    assert project_curve(values, [[0, 1], [1, 2]], 2)[0]['score'] == pytest.approx(.85)


@pytest.mark.parametrize('change', ['missing', 'length', 'nonfinite', 'out_of_range'])
def test_fusion_cannot_hide_missing_or_bad_dimensions(change):
    curves = {d: [.2, .4] for d in DIMENSIONS}
    if change == 'missing':
        del curves['affect']
    elif change == 'length':
        curves['affect'] = [.2]
    elif change == 'nonfinite':
        curves['affect'] = [float('nan'), .2]
    else:
        curves['affect'] = [2., .2]
    with pytest.raises(ValueError):
        fuse_max(curves)


def test_every_dimension_is_checked_after_other_queries_without_enforcing_fresh_equivalence():
    curves = {d: [.2, .8] for d in DIMENSIONS}
    fresh = {d: [.1, .9] for d in DIMENSIONS}
    stats = {'queries': 10, 'misses': 1}
    result = cache_checks(curves, copy.deepcopy(curves), fresh, stats)
    assert result['cached_gate_passed'] and not result['cross_path_equivalence_claimed']
    changed = copy.deepcopy(curves)
    changed['sensory'][1] = .81
    assert not cache_checks(curves, changed, fresh, stats)['cached_gate_passed']
    assert not cache_checks(curves, curves, fresh, {'queries': 9, 'misses': 1})['cached_gate_passed']


def plan():
    return {'cases': [{'key': f'{ds}_{i}', 'dataset': ds, 'shard': shard, 'reuse_tg': False}
                     for shard, ds in enumerate(('qv', 'mrhisum')) for i in range(20)],
        'total_cases': 40, 'reused_cases': 0, 'max_attempts': 600, 'max_attempts_per_shard': [300, 300],
        'formal_new_questions': 200, 'diagnostic_new_questions': 400, 'max_logical_input_tokens': 14745600,
        'context': 24576, 'generated_tokens': 0, 'retries': 0, 'max_worker_starts': 2,
        'max_concurrent_gpus': 2, 'max_worker_seconds': 900, 'max_gpu_seconds': 1800,
        'execution_authorized': True, 'fusion': 'native_cell_max_then_original_grid_projection',
        'value_descriptions': VALUE_DESCRIPTIONS}


def test_scope_is_two_complete_fixed_subsets_with_independent_new_budget():
    spec = plan()
    check_plan(spec)
    for field, value in [('max_attempts', 601), ('retries', 1), ('fusion', 'tuned_weights')]:
        changed = copy.deepcopy(spec)
        changed[field] = value
        with pytest.raises(ValueError):
            check_plan(changed)
    spec['cases'].pop()
    with pytest.raises(ValueError):
        check_plan(spec)
