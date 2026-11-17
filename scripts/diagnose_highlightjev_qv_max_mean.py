"""CPU-only full-QV diagnosis of frozen M2/M4 max versus mean outputs."""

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

from highlightjev.campaign import read
from highlightjev.contracts import DIMENSIONS, file_digest, write_json
from highlightjev.full_eval import paired_cluster_interval
from highlightjev.tg_fusion_analysis import mean_fusion, native_shares, rank_ranges, winner_contributions
from highlightjev.tg_pilot import project_curve
from highlightjev.tg_value_pilot import fuse_max

ARMS = ('TG_single', 'TG5_M2M4_max', 'TG5_M2M4_mean')


def project(values, pred, row):
    return [x['score'] for x in project_curve(values, pred['bounds'], row['annotation_duration'], 2)]


def average(values):
    valid = [x for x in values if x is not None]
    return float(np.mean(valid)) if valid else None


def hd_metrics(scores, truth, official):
    scores = np.asarray(scores)
    if scores.shape != (len(truth),) or not np.isfinite(scores).all():
        raise ValueError('Incomplete/nonfinite diagnostic score grid')
    return {'VeryGood_mAP': 100 * float(np.mean([
        official.compute_ap_from_tuple((0, j, truth[:, j], scores))[2] for j in range(3)])),
        'VeryGood_Hit1': 100 * float(truth[int(np.argmax(scores))].max())}


def cell_profile(index, row, label, gt, dense, dims, contribution, ranks):
    center = 2 * index + 1
    return {'index': index, 'interval': [2 * index, min(2 * index + 2, row['annotation_duration'])],
        'gt_saliency': gt[index].tolist(), 'any_annotator_VeryGood': bool((gt[index] >= 4).any()),
        'annotated_relevant_clip': index in label['relevant_clip_ids'],
        'center_in_GT_moment': any(a <= center < b for a, b in label['relevant_windows']),
        'scores': {a: float(dense[a][index]) for a in ARMS},
        'dimensions': {d: float(dims[d][index]) for d in DIMENSIONS},
        'native_max_contribution': {d: float(contribution[d][index]) for d in DIMENSIONS},
        'dominant_max_contributor': max(DIMENSIONS, key=lambda d: contribution[d][index]),
        'dimensions_ge_05': sum(dims[d][index] >= .5 for d in DIMENSIONS),
        'max_minus_mean': float(dense[ARMS[1]][index] - dense[ARMS[2]][index]),
        'native_switch_bonus': float(dense[ARMS[1]][index] - max(dims[d][index] for d in DIMENSIONS)),
        'ranks': {a: ranks[a][index] for a in ARMS}}


def select_examples(cases):
    fixed = ['qv_3359', 'qv_5071']
    improves = sorted((k for k, c in cases.items() if c['hit1_change'] == 'mean_repairs'),
        key=lambda k: (-cases[k]['delta_mAP'], k))
    worsens = sorted((k for k, c in cases.items() if c['hit1_change'] == 'mean_harms'),
        key=lambda k: (cases[k]['delta_mAP'], k))
    chosen = [{'key': k, 'selection': 'Previous fixed QV pilot failure; no new favorable selection'} for k in fixed]
    if improves:
        chosen.append({'key': improves[0], 'selection': 'Largest mAP improvement among Hit1 repairs; posthoc extreme illustration'})
        middle = improves[len(improves) // 2]
        chosen.append({'key': middle, 'selection': 'Middle mAP change among Hit1 repairs sorted by delta; posthoc illustration'})
    if worsens:
        chosen.append({'key': worsens[0], 'selection': 'Largest mAP decline among Hit1 regressions; posthoc counterexample'})
    return chosen


def main(source, output):
    if os.environ.get('CUDA_VISIBLE_DEVICES') != '':
        raise RuntimeError('Explicit CPU-only environment required')
    started = time.monotonic()
    spec, results, complete = (read(source / name) for name in ('scope.json', 'results.json', 'complete.json'))
    if complete['status'] != 'complete' or complete['completed'] != 1550:
        raise ValueError('Require the complete frozen full-QV experiment')
    if file_digest(source / 'results.json') != complete['results_sha256']:
        raise ValueError('Frozen results changed')
    output.mkdir(parents=True, exist_ok=False)
    shutil.copy2(__file__, output / 'source_snapshot.py')
    ledger_hashes = {str(source / f"shard_{c['shard']}/requests.jsonl"): c['ledger_sha256'] for c in results['new_costs']}
    frozen = dict(read(source / 'prediction_freeze.json')['files']) | ledger_hashes
    for name in ('scope.json', 'results.json', 'complete.json', 'preparation.json', 'publication_complete.json'):
        frozen[str(source / name)] = file_digest(source / name)
    for path, sha in frozen.items():
        if file_digest(path) != sha:
            raise ValueError('Original prediction/ledger changed')
    write_json(output / 'protocol.json', {'task': 'Explain max-versus-mean using complete existing QV1550 outputs',
        'source': str(source), 'cases': [r['key'] for r in spec['cases']], 'source_sha256': file_digest(__file__),
        'primary': 'Frozen full HD mAP/Hit1; no new model performance claim',
        'diagnostics': ['Dimension distributions and exact native max contributors',
            'Max/mean top1 swaps, probability disagreement and original query annotation scope',
            'Exact ties/saturation and native-fusion-before-projection effect',
            'All five leave-one-dimension-out max counterfactuals, CPU sensitivity only'],
        'positive_definition': 'Any annotator saliency>=4 for Hit1/profile; AP still averages three annotators',
        'negative_definition': 'Not annotated VeryGood; this is not verified semantic absence',
        'example_selection': 'Prior qv3359/qv5071; largest and middle AP gain among Hit1 repairs; largest AP loss among regressions. Posthoc, not representative accuracy evidence.',
        'absolute_model_calls': 0, 'absolute_model_tokens': 0, 'gpu_seconds': 0, 'gpu_allocations': 0,
        'no_weight_or_threshold_fitting': True, 'old_files': frozen})
    binding = read(source / 'evaluation_binding.json')
    if file_digest(binding['qv_labels']) != binding['qv_labels_sha256']:
        raise ValueError('Original annotations changed')
    for name, sha in read(source / 'metric_sources.json').items():
        if file_digest(name) != sha:
            raise ValueError('Original metric implementation changed')
    sys.path.insert(0, binding['qv_official_source'])
    from standalone_eval import eval as qv

    labels = {str(x['qid']): x for x in (json.loads(s) for s in Path(binding['qv_labels']).read_text().splitlines())}
    cases, pooled, arrays, loo = {}, {a: {'n': 0, 'ge09': 0, 'ge099': 0, 'eq1': 0} for a in ARMS}, {}, {}
    for row in spec['cases']:
        key, label = row['key'], labels[str(row['qid'])]
        if label['query'] != row['query'] or label['vid'] != row['vid']:
            raise ValueError('Changed query/annotation identity')
        pred = read(source / 'cases' / key / 'prediction.json')
        dense = read(source / 'evaluation' / key / 'curves.json')['curves']
        if project(fuse_max(pred['dimension_probabilities']), pred, row) != dense[ARMS[1]]:
            raise ValueError('Native max no longer reconstructs the frozen HD curve')
        if project(mean_fusion(pred['dimension_probabilities']), pred, row) != dense[ARMS[2]]:
            raise ValueError('Native mean no longer reconstructs the frozen HD curve')
        gt = qv.mk_gt_scores(label)
        truth, positive = gt >= 4, (gt >= 4).any(axis=1)
        metrics = {a: hd_metrics(dense[a], truth, qv) for a in ARMS}
        if any(any(abs(v - results['per_case'][key][a][m]) > 1e-8 for m, v in x.items()) for a, x in metrics.items()):
            raise ValueError('Frozen primary metrics do not reproduce')
        dims = {d: project(pred['dimension_probabilities'][d], pred, row) for d in DIMENSIONS}
        parts = winner_contributions(pred['dimension_probabilities'], pred['bounds'], row['annotation_duration'], 2)
        shares = native_shares(pred['dimension_probabilities'])
        ranks = {a: rank_ranges(dense[a]) for a in ARMS}
        top = {a: cell_profile(int(np.argmax(dense[a])), row, label, gt, dense, dims, parts, ranks) for a in ARMS}
        change = ('mean_repairs' if not top[ARMS[1]]['any_annotator_VeryGood'] and top[ARMS[2]]['any_annotator_VeryGood']
            else 'mean_harms' if top[ARMS[1]]['any_annotator_VeryGood'] and not top[ARMS[2]]['any_annotator_VeryGood']
            else 'both_good' if top[ARMS[1]]['any_annotator_VeryGood'] else 'both_not_VeryGood')
        ds, shape = {}, {}
        for d in DIMENSIONS:
            x = np.asarray(dims[d])
            ds[d] = {'mean_probability': float(x.mean()), 'sd': float(x.std()),
                'mean_VeryGood': float(x[positive].mean()) if positive.any() else None,
                'mean_not_VeryGood': float(x[~positive].mean()) if (~positive).any() else None,
                'fraction_ge09': float((x >= .9).mean()), 'native_max_share': shares[d],
                'metrics': hd_metrics(x, truth, qv)}
        for a in ARMS:
            x = np.asarray(dense[a])
            shape[a] = {'exact_top_ties': int(np.sum(x == x.max())), 'unique_fraction': len(set(x)) / len(x),
                'mean_probability': float(x.mean()), 'fraction_ge09': float((x >= .9).mean()),
                'fraction_ge099': float((x >= .99).mean()), 'fraction_eq1': float((x == 1).mean())}
            pooled[a]['n'] += len(x)
            pooled[a]['ge09'] += int((x >= .9).sum())
            pooled[a]['ge099'] += int((x >= .99).sum())
            pooled[a]['eq1'] += int((x == 1).sum())
        bonus = np.asarray(dense[ARMS[1]]) - np.max(np.asarray(list(dims.values())), axis=0)
        if np.any(bonus < -1e-12):
            raise ValueError('Max/projection convexity violated')
        loo[key] = {}
        for dropped in DIMENSIONS:
            remaining = [pred['dimension_probabilities'][d] for d in DIMENSIONS if d != dropped]
            values = [max(x) for x in zip(*remaining, strict=True)]
            scores = project(values, pred, row)
            loo[key][dropped] = hd_metrics(scores, truth, qv)
        cases[key] = {'source_video': row['source_video'], 'vid': row['vid'], 'query': row['query'],
            'reused': row['reuse_tg'], 'metrics': metrics,
            'delta_mAP': metrics[ARMS[2]]['VeryGood_mAP'] - metrics[ARMS[1]]['VeryGood_mAP'],
            'top1': top, 'hit1_change': change, 'dimension_statistics': ds, 'curve_shape': shape,
            'top1_index_changed': top[ARMS[1]]['index'] != top[ARMS[2]]['index'],
            'projection_bonus_mean': float(bonus.mean()), 'projection_bonus_max': float(bonus.max()),
            'projection_bonus_fraction_gt1e6': float((bonus > 1e-6).mean())}
        arrays[key] = {'row': row, 'label': label, 'gt': gt, 'dense': dense, 'dims': dims, 'parts': parts, 'ranks': ranks}
    dimensions = {d: {m: average([c['dimension_statistics'][d][m] for c in cases.values()])
        for m in ('mean_probability', 'sd', 'mean_VeryGood', 'mean_not_VeryGood', 'fraction_ge09', 'native_max_share')}
        | {'metrics': {m: average([c['dimension_statistics'][d]['metrics'][m] for c in cases.values()])
            for m in ('VeryGood_mAP', 'VeryGood_Hit1')}} for d in DIMENSIONS}
    shape = {a: {m: average([c['curve_shape'][a][m] for c in cases.values()]) for m in next(iter(cases.values()))['curve_shape'][a]}
        | {'queries_with_exact_top_ties': sum(c['curve_shape'][a]['exact_top_ties'] > 1 for c in cases.values()),
            'pooled': pooled[a]} for a in ARMS}
    groups = {}
    for name in ('mean_repairs', 'mean_harms', 'both_good', 'both_not_VeryGood'):
        subset = [c for c in cases.values() if c['hit1_change'] == name]
        profiles = {}
        for arm in ARMS:
            profiles[arm] = {m: average([c['top1'][arm][m] for c in subset])
                for m in ('dimensions_ge_05', 'max_minus_mean', 'native_switch_bonus', 'center_in_GT_moment', 'annotated_relevant_clip')}
            profiles[arm]['dimensions'] = {d: average([c['top1'][arm]['dimensions'][d] for c in subset]) for d in DIMENSIONS}
            profiles[arm]['dominant_counts'] = dict(Counter(c['top1'][arm]['dominant_max_contributor'] for c in subset))
        groups[name] = {'n': len(subset), 'top_profiles': profiles}
    loo_summary = {}
    for d in DIMENSIONS:
        loo_summary[d] = {'metrics': {m: average([v[d][m] for v in loo.values()])
            for m in ('VeryGood_mAP', 'VeryGood_Hit1')},
            'paired_minus_original_max': {m: paired_cluster_interval([
                loo[r['key']][d][m] - cases[r['key']]['metrics'][ARMS[1]][m] for r in spec['cases']],
                [r['source_video'] for r in spec['cases']]) for m in ('VeryGood_mAP', 'VeryGood_Hit1')}}
    chosen = select_examples(cases)
    examples = {}
    for choice in chosen:
        key = choice['key']
        a = arrays[key]
        indices = sorted({cases[key]['top1'][arm]['index'] for arm in ARMS})
        examples[key] = choice | {'case': cases[key], 'GT_moments': a['label']['relevant_windows'],
            'profiles': [cell_profile(i, a['row'], a['label'], a['gt'], a['dense'], a['dims'], a['parts'], a['ranks']) for i in indices]}
    for path, sha in frozen.items():
        if file_digest(path) != sha:
            raise ValueError('Diagnosis modified an original prediction/ledger')
    result = {'n_queries': 1550, 'n_source_videos': 474, 'source_results_sha256': complete['results_sha256'],
        'primary': results['summary'], 'dimensions_macro_query': dimensions, 'curve_shapes_macro_query': shape,
        'hit1_groups': groups, 'top1_index_changes': sum(c['top1_index_changed'] for c in cases.values()),
        'projection_bonus_macro_mean': average([c['projection_bonus_mean'] for c in cases.values()]),
        'projection_bonus_cell_fraction_macro': average([c['projection_bonus_fraction_gt1e6'] for c in cases.values()]),
        'max_miss_dominant_counts': dict(Counter(c['top1'][ARMS[1]]['dominant_max_contributor'] for c in cases.values()
            if not c['top1'][ARMS[1]]['any_annotator_VeryGood'])),
        'max_hit_dominant_counts': dict(Counter(c['top1'][ARMS[1]]['dominant_max_contributor'] for c in cases.values()
            if c['top1'][ARMS[1]]['any_annotator_VeryGood'])),
        'leave_one_dimension_out': {'interpretation': 'Posthoc CPU sensitivity of existing outputs, not new inference or a validated new method',
            'all_five_reported': True, 'summary': loo_summary, 'per_case': loo},
        'examples': examples, 'per_case': cases,
        'limits': ['No dimension-specific value GT; score distribution differences are not a calibration-error measurement',
            'Not-VeryGood is a benchmark label, not independently established visual non-highlight',
            'Case selection uses already viewed labels/results for diagnosis; examples do not establish population effects',
            'Mean favors multiple supporting dimensions and can hurt a real single-axis event; no requirement for all five positive'],
        'cpu_seconds': time.monotonic() - started, 'new_model_calls': 0, 'gpu_seconds': 0,
        'new_model_tokens': 0, 'worker_starts': 0, 'old_files_unchanged': len(frozen), 'ledger_hashes': ledger_hashes}
    write_json(output / 'results.json', result)
    write_json(output / 'example_manifest.json', chosen)
    with (output / 'per_case.csv').open('w') as stream:
        writer = csv.writer(stream)
        writer.writerow(['key', 'source_video', 'delta_mAP_mean_minus_max', 'hit1_change', 'max_top1', 'mean_top1', 'max_dominant'])
        for key, c in cases.items():
            writer.writerow([key, c['source_video'], c['delta_mAP'], c['hit1_change'],
                c['top1'][ARMS[1]]['index'], c['top1'][ARMS[2]]['index'], c['top1'][ARMS[1]]['dominant_max_contributor']])
    write_json(output / 'complete.json', {'status': 'complete', 'results_sha256': file_digest(output / 'results.json'),
        'old_files_unchanged': len(frozen), 'new_model_calls': 0, 'gpu_seconds': 0,
        'cpu_seconds': result['cpu_seconds'], 'ledger_hashes': ledger_hashes})
    print(json.dumps({'complete': 1550, 'groups': {k: v['n'] for k, v in groups.items()},
        'dimensions': dimensions, 'examples': chosen, 'cpu_seconds': result['cpu_seconds']}, ensure_ascii=False))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    main(args.source, args.output)
