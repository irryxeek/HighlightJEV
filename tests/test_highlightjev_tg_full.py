"""Full-QV TG reuse, bounded worker ownership, and independent accounting."""

import signal
from types import SimpleNamespace

import pytest

from highlightjev.campaign import read
from highlightjev.contracts import file_digest, write_json
from highlightjev.tg_full import assign_shards, check_plan, load_qa_scores


def plan():
    rows = [{'key': f'qv_{i}', 'dataset': 'qv', 'query_condition': 'x', 'query': 'x'} for i in range(1550)]
    rows = assign_shards(rows, {f'qv_{i}' for i in range(20)})
    return {'cases': rows, 'max_attempts_per_shard': [1149, 1149, 1146, 1146],
        'max_attempts': 4590, 'max_worker_starts': 4, 'retries': 0, 'execution_authorized': True}


def test_completed_pilot_is_excluded_without_changing_the_full_denominator():
    spec = plan()
    check_plan(spec)
    assert len(spec['cases']) == 1550
    assert all(r['shard'] is None for r in spec['cases'][:20])
    assert [r['key'] for r in spec['cases'][20:]] == [f'qv_{i}' for i in range(20, 1550)]
    assert {r['key'] for r in spec['cases'] if r['shard'] == 0}.isdisjoint({f'qv_{i}' for i in range(20)})


@pytest.mark.parametrize('change', ['rerun', 'duplicate', 'extra_budget', 'retry'])
def test_frozen_scope_rejects_replay_or_implicit_budget_transfer(change):
    spec = plan()
    if change == 'rerun':
        spec['cases'][0]['shard'] = 0
    elif change == 'duplicate':
        spec['cases'][21]['key'] = spec['cases'][20]['key']
    elif change == 'extra_budget':
        spec['max_attempts'] += 60
    else:
        spec['retries'] = 1
    with pytest.raises(ValueError):
        check_plan(spec)


def test_unknown_reused_ids_are_not_silently_dropped():
    with pytest.raises(ValueError):
        assign_shards([{'key': 'known'}], {'foreign'})


def qa_tail_fixture(folder):
    from highlightjev.qv_tail_repair import annotation_grid

    cells = [{'start': 0, 'end': 2, 'score': .7, 'unknown_fraction': 0, 'failure_fraction': 0},
             {'start': 2, 'end': 3.2, 'score': -1, 'unknown_fraction': 1, 'failure_fraction': 0}]
    write_json(folder / 'dense.json', cells)
    write_json(folder / 'dense_annotation.json', annotation_grid(cells, 4, 3.2))
    write_json(folder / 'complete.json', {'files': {n: file_digest(folder / n)
        for n in ['dense.json', 'dense_annotation.json']}})
    return {'qa_source': str(folder), 'duration': 3.2, 'annotation_duration': 4}


def test_partial_qa_tail_uses_existing_export_without_altering_scores_or_unknowns(tmp_path):
    row = qa_tail_fixture(tmp_path)
    before = {p.name: file_digest(p) for p in tmp_path.iterdir()}
    assert load_qa_scores(row) == [.7, -1]
    assert {p.name: file_digest(p) for p in tmp_path.iterdir()} == before


def test_missing_tail_export_is_not_silently_filled_or_replaced(tmp_path):
    row = qa_tail_fixture(tmp_path)
    (tmp_path / 'dense_annotation.json').unlink()
    with pytest.raises(FileNotFoundError):
        load_qa_scores(row)


def test_changed_annotation_export_fails_its_original_prediction_receipt(tmp_path):
    row = qa_tail_fixture(tmp_path)
    cells = read(tmp_path / 'dense_annotation.json')
    cells[-1]['score'] = 5
    write_json(tmp_path / 'dense_annotation.json', cells)
    with pytest.raises(ValueError, match='baseline prediction changed'):
        load_qa_scores(row)


def test_annotation_export_cannot_change_scores_even_with_matching_file_hash(tmp_path):
    row = qa_tail_fixture(tmp_path)
    cells = read(tmp_path / 'dense_annotation.json')
    cells[-1]['score'] = 5
    write_json(tmp_path / 'dense_annotation.json', cells)
    receipt = read(tmp_path / 'complete.json')
    receipt['files']['dense_annotation.json'] = file_digest(tmp_path / 'dense_annotation.json')
    write_json(tmp_path / 'complete.json', receipt)
    with pytest.raises(ValueError, match='changes original scores'):
        load_qa_scores(row)


@pytest.mark.parametrize('module,total,reused', [
    ('highlightjev.tg_full', 1550, 20), ('highlightjev.tg_mr_full', 1888, 0)])
def test_supervisor_limits_only_owned_workers_and_never_restarts(tmp_path, monkeypatch, module, total, reused):
    import highlightjev.run as native
    import highlightjev.tg_full as runner

    spec = {'max_queue_seconds': 50, 'max_worker_seconds': 5, 'max_stall_seconds': 30,
            'min_free_disk_bytes': 1, 'model': 'unused', 'total_cases': total, 'reused_cases': reused}
    write_json(tmp_path / 'model_manifest.json', {})
    write_json(tmp_path / 'preparation.json', {})
    monkeypatch.setattr(runner, 'verify', lambda root: spec)
    monkeypatch.setattr(runner, 'verify_prior', lambda root: None)
    monkeypatch.setattr(native, 'gpu_status', lambda uuid: {'uuid': uuid})
    monkeypatch.setattr(runner.shutil, 'disk_usage', lambda root: SimpleNamespace(free=10**12))
    monkeypatch.setattr(runner.subprocess, 'check_output', lambda *a, **k: 'GPU-a\nGPU-b\nGPU-c\nGPU-d\n')
    evaluated, commands = [], []

    def evaluate(cmd, **kwargs):
        evaluated.append(cmd)
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(runner.subprocess, 'run', evaluate)
    clock, spawned, killed = [0.], [], []
    monkeypatch.setattr(runner.time, 'monotonic', lambda: clock[0])
    monkeypatch.setattr(runner.time, 'sleep', lambda seconds: clock.__setitem__(0, clock[0] + seconds))

    class Child:
        def __init__(self, pid):
            self.pid = pid

        def poll(self):
            return None

        def wait(self):
            return -9

    def spawn(*args, **kwargs):
        commands.append(args[0])
        child = Child(987650 + len(spawned))
        spawned.append(child)
        return child

    monkeypatch.setattr(runner.subprocess, 'Popen', spawn)
    monkeypatch.setattr(runner, 'process_identity', lambda pid: {
        'pid': pid, 'uid': 1000, 'start_ticks': pid * 10, 'boot_id': 'test-boot'})
    monkeypatch.setattr(runner.os, 'killpg', lambda pid, sig: killed.append((pid, sig)))
    runner.queue(tmp_path, module=module)
    assert len(spawned) == 4
    assert set(killed) == {(c.pid, signal.SIGKILL) for c in spawned}
    exits = read(tmp_path / 'all_workers_exited.json')
    assert exits['worker_starts'] == 4 and exits['retries'] == 0
    for receipt in exits['exits'].values():
        assert receipt['worker_identity']['start_ticks'] == receipt['worker_pid'] * 10
        assert receipt['worker_identity']['boot_id'] == 'test-boot'
    assert exits['stop_reason'] == 'worker_lifecycle_limit'
    assert all(e['gpu_seconds'] <= 5 for e in exits['exits'].values())
    assert all(cmd[2] == module for cmd in commands + evaluated)
    assert read(tmp_path / 'status.json')['total'] == total
    assert read(tmp_path / 'status.json')['reused'] == reused
    with pytest.raises(FileExistsError):
        runner.queue(tmp_path, module=module)
