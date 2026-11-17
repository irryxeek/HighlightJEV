"""CPU-only, post-hoc mean/max fusion audit of the fixed forty existing TG predictions."""

import argparse
import json
import os
import shutil
import subprocess
import time
from pathlib import Path

import numpy as np

from .campaign import read
from .contracts import DIMENSIONS, file_digest, write_json
from .evaluate_l1 import validate_dense
from .full_eval import paired_cluster_interval
from .tg_full import load_qa_scores as qv_qa_scores
from .tg_full import verify_prior
from .tg_mr_full import load_qa_scores as mr_qa_scores
from .tg_pilot import independent_probabilities, project_curve
from .tg_value_pilot import fuse_max, metric_runtime, verify

EXAMPLES = ('qv_3359', 'qv_5071', 'mrhisum_video_16773', 'mrhisum_video_6643')
ARMS = ('TG5_mean', 'TG5_max', 'TG_single', 'QA5')


def mean_fusion(curves):
    """Arithmetic probability mean, without logits, fitting, filtering or renormalization."""
    if set(curves) != set(DIMENSIONS):
        raise ValueError('Require all five fixed dimensions')
    n = len(curves[DIMENSIONS[0]])
    values = [independent_probabilities(curves[d], n) for d in DIMENSIONS]
    return [sum(x) / 5 for x in zip(*values, strict=True)]


def winner_contributions(curves, bounds, duration, step):
    """Decompose max BEFORE grid projection; split exact ties symmetrically."""
    fused = fuse_max(curves)
    cells = project_curve(fused, bounds, duration, step)
    contributions = {d: [] for d in DIMENSIONS}
    for cell in cells:
        weights = [max(0., min(cell['end'], b) - max(cell['start'], a)) for a, b in bounds]
        support = sum(weights)
        parts = dict.fromkeys(DIMENSIONS, 0.)
        for i, weight in enumerate(weights):
            tied = [d for d in DIMENSIONS if curves[d][i] == fused[i]]
            for d in tied:
                parts[d] += weight * fused[i] / len(tied) / support
        for d in DIMENSIONS:
            contributions[d].append(parts[d])
        if abs(sum(parts.values()) - cell['score']) > 1e-12:
            raise ValueError('Winner contribution does not reproduce native max projection')
    return contributions


def rank_ranges(values):
    x = np.asarray(values)
    return [[int(1 + np.sum(x > v)), int(np.sum(x >= v))] for v in x]


def native_shares(curves):
    values = np.asarray([curves[d] for d in DIMENSIONS])
    tied = values == values.max(axis=0)
    return dict(zip(DIMENSIONS, (tied / tied.sum(axis=0)).mean(axis=1).tolist(), strict=True))


def old_hashes(source):
    protected = dict(read(source / 'prior_predictions.json')['files'])
    for p in source.rglob('*'):
        if p.is_file() and '__pycache__' not in p.parts and p.suffix in ('.json', '.jsonl', '.py', '.md', '.log', '.csv'):
            protected[str(p)] = file_digest(p)
    return protected


def verify_reference_metrics(metrics, reference, aliases=None):
    """Compare max against this prompt condition, not a different prompt's saved max."""
    aliases = aliases or {}
    for arm, values in metrics.items():
        if arm == 'TG5_mean':
            continue
        original = reference.get(aliases.get(arm, arm))
        if (original is None or set(original) != set(values)
                or any(abs(v - original[m]) > 1e-8 for m, v in values.items())):
            raise ValueError('Old metrics no longer reproduced: ' + arm)


def run(source, out, protocol, *, verify_fn=None, source_arm_map=None):
    if os.environ.get('CUDA_VISIBLE_DEVICES') != '':
        raise RuntimeError('Explicit CPU-only environment required')
    start = time.monotonic()
    spec = (verify_fn or verify)(source)
    verify_prior(source)
    old, completion = read(source / 'results.json'), read(source / 'complete.json')
    if completion['status'] != 'complete' or completion['results_sha256'] != file_digest(source / 'results.json'):
        raise ValueError('Expected the completed fixed forty-case source')
    out.mkdir(parents=True, exist_ok=False)
    shutil.copy2(protocol, out / 'PROTOCOL.md')
    shutil.copy2(__file__, out / 'source_snapshot.py')
    before = old_hashes(source)
    write_json(out / 'input_freeze.json', {'old_files': before, 'source': str(source), 'cases': spec['cases'],
        'source_condition_version': spec['version'], 'source_metric_mapping': source_arm_map or {},
        'source_sha256': file_digest(__file__), 'new_model_calls': 0, 'gpu_allocations': 0})
    derived, native = {}, {}
    for row in spec['cases']:
        key = row['key']
        (out / 'cases' / key).mkdir(parents=True, exist_ok=False)
        prediction = read(source / 'cases' / key / 'prediction.json')
        for name, sha in read(source / 'cases' / key / 'complete.json')['files'].items():
            if file_digest(source / 'cases' / key / name) != sha:
                raise ValueError('Changed original prediction')
        curves, bounds = prediction['dimension_probabilities'], prediction['bounds']
        duration, step = row['annotation_duration'], row['grid_seconds']
        def export(v, bounds=bounds, duration=duration, step=step):
            return [c['score'] for c in project_curve(v, bounds, duration, step)]
        dense = {d: export(curves[d]) for d in DIMENSIONS}
        dense.update(TG5_max=export(fuse_max(curves)), TG5_mean=export(mean_fusion(curves)))
        if dense['TG5_max'] != validate_dense(read(source / 'cases' / key / 'dense.json'), duration, step):
            raise ValueError('Original max reconstruction mismatch')
        if not np.allclose(dense['TG5_mean'], np.mean([dense[d] for d in DIMENSIONS], axis=0), atol=1e-14, rtol=0):
            raise ValueError('Mean/projection linearity contract failed')
        dense['TG_single'] = validate_dense(read(Path(row['single_tg_source']) / 'dense.json'), duration, step)
        dense['QA5'] = qv_qa_scores(row) if row['dataset'] == 'qv' else mr_qa_scores(row)
        native[key], derived[key] = prediction, dense
        write_json(out / 'cases' / key / 'derived_curves.json', {'curves': dense,
            'mean_rule': 'mean of all5 native probabilities, then original projection',
            'new_model_prediction': False, 'labels_used_for_fusion': False})
    write_json(out / 'derived_freeze.json', {'files': {str(p.relative_to(out)): file_digest(p)
        for p in (out / 'cases').glob('*/derived_curves.json')}, 'labels_loaded_in_this_run': False,
        'post_hoc_exploratory_analysis': True, 'old_labels_previously_viewed': True})
    for path, sha in read(source / 'metric_sources.json').items():
        if file_digest(path) != sha:
            raise ValueError('Original metric implementation changed')
    binding, qv, helpers, h5py, _ = metric_runtime(source)
    for ds in ('qv', 'mr'):
        if file_digest(binding[ds + '_labels']) != binding[ds + '_labels_sha256']:
            raise ValueError('Changed original labels')
    qv_labels = {str(x['qid']): x for x in (json.loads(line) for line in Path(binding['qv_labels']).read_text().splitlines())}
    per_case, case_stats, audits, summary_masks = {}, {}, {}, {}
    with h5py.File(binding['mr_labels'], 'r') as h5:
        for row in spec['cases']:
            key, ds = row['key'], row['dataset']
            curves = derived[key]
            contribution = winner_contributions(native[key]['dimension_probabilities'], native[key]['bounds'],
                row['annotation_duration'], row['grid_seconds'])
            metrics, eval_curves, rank_curves = {}, {}, {}
            if ds == 'qv':
                annotation = qv_labels[str(row['qid'])]
                if annotation['vid'] != row['vid'] or annotation['query'] != row['query']:
                    raise ValueError('QV identity changed')
                gt = qv.mk_gt_scores(annotation)
                truth = gt >= 4
                for arm, scores in curves.items():
                    metrics[arm] = {'VeryGood_mAP': 100 * float(np.mean([
                        qv.compute_ap_from_tuple((0, j, truth[:, j], np.asarray(scores)))[2] for j in range(3)])),
                        'VeryGood_Hit1': 100 * float(truth[int(np.argmax(scores))].max())}
                eval_curves = rank_curves = curves
                binary, gt_scores, clip_step = truth.any(axis=1), gt.mean(axis=1), 2
                gt_details = gt.tolist()
            else:
                group = h5[row['vid']]
                gt, cps, gt_summary = (np.asarray(group[k][:]) for k in ('gtscore', 'change_points', 'gt_summary'))
                summary_masks[key] = {}
                for arm, scores in curves.items():
                    hd = helpers['hd_metrics'](scores, gt)
                    sm = helpers['summary_metric'](scores, cps, gt_summary)
                    metrics[arm] = {'mAP50': hd['AP50'], 'mAP15': hd['AP15'], 'F1': sm['F1']}
                    eval_curves[arm], rank_curves[arm] = hd['pred_5s_scores'], hd['official_normalized_scores']
                    if arm in ARMS:
                        summary_masks[key][arm] = sm
                binary, gt_scores, clip_step = np.asarray(hd['gt_binary']['50'], dtype=bool), hd['gt_5s_scores'], 5
                gt_details = hd['gt_binary']
                contribution = {d: helpers['generate_mrhisum_seg_scores'](
                    helpers['torch'].tensor(v, dtype=helpers['torch'].float32), uniform_clip=5).tolist()
                    for d, v in contribution.items()}
            verify_reference_metrics(metrics, old['per_case'][key], source_arm_map)
            stats = {}
            shares = native_shares(native[key]['dimension_probabilities'])
            for d in DIMENSIONS:
                values = np.asarray(eval_curves[d])
                stats[d] = {'mean': float(values.mean()), 'median': float(np.median(values)),
                    'p95': float(np.quantile(values, .95)), 'std': float(values.std()),
                    'fraction_ge_05': float(np.mean(values >= .5)), 'native_max_share': shares[d],
                    'highlight_positive_mean': float(values[binary].mean()) if binary.any() else None,
                    'highlight_negative_mean': float(values[~binary].mean()) if (~binary).any() else None}
            ranks = {a: rank_ranges(v) for a, v in rank_curves.items()}
            cells = []
            for i in range(len(binary)):
                parts = {d: contribution[d][i] for d in DIMENSIONS}
                if abs(sum(parts.values()) - eval_curves['TG5_max'][i]) > 2e-7:
                    raise ValueError('Exported max contribution reconstruction differs')
                cells.append({'index': i, 'interval': [i * clip_step, min((i + 1) * clip_step, row['annotation_duration'])],
                    'gt_score': float(gt_scores[i]), 'positive_for_diagnostic': bool(binary[i]),
                    'scores': {a: v[i] for a, v in eval_curves.items()},
                    'rank_ranges': {a: v[i] for a, v in ranks.items()}, 'max_contributions': parts,
                    'dominant_dimension': max(parts, key=parts.get)})
            chosen = {}
            for arm in ('TG5_max', 'TG5_mean', 'TG_single'):
                idx = int(np.argmax(rank_curves[arm]))
                chosen.setdefault(idx, []).append('top1_' + arm)
            idx = int(np.argmax(gt_scores))
            chosen.setdefault(idx, []).append('highest_GT_first_tie')
            audits[key] = {'key': key, 'query': row['query'], 'dataset': ds, 'clip_step': clip_step,
                'metric': metrics, 'statistics': stats, 'cells': cells,
                'gt_details': gt_details, 'inspection_cells': [{'index': k, 'reasons': v} for k, v in chosen.items()],
                'positive_definition': 'any annotator VeryGood' if ds == 'qv' else 'native top50percent five-second bins',
                'not_value_dimension_ground_truth': True}
            write_json(out / 'cases' / key / 'audit.json', audits[key])
            per_case[key], case_stats[key] = metrics, stats
    aggregate, paired, distributions = {}, {}, {}
    for ds in ('qv', 'mrhisum'):
        rows = [r for r in spec['cases'] if r['dataset'] == ds]
        names = list(per_case[rows[0]['key']]['TG5_mean'])
        aggregate[ds] = {a: {m: float(np.mean([per_case[r['key']][a][m] for r in rows]))
            for m in names} for a in ARMS + DIMENSIONS}
        paired[ds] = {a: {m: paired_cluster_interval([per_case[r['key']]['TG5_mean'][m]
            - per_case[r['key']][a][m] for r in rows], [r['source_video'] for r in rows])
            for m in names} for a in ('TG5_max', 'TG_single', 'QA5')}
        distributions[ds] = {d: {k: float(np.mean([case_stats[r['key']][d][k] for r in rows
            if case_stats[r['key']][d][k] is not None])) for k in case_stats[rows[0]['key']][d]} for d in DIMENSIONS}
    elapsed = time.monotonic() - start
    if helpers['torch'].cuda.is_initialized():
        raise RuntimeError('CPU audit unexpectedly initialized CUDA')
    for path, sha in before.items():
        if file_digest(path) != sha:
            raise ValueError('Old file modified during CPU analysis: ' + path)
    result = {'status': 'complete', 'source_run': str(source), 'n_cases': 40,
        'source_condition_version': spec['version'], 'source_metric_mapping': source_arm_map or {},
        'datasets': {'qv': {'queries': 20, 'source_videos': 6}, 'mrhisum': {'videos': 20}},
        'summary': aggregate, 'paired_mean_minus': paired, 'per_case': per_case,
        'macro_case_dimension_statistics': distributions, 'case_statistics': case_stats,
        'examples_fixed_from_previous_report': list(EXAMPLES), 'summary_masks': summary_masks,
        'cpu_elapsed_seconds': elapsed, 'new_model_calls': 0, 'new_model_tokens': 0, 'gpu_seconds': 0,
        'worker_starts': 0, 'cuda_initialized': False, 'old_files_unchanged': len(before),
        'limits': ['Post-hoc exploratory fusion comparison, not an independent new model test',
            'No dimension-specific ground truth; downstream highlight labels do not identify probability calibration',
            'Only raw arithmetic mean tested; no label-fitted weights or normalization',
            'QV queries from six sources; bootstrap is exploratory']}
    write_json(out / 'results.json', result)
    write_json(out / 'complete.json', {'status': 'complete', 'results_sha256': file_digest(out / 'results.json'),
        'source_prediction_sha256': file_digest(source / 'results.json'), 'cpu_elapsed_seconds': elapsed,
        'old_files_unchanged': len(before), 'new_model_calls': 0, 'gpu_seconds': 0,
        'old_ledgers_sha256': {str(p): file_digest(p) for p in source.glob('shard_*/requests.jsonl')},
        'processes': subprocess.check_output(['ps', '-eo', 'pid,comm'], text=True)})
    print(json.dumps({'summary': {d: {a: v for a, v in arms.items() if a in ARMS}
        for d, arms in aggregate.items()}, 'cpu_seconds': elapsed, 'new_model_calls': 0}, ensure_ascii=False))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--protocol', type=Path, required=True)
    args = parser.parse_args()
    run(args.source, args.out, args.protocol)
