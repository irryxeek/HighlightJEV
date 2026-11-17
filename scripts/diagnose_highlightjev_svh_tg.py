"""CPU-only diagnosis of all 35 frozen SVH predictions; no model or GPU execution."""

import argparse
import csv
import importlib.util
import json
import os
import shutil
from pathlib import Path

import numpy as np
from scipy.stats import rankdata, spearmanr

from highlightjev.campaign import read
from highlightjev.contracts import DIMENSIONS, file_digest, write_json
from highlightjev.full_eval import paired_cluster_interval
from highlightjev.tg_fusion_analysis import mean_fusion, native_shares
from highlightjev.tg_value_pilot import fuse_max

ARMS = ('TG_single', 'TG5_M2M4_max', 'TG5_M2M4_mean')


def projection(bounds, duration, count):
    """Exact interval-overlap support, with at most two native cells per SVH cell."""
    end = int(duration)
    if (end + 1) // 2 != count:
        raise ValueError('Official grid mismatch')
    starts = 2 * np.arange(count, dtype=float)
    stops = np.minimum(starts + 2, end)
    b = np.asarray(bounds, dtype=float)
    if b[0, 0] != 0 or not np.all(b[1:, 0] == b[:-1, 1]):
        raise ValueError('Non-contiguous native cells')
    overlap = np.maximum(0., np.minimum(stops[:, None], b[None, :, 1]) - np.maximum(starts[:, None], b[None, :, 0]))
    if np.any(overlap.sum(axis=1) <= 0) or np.any(overlap.sum(axis=0) <= 0):
        raise ValueError('Missing native or evaluation support')
    parts = [[(int(j), float(w[j])) for j in np.flatnonzero(w)] for w in overlap]
    return overlap, parts


def export(values, parts):
    # Preserve the original Python multiplication/addition order to avoid
    # inventing rank differences inside exact tied native cells.
    values = list(map(float, values))
    return np.asarray([sum(values[j] * w for j, w in p) / sum(w for _, w in p) for p in parts])


def positive_runs(labels, decoded_pts, duration=None):
    y = np.asarray(labels, dtype=int)
    transitions = np.diff(np.r_[0, y, 0])
    starts, ends = np.flatnonzero(transitions == 1), np.flatnonzero(transitions == -1)
    pts = np.asarray(decoded_pts)
    end = len(y) * 2 if duration is None else int(duration)
    return [{'start': int(2 * a), 'end': int(min(2 * b, end)), 'seconds': int(min(2 * b, end) - 2 * a),
             'sampled_frames': int(np.sum((pts >= 2 * a) & (pts < min(2 * b, end))))}
            for a, b in zip(starts, ends, strict=True)]


def rank_fusions(curves):
    values = np.asarray([curves[d] for d in DIMENSIONS])
    ranks = np.asarray([(rankdata(v, method='average') - 1) / (len(v) - 1) for v in values])
    return {'rank_mean': ranks.mean(axis=0).tolist(), 'rank_max': ranks.max(axis=0).tolist()}


def rank_range(values, index):
    v = np.asarray(values)
    return [int(1 + np.sum(v > v[index])), int(np.sum(v >= v[index]))]


def select_examples(rows, old):
    def delta(r):
        return old['per_case'][r['key']][ARMS[2]]['HL-mAP'] - old['per_case'][r['key']][ARMS[0]]['HL-mAP']

    def gap(r):
        return old['per_case'][r['key']][ARMS[2]]['HL-mAP'] - old['per_case'][r['key']][ARMS[1]]['HL-mAP']
    selected = [(min(rows, key=delta), 'Largest existing mean-minus-single AP loss'),
        (max(rows, key=gap), 'Largest existing mean-minus-max AP gain; fusion sensitivity'),
        (max(rows, key=lambda r: r['duration']), 'Longest registered input; sparsity illustration'),
        (max(rows, key=delta), 'Largest existing mean-minus-single AP gain; counterexample')]
    return [{'key': r['key'], 'reason': why, 'posthoc_not_representative_accuracy_sample': True} for r, why in selected]


def main(source, output):
    if os.environ.get('CUDA_VISIBLE_DEVICES') != '':
        raise RuntimeError('Explicit CPU-only environment required')
    spec, old, complete = (read(source / n) for n in ('scope.json', 'results.json', 'complete.json'))
    if complete['status'] != 'complete' or complete['completed'] != 35:
        raise ValueError('Require complete fixed SVHighlights35')
    if file_digest(source / 'results.json') != complete['results_sha256']:
        raise ValueError('Old result hash changed')
    output.mkdir(parents=True, exist_ok=False)
    shutil.copy2(__file__, output / 'source_snapshot.py')
    frozen = dict(read(source / 'prediction_freeze.json')['files']) | old['cost']['ledger_sha256']
    for name in ('scope.json', 'results.json', 'complete.json', 'preparation.json', 'evaluation_binding.json', 'svhighlights_eval.py'):
        frozen[str(source / name)] = file_digest(source / name)
    for row in spec['cases']:
        for name in ('input.json', 'tg_contracts.json', 'coverage.json'):
            p = source / 'inputs' / row['key'] / name
            frozen[str(p)] = file_digest(p)
    for path, sha in frozen.items():
        if file_digest(path) != sha:
            raise ValueError('A frozen source changed: ' + path)
    examples = select_examples(spec['cases'], old)
    write_json(output / 'protocol.json', {'source': str(source), 'cases': [r['key'] for r in spec['cases']],
        'source_files': frozen, 'new_model_calls': 0, 'new_experiment_tokens': 0, 'gpu_seconds': 0,
        'examples': examples, 'primary': 'Reproduce frozen three-arm full35 mAP, then diagnose all35',
        'diagnostics': ['Each of five dimensions alone; complete leave-one-out max/mean',
            'Fixed rank-mean/rank-max with midranks, no GT weights or threshold fitting',
            'Shared prefix/grid audit, probability scales and native max winners',
            'All positive-run sampling coverage; descriptive duration association',
            'GT-density-on-native-grid diagnostic reference, not usable predictions or a mathematical bound',
            'Coarsen frozen REZE14 scores to TG grid, without new model calls or frame inputs'],
        'counterfactuals_are_posthoc_CPU_score_transformations': True,
        'does_not_establish_prompt_clause_or_sampling_causality': True})
    binding = read(source / 'evaluation_binding.json')
    if file_digest(binding['labels_path_for_separate_evaluation']) != binding['labels_sha256']:
        raise ValueError('Released labels changed')
    labels = {r['vid']: r['saliency_scores'] for r in read(Path(binding['labels_path_for_separate_evaluation']))}
    if file_digest(binding['reze14_predictions']) != binding['reze14_sha256']:
        raise ValueError('Old REZE14 changed')
    reze = {r['vid']: r['pred_saliency_scores'] for r in read(Path(binding['reze14_predictions']))}
    module_spec = importlib.util.spec_from_file_location('svh_eval_frozen', source / 'svhighlights_eval.py')
    official = importlib.util.module_from_spec(module_spec)
    module_spec.loader.exec_module(official)
    cases, pooled, all_runs, paired_reze = {}, {d: [] for d in DIMENSIONS}, [], []
    max_error, contracts_ok, prompt_tokens = 0., [], []
    for row in spec['cases']:
        key, vid = row['key'], row['vid']
        pred = read(source / 'cases' / key / 'prediction.json')
        record = read(source / 'inputs' / key / 'input.json')
        contract = read(source / 'inputs' / key / 'tg_contracts.json')
        contract_ok = len({c['visual_prefix_sha256'] for c in contract}) == 1 and len({c['score_mask_sha256'] for c in contract}) == 1
        if not contract_ok or len(contract) != 6:
            raise ValueError('Cannot interpret paired prompts: visual prefix or TG grid differs')
        contracts_ok.append(key)
        prompt_tokens.append([c['input_tokens'] - contract[0]['input_tokens'] for c in contract[1:]])
        overlap, parts = projection(pred['bounds'], row['duration'], row['n_clips'])
        gt = np.asarray(labels[vid])
        native_gt = (overlap.T @ gt) / overlap.sum(axis=0)
        dims = pred['dimension_probabilities']
        native = {ARMS[0]: pred['single_probabilities'], ARMS[1]: fuse_max(dims), ARMS[2]: mean_fusion(dims), **dims}
        native.update(rank_fusions(dims))
        for d in DIMENSIONS:
            others = np.asarray([dims[k] for k in DIMENSIONS if k != d])
            native['max_without_' + d] = others.max(axis=0).tolist()
            native['mean_without_' + d] = others.mean(axis=0).tolist()
        native['GT_native_density_reference'] = native_gt.tolist()
        native['constant_reference'] = [0.] * len(native_gt)
        dense = {a: export(v, parts) for a, v in native.items()}
        stored = read(source / 'cases' / key / 'dense.json')
        for a in ARMS:
            err = float(np.max(np.abs(dense[a] - [r['score'] for r in stored[a]])))
            if err > 1e-14:
                raise ValueError('Original projection differs')
            max_error = max(max_error, err)
            # Use frozen original arrays for primary metrics and exact ties.
            dense[a] = np.asarray([r['score'] for r in stored[a]])
        metrics = {a: 100 * float(official.get_ap(gt, v)) for a, v in dense.items()}
        for a in ARMS:
            if abs(round(metrics[a], 2) - old['per_case'][key][a]['HL-mAP']) > 1e-8:
                raise ValueError('Primary AP does not reproduce')
        shares = native_shares(dims)
        vmax = np.asarray(native[ARMS[1]])
        tied = np.asarray([dims[d] == vmax for d in DIMENSIONS])
        winner_fraction = tied / tied.sum(axis=0)
        top = np.argsort(-vmax, kind='stable')[:max(1, int(np.ceil(.05 * len(vmax))))]
        dimension_stats = {}
        for i, d in enumerate(DIMENSIONS):
            p = np.asarray(dims[d])
            pooled[d].extend(p.tolist())
            pd = dense[d]
            dimension_stats[d] = {'mean': float(p.mean()), 'std': float(p.std()),
                'quantiles': np.quantile(p, [0, .1, .5, .9, 1]).tolist(),
                'fraction_ge_05': float(np.mean(p >= .5)), 'fraction_ge_09': float(np.mean(p >= .9)),
                'positive_mean': float(pd[gt == 1].mean()), 'negative_mean': float(pd[gt == 0].mean()),
                'max_winner_share': shares[d], 'max_top5pct_winner_share': float(winner_fraction[i, top].mean()),
                'spearman_to_single': float(spearmanr(p, native[ARMS[0]]).statistic)}
        runs = positive_runs(gt, record['decoded_pts'], row['duration'])
        all_runs.extend([x | {'key': key, 'sport': row['sport']} for x in runs])
        native_ranks = {a: rankdata(-np.asarray(v), method='min').astype(int) for a, v in native.items()}
        inspection = {'max_top': int(np.argmax(native[ARMS[1]])), 'single_top': int(np.argmax(native[ARMS[0]]))}
        positive_candidates = np.flatnonzero(native_gt >= .5)
        if not len(positive_candidates):
            positive_candidates = np.flatnonzero(native_gt > 0)
        if len(positive_candidates):
            losses = native_ranks[ARMS[2]][positive_candidates] - native_ranks[ARMS[0]][positive_candidates]
            inspection['lost_positive'] = int(positive_candidates[np.argmax(losses)])
        negatives = np.flatnonzero(native_gt <= .05)
        if len(negatives):
            inspection['max_top_low_GT_overlap'] = int(negatives[np.argmax(vmax[negatives])])
        native_profiles = []
        for index, (a, b) in enumerate(pred['bounds']):
            native_profiles.append({'index': index, 'interval': [a, b], 'GT_positive_fraction': float(native_gt[index]),
                'scores': {arm: float(native[arm][index]) for arm in ARMS},
                'dimensions': {d: float(dims[d][index]) for d in DIMENSIONS},
                'ranks': {arm: rank_range(native[arm], index) for arm in ARMS},
                'max_winners': [d for d in DIMENSIONS if dims[d][index] == vmax[index]],
                'sampled_frame_indices': [i for i, t in enumerate(record['decoded_pts']) if a <= t < b]})
        missed = sorted([r for r in runs if r['sampled_frames'] == 0], key=lambda r: (r['seconds'], r['start']))
        cases[key] = {'vid': vid, 'sport': row['sport'], 'duration': row['duration'], 'AP': metrics,
            'primary_Hit1': {a: 100 * int(gt[np.argmax(dense[a])]) for a in ARMS},
            'mean_minus_single_AP': metrics[ARMS[2]] - metrics[ARMS[0]],
            'max_minus_single_AP': metrics[ARMS[1]] - metrics[ARMS[0]],
            'dimension_stats': dimension_stats, 'mean_native_width': float(np.mean(np.diff(pred['bounds'], axis=1))),
            'GT_positive_fraction': float(gt.mean()), 'GT_runs': len(runs), 'GT_runs_without_sampled_frame': len(missed),
            'positive_runs': runs, 'inspection_native_cells': inspection,
            'shortest_missed_positive_run': missed[0] if missed else None,
            'native_cells': native_profiles,
            'primary_top1_tie_size': {a: int(np.sum(dense[a] == max(dense[a]))) for a in ARMS},
            'primary_top1_tie_positive_fraction': {a: float(gt[dense[a] == max(dense[a])].mean()) for a in ARMS}}
        if vid in reze:
            orig = np.asarray(reze[vid])
            coarse = (overlap.T @ orig) / overlap.sum(axis=0)
            paired_reze.append({'key': key, 'original_AP': 100 * float(official.get_ap(gt, orig)),
                'coarsened_AP': 100 * float(official.get_ap(gt, export(coarse, parts)))})
        target = output / 'cases' / key
        target.mkdir(parents=True)
        write_json(target / 'audit.json', cases[key])
        write_json(target / 'offline_curves.json', {a: v.tolist() for a, v in dense.items() if a not in ARMS})
        print(json.dumps({'diagnosed': len(cases), 'key': key}), flush=True)
    mAP = {a: float(np.mean([c['AP'][a] for c in cases.values()])) for a in next(iter(cases.values()))['AP']}
    for a in ARMS:
        if abs(round(mAP[a], 2) - old['groups']['all35']['metrics'][a]['HL-mAP']) > 1e-8:
            raise ValueError('Frozen aggregate does not reproduce')
    case_list = list(cases.values())
    dim_summary = {d: {'mAP': mAP[d],
        'pooled_probability_quantiles': np.quantile(pooled[d], [0, .1, .5, .9, 1]).tolist(),
        **{field: float(np.mean([c['dimension_stats'][d][field] for c in case_list])) for field in
           ('mean', 'std', 'positive_mean', 'negative_mean', 'max_winner_share', 'max_top5pct_winner_share', 'spearman_to_single')}}
        for d in DIMENSIONS}
    def contrast(a, b):
        return paired_cluster_interval([c['AP'][a] - c['AP'][b] for c in case_list],
                                       [r['source_video_id'] for r in spec['cases']])
    contrasts = {a + '_minus_' + b: contrast(a, b) for a, b in [
        (ARMS[1], ARMS[0]), (ARMS[2], ARMS[0]), (ARMS[2], ARMS[1]), ('rank_mean', ARMS[2]), ('rank_max', ARMS[1])]
        + [(d, ARMS[0]) for d in DIMENSIONS]}
    duration = [c['duration'] for c in case_list]
    correlations = {}
    for name, values in {'single_AP': [c['AP'][ARMS[0]] for c in case_list],
        'mean_AP': [c['AP'][ARMS[2]] for c in case_list],
        'mean_minus_single_AP': [c['mean_minus_single_AP'] for c in case_list]}.items():
        corr = spearmanr(duration, values)
        correlations[name] = {'rho': float(corr.statistic), 'p_descriptive_not_causal': float(corr.pvalue)}
    duration_groups = []
    for part in np.array_split(sorted(case_list, key=lambda c: c['duration']), 3):
        duration_groups.append({'n': len(part), 'duration_min': float(min(c['duration'] for c in part)),
            'duration_max': float(max(c['duration'] for c in part)),
            'mAP': {a: float(np.mean([c['AP'][a] for c in part])) for a in ARMS},
            'mean_minus_single_AP': float(np.mean([c['mean_minus_single_AP'] for c in part]))})
    run_groups = {}
    for name, predicate in [('all', lambda r: True), ('le10s', lambda r: r['seconds'] <= 10),
                            ('gt10_le20s', lambda r: 10 < r['seconds'] <= 20), ('gt20s', lambda r: r['seconds'] > 20)]:
        part = [r for r in all_runs if predicate(r)]
        run_groups[name] = {'n': len(part), 'no_sampled_frames': sum(r['sampled_frames'] == 0 for r in part),
                           'missing_fraction': sum(r['sampled_frames'] == 0 for r in part) / len(part) if part else None}
    result = {'full35_primary_mAP': {a: mAP[a] for a in ARMS}, 'all_diagnostic_mAP': mAP,
        'dimension_summary': dim_summary, 'paired_contrasts': contrasts,
        'leave_one_out': {d: {'max_mAP': mAP['max_without_' + d], 'mean_mAP': mAP['mean_without_' + d]} for d in DIMENSIONS},
        'duration_correlations': correlations, 'duration_groups': duration_groups, 'positive_run_coverage': run_groups,
        'GT_grid_reference_mAP': mAP['GT_native_density_reference'],
        'GT_grid_reference_is_ground_truth_informed_not_predictor_or_strict_upper_bound': True,
        'REZE14_coarsening': {'n': len(paired_reze), 'original_mAP': float(np.mean([x['original_AP'] for x in paired_reze])),
            'coarsened_mAP': float(np.mean([x['coarsened_AP'] for x in paired_reze])), 'cases': paired_reze,
            'interpretation': 'CPU-only rebinning of old scores; not a denser-sampling TG experiment'},
        'input_audit': {'same_prefix_and_mask_pairs': len(contracts_ok), 'exact_projection_max_error': max_error,
            'value_minus_single_input_tokens_range': [int(np.min(prompt_tokens)), int(np.max(prompt_tokens))],
            'single_query_names_sport': True, 'value_queries_explicitly_name_sport': False,
            'frames_per_video': 512, 'native_cells_per_video': 256},
        'examples': examples, 'new_model_calls': 0, 'new_experiment_tokens': 0, 'gpu_seconds': 0}
    write_json(output / 'analysis.json', result)
    with (output / 'per_video.csv').open('w') as f:
        fields = ['vid', 'sport', 'duration', *mAP.keys(), 'mean_minus_single_AP', 'mean_native_width', 'GT_runs', 'GT_runs_without_sampled_frame']
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        for c in case_list:
            writer.writerow({k: c[k] for k in fields if k not in mAP} | c['AP'])
    for path, sha in frozen.items():
        if file_digest(path) != sha:
            raise ValueError('Original data changed during CPU analysis')
    write_json(output / 'complete.json', {'status': 'complete', 'cases': 35,
        'analysis_sha256': file_digest(output / 'analysis.json'), 'old_files_verified_unchanged': len(frozen),
        'new_model_calls': 0, 'gpu_seconds': 0, 'original_ledger_hashes': old['cost']['ledger_sha256']})
    print(json.dumps(result, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    main(args.source, args.output)
