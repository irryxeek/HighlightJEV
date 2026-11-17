"""Post-exit CPU audit and fixed-case follow-up; never invokes a model or changes predictions."""

import argparse
import csv
import json
import os
import subprocess
from pathlib import Path

import numpy as np

from highlightjev.campaign import read
from highlightjev.contracts import DIMENSIONS, file_digest, write_json
from highlightjev.tg_full import verify_prior
from highlightjev.tg_fusion_analysis import rank_ranges, winner_contributions
from highlightjev.tg_m2m4_pilot import verify
from highlightjev.tg_pilot import project_curve
from highlightjev.tg_value_pilot import metric_runtime

ANCHORS = {'qv_3359': [26, 64], 'qv_5071': [116, 124],
    'mrhisum_video_16773': [60, 100, 210], 'mrhisum_video_6643': [25, 75]}


def main(root):
    if os.environ.get('CUDA_VISIBLE_DEVICES') != '':
        raise RuntimeError('CPU only')
    spec, complete, result = verify(root), read(root / 'complete.json'), read(root / 'results.json')
    assert complete['status'] == 'complete' and complete['completed'] == 40
    assert complete['results_sha256'] == file_digest(root / 'results.json')
    assert not any(Path(f"/proc/{e['worker_pid']}").exists()
        for e in result['worker_lifecycle']['exits'].values())
    verify_prior(root)
    for path, sha in read(root / 'prediction_freeze.json')['files'].items():
        assert file_digest(path) == sha
    ledgers = []
    for index in range(2):
        folder = root / f'shard_{index}'
        records = [json.loads(line) for line in (folder / 'requests.jsonl').read_text().splitlines()]
        started, ended = {}, {}
        for event in records:
            target = started if event['status'] == 'started' else ended
            assert event['attempt'] not in target
            target[event['attempt']] = event
        assert set(started) == set(ended) and len(started) == 300
        assert all(e['status'] == 'complete' for e in ended.values())
        receipt = read(folder / 'complete.json')
        assert receipt['ledger_sha256'] == file_digest(folder / 'requests.jsonl')
        assert receipt['logical_input_tokens'] == sum(e['input_tokens'] for e in started.values())
        ledgers.append({'shard': index, 'attempts': len(started), 'successes': len(ended),
            'formal': sum(e['phase'] == 'pipeline' for e in ended.values()),
            'tokens': receipt['logical_input_tokens'], 'peak_allocated_bytes': receipt['peak_allocated_bytes']})
    checks = [read(p) for p in (root / 'cases').glob('*/cache_validation.json')]
    assert len(checks) == 40 and all(c['cached_gate_passed'] for c in checks)
    binding, qv, helpers, h5py, _ = metric_runtime(root)
    for ds in ('qv', 'mr'):
        assert file_digest(binding[ds + '_labels']) == binding[ds + '_labels_sha256']
    labels = {str(x['qid']): x for x in (json.loads(line)
        for line in Path(binding['qv_labels']).read_text().splitlines())}
    cases = {}
    with h5py.File(binding['mr_labels'], 'r') as truth:
        for row in spec['cases']:
            key = row['key']
            if key not in ANCHORS:
                continue
            case = {'metrics': result['per_case'][key], 'intervals': {},
                'selection': 'Predeclared four examples and original visual-review anchor intervals'}
            for arm, folder in [('M2M4', root / 'cases' / key), ('original', Path(row['value_tg_source']))]:
                pred, cells = read(folder / 'prediction.json'), read(folder / 'dense.json')
                values = [x['score'] for x in cells]
                parts = winner_contributions(pred['dimension_probabilities'], pred['bounds'],
                    row['annotation_duration'], row['grid_seconds'])
                dims = {d: [x['score'] for x in project_curve(pred['dimension_probabilities'][d],
                    pred['bounds'], row['annotation_duration'], row['grid_seconds'])] for d in DIMENSIONS}
                if row['dataset'] == 'qv':
                    raw, ranked, step = values, values, 2
                    gt = qv.mk_gt_scores(labels[str(row['qid'])])
                    target = (gt >= 4).max(axis=1).tolist()
                else:
                    hd = helpers['hd_metrics'](values, truth[row['vid']]['gtscore'][:])
                    raw, ranked, step = hd['pred_5s_scores'], hd['official_normalized_scores'], 5
                    target, gt = hd['gt_binary']['50'], hd['gt_5s_scores']
                    for mapping in (parts, dims):
                        for d in DIMENSIONS:
                            mapping[d] = helpers['generate_mrhisum_seg_scores'](
                                helpers['torch'].tensor(mapping[d], dtype=helpers['torch'].float32),
                                uniform_clip=5).tolist()
                ranks = rank_ranges(ranked)
                for start in ANCHORS[key]:
                    i = start // step
                    case['intervals'].setdefault(str(start), {})[arm] = {'start': start, 'end': start + step,
                        'raw_fused_probability': float(raw[i]), 'official_score_rank_range': ranks[i],
                        'positive': bool(target[i]), 'gt_score': np.asarray(gt[i]).tolist(),
                        'dimension_mean_probabilities': {d: float(dims[d][i]) for d in DIMENSIONS},
                        'native_max_contributions': {d: float(parts[d][i]) for d in DIMENSIONS}}
            cases[key] = case
        # Report every video's F1 contribution; do not drop a favorable/unfavorable subset.
        f1 = []
        for row in spec['cases']:
            if row['dataset'] != 'mrhisum':
                continue
            m = result['per_case'][row['key']]
            change = m['TG5_M2M4_max']['F1'] - m['TG5_original_max']['F1']
            f1.append({'key': row['key'], 'delta_pp': change, 'contribution_to_full20_mean_pp': change / 20})
        largest = max(f1, key=lambda x: x['delta_pp'])
        row = next(r for r in spec['cases'] if r['key'] == largest['key'])
        g = truth[row['vid']]
        selected = {}
        for arm, folder in [('M2M4', root / 'cases' / row['key']), ('original', Path(row['value_tg_source']))]:
            scores = [x['score'] for x in read(folder / 'dense.json')]
            selected[arm] = helpers['summary_metric'](scores, g['change_points'][:], g['gt_summary'][:])
    audit = {'new_experiment_calls_in_this_CPU_audit': 0, 'source_sha256': file_digest(__file__),
        'frozen_results_sha256': file_digest(root / 'results.json'),
        'old_files_unchanged': len(read(root / 'prior_predictions.json')['files']), 'ledger_audit': ledgers,
        'cache': {'cases': len(checks), 'passed': 40,
            'max_repeat_error': max(max(c['repeat_max_abs_error'].values()) for c in checks),
            'max_fresh_difference': max(max(c['fresh_max_abs_error'].values()) for c in checks)},
        'workers_exited': True,
        'current_gpu_processes': subprocess.check_output(['nvidia-smi', '--query-compute-apps=pid,gpu_uuid',
            '--format=csv,noheader'], text=True),
        'fixed_case_followup': cases, 'all20_F1_contributions': f1,
        'largest_F1_contributor': largest | {'posthoc_descriptive_only': True, 'selection_outputs': selected},
        'CPU_cuda_initialized': helpers['torch'].cuda.is_initialized()}
    assert not audit['CPU_cuda_initialized']
    write_json(root / 'postrun_cpu_audit.json', audit)
    with (root / 'per_case.csv').open('w') as stream:
        writer = csv.writer(stream)
        writer.writerow(['key', 'dataset', 'source_video', 'method', 'metric', 'value_percent'])
        for row in spec['cases']:
            for arm, metrics in result['per_case'][row['key']].items():
                for metric, value in metrics.items():
                    writer.writerow([row['key'], row['dataset'], row['source_video'], arm, metric, value])
    print(json.dumps({'old_files_unchanged': audit['old_files_unchanged'], 'cache': audit['cache'],
        'requests': sum(x['attempts'] for x in ledgers), 'largest_F1_contributor': largest,
        'fixed_cases': {k: v['intervals'] for k, v in cases.items()}}, ensure_ascii=False))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    main(parser.parse_args().root)
