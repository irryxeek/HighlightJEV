"""Final archive receipt must succeed after the files have been exported."""

import importlib.util
import json
from pathlib import Path

from highlightjev.contracts import file_digest, write_json


def test_archive_prints_integer_size_and_returns_after_writing_report(tmp_path, capsys):
    source = Path(__file__).parents[1] / 'scripts/archive_highlightjev_tg_m2m4_full.py'
    spec = importlib.util.spec_from_file_location('archive_m2m4', source)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    root, project = tmp_path / 'run', tmp_path / 'project'
    root.mkdir()
    metrics = {a: {'VeryGood_mAP': 10., 'VeryGood_Hit1': 20.}
        for a in ('TG_single', 'TG5_M2M4_max', 'TG5_M2M4_mean')}
    group = {'metrics': metrics, 'paired': {}}
    write_json(root / 'results.json', {'completed': 1550, 'new_completed': 1530,
        'summary': group, 'old20': group, 'new1530': group, 'new_costs': []})
    write_json(root / 'complete.json', {'results_sha256': file_digest(root / 'results.json'), 'old_files_unchanged': 0})
    write_json(root / 'all_workers_exited.json', {'exits': {}, 'worker_starts': 4, 'gpu_seconds': 0.})
    for name in ('scope.json', 'cpu_contracts.json', 'cpu_review.json', 'preflight.json', 'preparation.json',
                 'prediction_freeze.json', 'per_case.csv', 'status.json', 'PROTOCOL.md', 'REPORT.md'):
        (root / name).write_text('{}\n')
    before = {p.name: file_digest(p) for p in root.iterdir()}
    module.archive(root, project)
    response = json.loads(capsys.readouterr().out)
    assert isinstance(response['archive_bytes'], int) and response['archive_bytes'] > 0
    assert Path(response['report']).exists()
    manifest = json.loads((Path(response['artifacts']) / 'manifest.json').read_text())
    assert manifest['all_members_verified'] and manifest['new_inference_during_archival'] == 0
    assert {p.name: file_digest(p) for p in root.iterdir()} == before
