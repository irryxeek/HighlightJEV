"""Continuation must exclude completed queries and preserve the fusion/cache contracts."""

import copy

import pytest

from highlightjev import tg_m2m4_pilot as pilot
from highlightjev.contracts import DIMENSIONS, digest, write_json
from highlightjev.tg_fusion_analysis import mean_fusion
from highlightjev.tg_m2m4_full import VERSION, cache_audit, check_plan, protect_receipt, schedule
from highlightjev.tg_pilot import project_curve
from highlightjev.tg_value_pilot import fuse_max


def plan():
    rows = [{'key': f'qv_{i}', 'dataset': 'qv', 'query': 'fixed', 'query_condition': 'fixed'} for i in range(1550)]
    return {'cases': schedule(rows, {f'qv_{i}' for i in range(20)}), 'version': VERSION,
        'total_cases': 1550, 'reused_cases': 20, 'formal_new_questions': 7650,
        'diagnostic_new_questions': 40, 'max_attempts': 7690,
        'max_attempts_per_shard': [1925, 1925, 1920, 1920], 'context': 24576,
        'max_logical_input_tokens': 7690 * 24576, 'max_worker_starts': 4, 'max_concurrent_gpus': 4,
        'max_worker_seconds': 7200, 'max_gpu_seconds': 28800, 'generated_tokens': 0,
        'retries': 0, 'execution_authorized': True, 'fusion': 'native_cell_max_then_original_grid_projection',
        'reported_fusions': ['max', 'arithmetic_mean'], 'prompt_spec': pilot.prompt_spec(),
        'prompt_sha256': digest(pilot.prompt_spec())}


def test_reuse_and_diagnostics_are_determined_before_labels():
    spec = plan()
    check_plan(spec)
    assert all(r['shard'] is None and r['new_attempts'] == 0 for r in spec['cases'][:20])
    assert [r['key'] for r in spec['cases'] if r['cache_diagnostic']] == ['qv_20', 'qv_21', 'qv_22', 'qv_23']
    assert [sum(r['new_attempts'] for r in spec['cases'] if r['shard'] == i) for i in range(4)] == [1925, 1925, 1920, 1920]
    assert sum(r['formal_questions'] for r in spec['cases']) == 7650


@pytest.mark.parametrize('change', ['rerun', 'duplicate', 'diagnostic', 'budget', 'prompt', 'fusion', 'retry', 'auth'])
def test_no_replay_or_silent_scope_change(change):
    spec = copy.deepcopy(plan())
    if change == 'rerun':
        spec['cases'][0]['shard'] = 0
    elif change == 'duplicate':
        spec['cases'][21]['key'] = spec['cases'][20]['key']
    elif change == 'diagnostic':
        spec['cases'][24]['cache_diagnostic'] = True
    elif change == 'budget':
        spec['max_attempts'] += 1
    elif change == 'prompt':
        spec['prompt_spec']['rules']['information'] = 'any talking'
    elif change == 'fusion':
        spec['reported_fusions'] = ['max']
    elif change == 'retry':
        spec['retries'] = 1
    else:
        spec['execution_authorized'] = False
    with pytest.raises(ValueError):
        check_plan(spec)


def test_every_new_case_requires_one_shared_cache_and_five_queries():
    first = {d: [.1, .7] for d in DIMENSIONS}
    result = cache_audit(first, None, None, {'misses': 1, 'hits': 4, 'queries': 5})
    assert result['cached_gate_passed'] and not result['numerical_repeat_tested']
    assert result['repeat_max_abs_error'] is None
    for stats in ({'misses': 2, 'hits': 3, 'queries': 5}, {'misses': 1, 'hits': 3, 'queries': 4}):
        with pytest.raises(ValueError):
            cache_audit(first, None, None, stats)


def test_first_new_case_retains_numerical_gate_but_not_cross_path_equivalence():
    first = {d: [.1, .7] for d in DIMENSIONS}
    fresh = {d: [.2, .8] for d in DIMENSIONS}
    result = cache_audit(first, first, fresh, {'misses': 1, 'hits': 9, 'queries': 10})
    assert result['numerical_repeat_tested'] and not result['cross_path_equivalence_claimed']
    changed = copy.deepcopy(first)
    changed['outcome'][0] += .001
    with pytest.raises(ValueError):
        cache_audit(first, changed, fresh, {'misses': 1, 'hits': 9, 'queries': 10})


def test_fusions_use_all_native_cells_before_projection():
    curves = {d: [0., 0.] for d in DIMENSIONS}
    curves['outcome'] = [1., 0.]
    curves['information'] = [0., 1.]
    bounds = [[0., 1.], [1., 2.]]
    assert project_curve(fuse_max(curves), bounds, 2.)[0]['score'] == 1.
    assert project_curve(mean_fusion(curves), bounds, 2.)[0]['score'] == pytest.approx(.2)
    assert max(project_curve(v, bounds, 2.)[0]['score'] for v in curves.values()) == .5


def test_reuse_requires_original_prediction_receipt(tmp_path):
    write_json(tmp_path / 'prediction.json', {'changed': True})
    write_json(tmp_path / 'complete.json', {'files': {'prediction.json': 'unmatched'}})
    with pytest.raises(ValueError, match='Source prediction changed'):
        protect_receipt(tmp_path, {})
