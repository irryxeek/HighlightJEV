"""Mr.HiSum TG scope, generic request, native score grid and cost accounting."""

from pathlib import Path

import pytest

from highlightjev.contracts import write_json
from highlightjev.tg_mr_full import (
    GENERIC_QUERY,
    account,
    check_plan,
    load_qa_scores,
    native_metrics,
    transfer_rows,
)
from highlightjev.tg_pilot import grounding_question, project_curve


def original_rows():
    return [{'key': f'mrhisum_video_{i}', 'vid': f'video_{i}', 'source_video': f'video_{i}',
        'dataset': 'mrhisum', 'query': GENERIC_QUERY, 'query_condition': None, 'duration': 3,
        'grid_seconds': 1, 'reuse': None} for i in range(1888)]


def plan():
    return {'cases': transfer_rows(original_rows(), Path('/old')), 'total_cases': 1888, 'reused_cases': 0,
        'formal_new_questions': 1888, 'cache_diagnostic_new_questions': 3776, 'max_attempts': 5664,
        'max_attempts_per_shard': [1416] * 4, 'max_logical_input_tokens': 139198464,
        'max_worker_starts': 4, 'max_concurrent_gpus': 4, 'max_worker_seconds': 7200,
        'max_gpu_seconds': 28800, 'retries': 0, 'generated_tokens': 0, 'context': 24576,
        'execution_authorized': True}


def test_scope_keeps_all_original_ids_order_and_marks_generic_request():
    source = original_rows()
    rows = transfer_rows(source, Path('/old'))
    check_plan(plan())
    assert [r['key'] for r in rows] == [r['key'] for r in source]
    assert all(r['query_condition'] is None for r in source)
    assert all(grounding_question(r)['query'] == GENERIC_QUERY for r in rows)
    assert all(grounding_question(r)['task'] == 'grounding' for r in rows)
    assert [sum(r['shard'] == i for r in rows) for i in range(4)] == [472] * 4


@pytest.mark.parametrize('change', ['missing', 'duplicate', 'query', 'two_second_grid', 'retry', 'budget', 'replay'])
def test_rejects_silent_subset_query_changes_budget_transfer_or_replay(change):
    spec = plan()
    if change == 'missing':
        spec['cases'].pop()
    elif change == 'duplicate':
        spec['cases'][1]['key'] = spec['cases'][0]['key']
    elif change == 'query':
        spec['cases'][0]['query_condition'] = 'A different event'
    elif change == 'two_second_grid':
        spec['cases'][0]['grid_seconds'] = 2
    elif change == 'retry':
        spec['retries'] = 1
    elif change == 'budget':
        spec['max_attempts'] += 1
    else:
        spec['cases'][0]['reuse_tg'] = True
    with pytest.raises(ValueError):
        check_plan(spec)


def test_native_one_second_projection_keeps_probability_and_partial_tail():
    dense = project_curve([.2, .8], [[0., 1.5], [1.5, 2.2]], 3, step=1)
    assert [c['score'] for c in dense] == pytest.approx([.2, .5, .8])
    assert [c['observed_fraction'] for c in dense] == pytest.approx([1, 1, .2])
    assert [(c['start'], c['end']) for c in dense] == [(0, 1), (1, 2), (2, 3)]
    with pytest.raises(ValueError, match='missing'):
        project_curve([.2], [[0, 2]], 3, step=1)


def test_original_qa_partial_tail_export_preserves_unknown_and_all_seconds(tmp_path):
    from highlightjev.contracts import file_digest

    dense = [{'start': 0, 'end': 1, 'score': 2.5, 'failure_fraction': 0},
             {'start': 1, 'end': 2, 'score': -1, 'failure_fraction': 0}]
    write_json(tmp_path / 'dense.json', dense)
    write_json(tmp_path / 'complete.json', {'status': 'complete',
        'files': {'dense.json': file_digest(tmp_path / 'dense.json')}})
    assert load_qa_scores({'qa_source': str(tmp_path), 'duration': 2}) == [2.5, -1]
    with pytest.raises(ValueError, match='timeline'):
        load_qa_scores({'qa_source': str(tmp_path), 'duration': 3})


def test_metric_adapter_keeps_full_probabilities_and_failure_is_not_constant_model():
    seen = []

    def hd(values, gt):
        seen.append(list(values))
        return {'AP50': 60., 'AP15': 40.}

    def summary(values, cps, gt):
        seen.append(list(values))
        return {'F1': 30.}

    helpers = {'hd_metrics': hd, 'summary_metric': summary}
    values = [.1, .49, .51, .9]
    assert native_metrics(values, [0] * 4, [], [], helpers) == {'mAP50': 60., 'mAP15': 40., 'F1': 30.}
    assert seen == [values, values]
    assert native_metrics(None, [0] * 4, [], [], helpers) == {'mAP50': 0., 'mAP15': 0., 'F1': 0.}
    assert len(seen) == 2
    with pytest.raises(ValueError, match='Incomplete'):
        native_metrics([.2], [0] * 4, [], [], helpers)


def test_ledger_charges_failed_call_without_borrowing_old_budget(tmp_path):
    import json

    folder = tmp_path / 'shard_0'
    folder.mkdir()
    events = [{'attempt': 1, 'status': 'started', 'input_tokens': 123},
              {'attempt': 1, 'status': 'failed'}]
    (folder / 'requests.jsonl').write_text('\n'.join(json.dumps(e) for e in events))
    costs, phases = account(tmp_path, plan(), False)
    assert costs[0]['counts'] == {'started': 1, 'failed': 1}
    assert costs[0]['logical_input_tokens'] == 123 and costs[0]['unfinished_attempts'] == 0
    assert phases == {}
    events.append(events[1])
    (folder / 'requests.jsonl').write_text('\n'.join(json.dumps(e) for e in events))
    with pytest.raises(ValueError, match='Duplicate'):
        account(tmp_path, plan(), False)


def test_mr_dispatch_uses_same_tg_worker_with_independent_verifier(monkeypatch, tmp_path):
    import highlightjev.tg_mr_full as runner

    captured = {}

    def worker(root, index, **kwargs):
        captured.update(root=root, index=index, **kwargs)

    monkeypatch.setattr(runner.tg_full, 'worker', worker)
    runner.worker(tmp_path, 2)
    assert captured == {'root': tmp_path, 'index': 2, 'verify_fn': runner.verify}


def test_mr_supervisor_dispatches_mr_evaluator_and_not_qv(monkeypatch, tmp_path):
    import highlightjev.tg_mr_full as runner

    captured = {}
    monkeypatch.setattr(runner.tg_full, 'queue', lambda root, **kwargs: captured.update(root=root, **kwargs))
    runner.queue(tmp_path)
    assert captured == {'root': tmp_path, 'verify_fn': runner.verify, 'module': 'highlightjev.tg_mr_full'}
