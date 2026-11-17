"""CPU-only query-probability products on the frozen full-QV M2/M4 outputs."""

import argparse
import csv
import json
import os
import shutil
import sys
import time
from collections import Counter
from pathlib import Path

import numpy as np

from .campaign import read
from .contracts import file_digest, write_json
from .full_eval import paired_cluster_interval
from .tg_fusion_analysis import mean_fusion
from .tg_pilot import independent_probabilities, project_curve
from .tg_value_pilot import fuse_max

BASES = ('TG_single', 'TG5_M2M4_max', 'TG5_M2M4_mean')
NEW = ('TG5_M2M4_query_max', 'TG5_M2M4_query_mean')
ARMS = BASES + NEW
PAIRS = tuple((a, b) for a in NEW for b in BASES) + ((NEW[1], NEW[0]),)
EXAMPLES = {'qv_3359': [13, 32, 35], 'qv_5071': [59, 62, 63], 'qv_9061': [20, 64],
    'qv_2791': [49, 50], 'qv_6358': [26, 37]}
INPUT_FIELDS = ('video_sha256', 'frames', 'fps', 'requested_fps', 'sampling_mode', 'grid_thw',
    'tokens', 'score_times', 'score_bounds', 'sampled_duration', 'target_duration', 'requested_times',
    'decoded_pts', 'raw_rgb_sha256', 'pixels_sha256', 'resolution', 'model_manifest_sha256')


def gate_native(query_probabilities, dimension_probabilities):
    """No threshold, fitting or renormalization; multiply before temporal projection."""
    maximum, mean = fuse_max(dimension_probabilities), mean_fusion(dimension_probabilities)
    q = independent_probabilities(query_probabilities, len(maximum))
    return {NEW[0]: [a * b for a, b in zip(q, maximum, strict=True)],
        NEW[1]: [a * b for a, b in zip(q, mean, strict=True)]}


def assert_alignment(row, single, five, first_input, second_input):
    if single['key'] != row['key'] or five['key'] != row['key']:
        raise ValueError('Different query identity')
    if single['question']['query'] != row['query'] or single['question']['task'] != 'grounding':
        raise ValueError('Gate must be the original query TG probabilities')
    if (single['times'] != five['times'] or single['bounds'] != five['bounds']
            or first_input['score_times'] != five['times'] or first_input['score_bounds'] != five['bounds']):
        raise ValueError('Native time units are not exactly aligned')
    if any(first_input[k] != second_input[k] for k in INPUT_FIELDS):
        raise ValueError('Input RGB/PTS/model/sampling differs')


def metrics(scores, truth, official):
    x = np.asarray(scores)
    if x.shape != (len(truth),) or not np.isfinite(x).all():
        raise ValueError('Incomplete or nonfinite evaluation grid')
    return {'VeryGood_mAP': 100 * float(np.mean([
        official.compute_ap_from_tuple((0, j, truth[:, j], x))[2] for j in range(3)])),
        'VeryGood_Hit1': 100 * float(truth[int(np.argmax(x))].max())}


def summarize(per_case, rows, with_intervals):
    if not rows or any(r['key'] not in per_case for r in rows):
        raise ValueError('No silent case removal')
    summary = {a: {m: float(np.mean([per_case[r['key']][a][m] for r in rows]))
        for m in ('VeryGood_mAP', 'VeryGood_Hit1')} for a in ARMS}
    paired = {a + '_minus_' + b: {m: paired_cluster_interval([
        per_case[r['key']][a][m] - per_case[r['key']][b][m] for r in rows],
        [r['source_video'] for r in rows]) for m in ('VeryGood_mAP', 'VeryGood_Hit1')}
        for a, b in PAIRS} if with_intervals else {}
    return {'n': len(rows), 'source_videos': len({r['source_video'] for r in rows}),
        'metrics': summary, 'paired': paired}


def run(source, output, protocol):
    if os.environ.get('CUDA_VISIBLE_DEVICES') != '':
        raise RuntimeError('Explicit CPU-only environment required')
    started = time.monotonic()
    scope, complete = read(source / 'scope.json'), read(source / 'complete.json')
    rows = scope['cases']
    if (complete['status'] != 'complete' or complete['completed'] != 1550 or len(rows) != 1550
            or len({r['key'] for r in rows}) != 1550 or len({r['source_video'] for r in rows}) != 474):
        raise ValueError('Require the complete original QV1550 manifest')
    if file_digest(source / 'results.json') != complete['results_sha256']:
        raise ValueError('Source results changed')
    output.mkdir(parents=True, exist_ok=False)
    shutil.copy2(protocol, output / 'PROTOCOL.md')
    shutil.copy2(__file__, output / 'source_snapshot.py')
    frozen = dict(read(source / 'prediction_freeze.json')['files'])
    ledger_hashes = {}
    for shard in range(4):
        p = source / f'shard_{shard}/requests.jsonl'
        ledger_hashes[str(p)] = read(p.parent / 'complete.json')['ledger_sha256']
    frozen.update(ledger_hashes)
    for name in ('scope.json', 'results.json', 'complete.json', 'publication_complete.json',
            'prediction_freeze.json', 'evaluation_binding.json', 'metric_sources.json'):
        frozen[str(source / name)] = file_digest(source / name)
    for row in rows:
        single_folder = Path(row['single_tg_source'])
        receipt = read(single_folder / 'complete.json')
        if receipt['status'] != 'complete' or receipt['key'] != row['key']:
            raise ValueError('Missing completed single-query control')
        frozen[str(single_folder / 'complete.json')] = file_digest(single_folder / 'complete.json')
        for name, sha in receipt['files'].items():
            frozen[str(single_folder / name)] = sha
        for p in (single_folder.parent.parent / 'inputs' / row['key'] / 'input.json',
                source / 'inputs' / row['key'] / 'input.json'):
            frozen[str(p)] = file_digest(p)
    source_files = {str(p): file_digest(p) for p in (
        Path(__file__), Path(__file__).with_name('tg_pilot.py'),
        Path(__file__).with_name('tg_value_pilot.py'), Path(__file__).with_name('tg_fusion_analysis.py'),
        Path(__file__).with_name('full_eval.py'), Path(__file__).with_name('contracts.py'), protocol)}
    for path, sha in frozen.items():
        if file_digest(path) != sha:
            raise ValueError('Original prediction/input/ledger changed: ' + path)
    write_json(output / 'scope.json', {'source': str(source), 'source_results_sha256': complete['results_sha256'],
        'cases': rows, 'arms': ARMS, 'pairs': PAIRS, 'fixed_examples': EXAMPLES,
        'rule': 'native p_original_query * max(all5), and native p_original_query * arithmetic_mean(all5); then original overlap-weighted 2s projection',
        'fusion_parameters_fitted': False, 'thresholds': None, 'renormalization': False,
        'label_policy': 'Freeze every derived curve before opening annotations or per-case metrics in this process; dataset previously viewed',
        'execution_authorized': True, 'authorization_scope': 'CPU existing-output evaluation only',
        'new_model_calls': 0, 'new_model_tokens': 0, 'gpu_allocations': 0, 'gpu_seconds': 0,
        'experiment_worker_starts': 0, 'source_files_sha256': source_files})
    write_json(output / 'input_freeze.json', {'files': frozen, 'n_queries': 1550, 'source_files': source_files})
    derived, alignments = {}, {}
    for row in rows:
        key = row['key']
        single_folder = Path(row['single_tg_source'])
        single = read(single_folder / 'prediction.json')
        five = read(source / 'cases' / key / 'prediction.json')
        first = read(single_folder.parent.parent / 'inputs' / key / 'input.json')
        second = read(source / 'inputs' / key / 'input.json')
        assert_alignment(row, single, five, first, second)
        native = gate_native(single['probabilities'], five['dimension_probabilities'])

        def project(values, bounds=five['bounds'], duration=row['annotation_duration']):
            return [c['score'] for c in project_curve(values, bounds, duration, 2)]

        bases = {BASES[0]: project(single['probabilities']),
            BASES[1]: project(fuse_max(five['dimension_probabilities'])),
            BASES[2]: project(mean_fusion(five['dimension_probabilities']))}
        if bases != read(source / 'evaluation' / key / 'curves.json')['curves']:
            raise ValueError('Frozen control curves do not reconstruct exactly')
        curves = bases | {a: project(values) for a, values in native.items()}
        if any(any(v > q + 1e-14 or v > b + 1e-14 for v, q, b in
                zip(curves[a], bases[BASES[0]], bases[base], strict=True))
                for a, base in zip(NEW, BASES[1:], strict=True)):
            raise ValueError('Gate cannot increase either component score')
        derived[key] = {'curves': curves, 'native_products': native, 'new_model_prediction': False}
        alignments[key] = {'native_cells': len(single['probabilities']), 'grid_cells': len(bases[BASES[0]]),
            'identical_native_times_bounds': True, 'identical_input_fields': list(INPUT_FIELDS),
            'raw_rgb_sha256': first['raw_rgb_sha256'], 'pixels_sha256': first['pixels_sha256']}
    write_json(output / 'derived_predictions.json', derived)
    write_json(output / 'input_alignment.json', alignments)
    write_json(output / 'derived_freeze.json', {'n_cases': len(derived), 'failed_or_unattempted': [],
        'files': {name: file_digest(output / name) for name in ('derived_predictions.json', 'input_alignment.json')},
        'labels_loaded_in_this_process': False, 'prior_labels_previously_viewed': True,
        'posthoc_exploratory_evaluation': True, 'new_model_predictions': 0})
    print(json.dumps({'stage': 'all_derived_curves_frozen', 'cases': len(derived), 'labels_read': False}), flush=True)

    binding = read(source / 'evaluation_binding.json')
    for path, sha in read(source / 'metric_sources.json').items():
        if file_digest(path) != sha:
            raise ValueError('Original evaluator changed')
    if file_digest(binding['qv_labels']) != binding['qv_labels_sha256']:
        raise ValueError('Original annotations changed')
    sys.path.insert(0, binding['qv_official_source'])
    from standalone_eval import eval as official

    labels = {str(x['qid']): x for x in (json.loads(line) for line in Path(binding['qv_labels']).read_text().splitlines())}
    reference = read(source / 'results.json')
    per_case, top, examples = {}, {}, {}
    for row in rows:
        key, label = row['key'], labels[str(row['qid'])]
        if label['vid'] != row['vid'] or label['query'] != row['query'] or label['duration'] != row['annotation_duration']:
            raise ValueError('Annotation identity mismatch')
        gt, curves = official.mk_gt_scores(label), derived[key]['curves']
        truth = gt >= 4
        per_case[key] = {a: metrics(curves[a], truth, official) for a in ARMS}
        if any(abs(per_case[key][a][m] - reference['per_case'][key][a][m]) > 1e-8
                for a in BASES for m in per_case[key][a]):
            raise ValueError('Original per-case metrics changed')
        top[key] = {}

        def profile(index, row=row, gt=gt, truth=truth, label=label, curves=curves):
            return {'index': index, 'interval': [2 * index, min(2 * index + 2, row['annotation_duration'])],
                'gt_saliency': gt[index].tolist(), 'any_annotator_VeryGood': bool(truth[index].any()),
                'center_in_GT_moment': any(a <= 2 * index + 1 < b for a, b in label['relevant_windows']),
                'scores': {a: curves[a][index] for a in ARMS},
                'rank_ranges': {a: [1 + sum(v > curves[a][index] for v in curves[a]),
                    sum(v >= curves[a][index] for v in curves[a])] for a in ARMS}}

        for arm in ARMS:
            top[key][arm] = profile(int(np.argmax(curves[arm])))
        if key in EXAMPLES:
            indices = sorted(set(EXAMPLES[key]) | {v['index'] for v in top[key].values()})
            examples[key] = {'query': row['query'], 'GT_moments': label['relevant_windows'],
                'metrics': per_case[key], 'cells': [profile(i) for i in indices],
                'selection': 'All five examples fixed from previous diagnosis; not selected using new gating scores'}
    summary = summarize(per_case, rows, True)
    scope_counts = {a: dict(Counter('outside_GT_moment' if not t[a]['center_in_GT_moment'] else
        'inside_and_VeryGood' if t[a]['any_annotator_VeryGood'] else 'inside_below_VeryGood'
        for t in top.values())) for a in ARMS}
    for path, sha in frozen.items():
        if file_digest(path) != sha:
            raise ValueError('Original file changed during CPU analysis: ' + path)
    for path, sha in source_files.items():
        if file_digest(path) != sha:
            raise ValueError('Source changed during CPU analysis')
    if 'torch' in sys.modules and sys.modules['torch'].cuda.is_initialized():
        raise RuntimeError('CPU analysis unexpectedly initialized CUDA')
    result = {'status': 'complete', 'n': 1550, 'source_videos': 474, 'summary': summary,
        'old20': summarize(per_case, [r for r in rows if r['reuse_tg']], False),
        'new1530': summarize(per_case, [r for r in rows if not r['reuse_tg']], False),
        'per_case': per_case, 'top1': top, 'top1_annotation_scope': scope_counts, 'fixed_examples': examples,
        'failures_or_unattempted': [], 'source_results_sha256': complete['results_sha256'],
        'old_files_unchanged': len(frozen), 'ledger_hashes': ledger_hashes,
        'new_model_calls': 0, 'new_model_tokens': 0, 'gpu_seconds': 0, 'gpu_allocations': 0,
        'experiment_worker_starts': 0, 'cuda_initialized': False, 'cpu_elapsed_seconds': time.monotonic() - started,
        'limits': ['Exploratory analysis of previously viewed validation data, not an independent holdout',
            'Products of correlated query-match outputs are ranking heuristics, not calibrated joint probabilities',
            'No threshold search, dimension selection, exponent, normalization or fitted weights',
            'Seven paired contrasts are all reported; their intervals are not multiplicity-adjusted',
            'Outside annotated moments does not establish visual semantic irrelevance',
            'Old20 and new1530 can share source videos; neither is an independent test set']}
    write_json(output / 'results.json', result)
    with (output / 'per_case.csv').open('w') as stream:
        writer = csv.writer(stream)
        writer.writerow(['key', 'source_video', 'reused20', 'arm', 'VeryGood_mAP', 'VeryGood_Hit1'])
        for row in rows:
            for a in ARMS:
                writer.writerow([row['key'], row['source_video'], row['reuse_tg'], a,
                    per_case[row['key']][a]['VeryGood_mAP'], per_case[row['key']][a]['VeryGood_Hit1']])
    write_json(output / 'complete.json', {'status': 'complete', 'completed': 1550,
        'results_sha256': file_digest(output / 'results.json'), 'old_files_unchanged': len(frozen),
        'new_model_calls': 0, 'new_model_tokens': 0, 'gpu_allocations': 0, 'gpu_seconds': 0,
        'experiment_worker_starts': 0, 'ledger_hashes': ledger_hashes,
        'cpu_elapsed_seconds': result['cpu_elapsed_seconds']})
    print(json.dumps({'status': 'complete', 'summary': summary, 'cpu_seconds': result['cpu_elapsed_seconds'],
        'new_model_calls': 0}, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--protocol', type=Path, required=True)
    args = parser.parse_args()
    try:
        run(args.source, args.output, args.protocol)
    except Exception as error:
        if args.output.exists() and not (args.output / 'complete.json').exists():
            write_json(args.output / 'failure.json', {'error_type': type(error).__name__, 'error': str(error),
                'full_denominator': 1550, 'partial_scores_are_not_valid_results': True, 'new_model_calls': 0,
                'gpu_seconds': 0, 'no_retry_or_new_inference': True})
        raise
