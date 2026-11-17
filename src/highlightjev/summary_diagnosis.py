"""CPU-only full-set counterfactuals for the completed Mr.HiSum TG/QA summaries."""

import argparse
import importlib.util
import json
import math
import os
import shutil
import sys
import time
from pathlib import Path

import numpy as np
from scipy.stats import rankdata

from .campaign import atomic, read
from .contracts import file_digest, write_json
from .process_guard import worker_is_alive


def segment_scores(scores, cps, inclusive=True):
    values = np.asarray(scores, dtype=np.float32)
    # Native final [N-1,N-1] entries have positive observation support but zero cost.
    # Preserve their native score in the half-open diagnostic instead of deleting a segment.
    return np.asarray([float(values[int(a):int(b) + int(inclusive or a == b)].mean()) for a, b in cps])


def quantile_transfer(order_values, target_values):
    """Preserve weak order without breaking ties to assign a target score distribution."""
    source, target = np.asarray(order_values), np.sort(np.asarray(target_values))
    if source.ndim != 1 or target.shape != source.shape or not np.isfinite([source, target]).all():
        raise ValueError('Expected matched finite segment vectors')
    order = np.argsort(source, kind='stable')
    result, start = np.empty(len(source)), 0
    while start < len(source):
        end = start + 1
        while end < len(source) and source[order[end]] == source[order[start]]:
            end += 1
        result[order[start:end]] = float(target[start:end].mean())
        start = end
    return result


def mask_from_picks(picks, lengths, n):
    mask = np.repeat(np.isin(np.arange(len(lengths)), picks), lengths).astype(float)
    if len(mask) > n or min(lengths) < 0:
        raise ValueError('Invalid original segment lengths')
    return np.pad(mask, (0, n - len(mask)))


def f1(mask, truth):
    """Original native epsilon convention; also exact expected F1 for boundary ties."""
    mask, truth = np.asarray(mask), np.asarray(truth)
    if mask.shape != truth.shape or not np.isin(truth, [0, 1]).all():
        raise ValueError('Expected matched native binary GT')
    overlap = float(np.dot(mask, truth))
    return 200 * overlap / (float(mask.sum() + truth.sum()) + 2 * len(mask) * 1e-8)


def top_seconds_expected(scores, budget):
    """Marginal selection probabilities for uniform tie breaking at fixed top-k."""
    values = np.asarray(scores)
    if not 0 < budget <= len(values) or not np.isfinite(values).all():
        raise ValueError('Invalid top-k budget/vector')
    cutoff = np.sort(values)[-budget]
    mask = (values > cutoff).astype(float)
    tied = values == cutoff
    mask[tied] = (budget - mask.sum()) / tied.sum()
    return mask


def overlap_stats(a, b):
    a, b = np.asarray(a, dtype=bool), np.asarray(b, dtype=bool)
    intersection, union = int((a & b).sum()), int((a | b).sum())
    return {'identical': bool(np.array_equal(a, b)), 'intersection_seconds': intersection,
        'jaccard': intersection / union if union else 1., 'different_seconds': int((a != b).sum())}


def distribution(values):
    values = np.asarray(values)
    mean, std = float(values.mean()), float(values.std())
    return {'mean': mean, 'std': std, 'cv': std / abs(mean) if mean else 0.,
        'min': float(values.min()), 'max': float(values.max()), 'unique': len(set(values.tolist())),
        'q10_median_q90': np.quantile(values, [.1, .5, .9]).tolist()}


def bootstrap(values):
    values = np.asarray(values, dtype=float)
    rng, draws = np.random.default_rng(42), []
    for _ in range(10):
        idx = rng.integers(0, len(values), size=(1000, len(values)))
        draws.extend(values[idx].mean(1).tolist())
    return {'mean_pp': float(values.mean()), 'bootstrap_95ci_pp': np.quantile(draws, [.025, .975]).tolist(),
        'videos': len(values), 'resamples': 10000, 'seed': 42, 'exploratory': True}


def diagnose(run, output):
    if os.environ.get('CUDA_VISIBLE_DEVICES') != '':
        raise RuntimeError('CPU-only diagnosis required')
    output.mkdir(parents=True, exist_ok=False)
    start = time.monotonic()
    protocol = Path(__file__).resolve().parents[2] / 'docs/highlightjev_mrhisum_summary_diagnosis_protocol_2026-11-13.md'
    shutil.copy2(protocol, output / 'PROTOCOL.md')
    shutil.copy2(__file__, output / 'source_snapshot.py')
    test_file = Path(__file__).resolve().parents[2] / 'tests/test_highlightjev_summary_diagnosis.py'
    shutil.copy2(test_file, output / test_file.name)
    result, spec, binding = (read(run / name) for name in ('results.json', 'scope.json', 'evaluation_binding.json'))
    if result['completed'] != 1888 or len(spec['cases']) != 1888 or result['failures_or_unattempted']:
        raise ValueError('Expected every completed frozen available test video')
    if file_digest(run / 'results.json') != read(run / 'complete.json')['results_sha256']:
        raise ValueError('Original result changed')
    exits = read(run / 'all_workers_exited.json')
    if any(worker_is_alive(run, r) for r in exits['exits'].values()):
        raise RuntimeError('Original inference worker PID exists')
    protected = read(run / 'evaluation_recovery_v1/preserved_files.json')['files']
    for relative, sha in protected.items():
        if file_digest(run / relative) != sha:
            raise ValueError('Original frozen prediction, ledger or source changed')
    for name in ('results.json', 'complete.json', 'status.json'):
        protected[name] = file_digest(run / name)
    for path, sha in read(run / 'prior_predictions.json')['files'].items():
        if file_digest(path) != sha:
            raise ValueError('A frozen comparator changed')
    if file_digest(binding['mr_labels']) != binding['mr_labels_sha256']:
        raise ValueError('Frozen GT changed')
    for path, sha in read(run / 'metric_sources.json').items():
        if file_digest(path) != sha:
            raise ValueError('Frozen metric source changed')
    write_json(output / 'input_freeze.json', {'original_run': str(run), 'protected_files': protected,
        'labels_sha256': binding['mr_labels_sha256'], 'old_comparators_manifest_sha256': file_digest(run / 'prior_predictions.json'),
        'source_sha256': file_digest(output / 'source_snapshot.py'), 'protocol_sha256': file_digest(output / 'PROTOCOL.md'),
        'all_models_exited': True, 'new_model_calls': 0, 'gpu_allocations': 0})
    sys.path.append('/ssd/linyifei/longvt-repro/pdr_mem/tools/qfvs_inspection')
    import h5py

    loader = importlib.util.spec_from_file_location('mr_summary_diagnosis_native',
        Path(binding['mr_helpers']) / 'native_metrics_frozen.py')
    module = importlib.util.module_from_spec(loader)
    loader.loader.exec_module(module)
    helpers = module._official_helpers()
    helpers['torch'].set_num_threads(2)
    per_case, shot_lengths, picked_lengths = {}, [], {}
    with h5py.File(binding['mr_labels'], 'r') as annotations:
        for index, row in enumerate(spec['cases']):
            key, n = row['key'], row['duration']
            gt = annotations[row['vid']]
            truth, importance, cps = (np.asarray(gt[k][:]) for k in ('gt_summary', 'gtscore', 'change_points'))
            cps = np.asarray(cps, dtype=int)
            lengths = (cps[:, 1] - cps[:, 0]).tolist()
            if min(lengths) < 0 or truth.shape != (n,):
                raise ValueError('Invalid native segment geometry')
            budget = math.floor(n * .15)
            scores = {'TG': [c['score'] for c in read(run / 'cases' / key / 'dense.json')],
                'QA': [c['score'] for c in read(Path(row['qa_source']) / 'dense.json')],
                'REZE': read(row['historical_prediction'])['second_scores'], 'Constant': [.5] * n}
            if any(len(v) != n or not np.isfinite(v).all() for v in scores.values()):
                raise ValueError('Changed score grid')
            values = {arm: segment_scores(v, cps) for arm, v in scores.items()}
            counterfactuals = dict(values)
            counterfactuals.update(TG_x5=values['TG'] * 5, QA_div5=values['QA'] / 5,
                TG_order_QA_values=quantile_transfer(values['TG'], values['QA']),
                QA_order_TG_values=quantile_transfer(values['QA'], values['TG']),
                TG_rank=rankdata(values['TG'], method='average') / len(lengths),
                QA_rank=rankdata(values['QA'], method='average') / len(lengths),
                TG_duration_value=values['TG'] * lengths, QA_duration_value=values['QA'] * lengths,
                Constant_duration_value=values['Constant'] * lengths,
                TG_halfopen=segment_scores(scores['TG'], cps, False),
                QA_halfopen=segment_scores(scores['QA'], cps, False),
                GT_native_oracle=segment_scores(importance, cps))
            masks, variants = {}, {}
            for arm, vector in counterfactuals.items():
                picks = helpers['knapSack'](budget, lengths, vector.tolist(), len(lengths))
                mask = mask_from_picks(picks, lengths, n)
                masks[arm] = mask
                selected = [lengths[j] for j in picks]
                picked_lengths.setdefault(arm, []).extend(selected)
                variants[arm] = {'F1': f1(mask, truth), 'selected_shots': picks,
                    'shot_count': len(picks), 'selected_seconds': int(mask.sum()),
                    'budget_utilization': float(mask.sum() / budget),
                    'overlap_seconds': float(np.dot(mask, truth)),
                    'mean_selected_shot_seconds': float(np.mean(selected)) if selected else 0.}
            for arm in ('TG', 'QA'):
                mask = top_seconds_expected(scores[arm], budget)
                variants[arm + '_top_seconds_expected'] = {'F1': f1(mask, truth),
                    'selected_seconds': float(mask.sum()), 'overlap_seconds': float(np.dot(mask, truth)),
                    'boundary_tie_seconds': int(((mask > 0) & (mask < 1)).sum()),
                    'interpretation': 'Expected binary-summary F1 over uniform boundary-tie choices; not a model prediction'}
            for arm, old in (('TG', 'TG_4B'), ('QA', 'L1_QA_4B'), ('REZE', 'REZE_8B'), ('Constant', 'Constant')):
                if abs(variants[arm]['F1'] - result['per_case'][key][old]['F1']) > 1e-8:
                    raise ValueError('Native F1 reconstruction differs: ' + key + ':' + arm)
            # Independent native renderer check on every video for the two main arms.
            for arm in ('TG', 'QA'):
                native = helpers['generate_summary'](np.asarray(scores[arm], dtype=np.float32),
                    cps, np.array([n]), lengths, np.arange(n), proportion=.15)
                if not np.array_equal(masks[arm], np.pad(native, (0, n - len(native)))):
                    raise ValueError('Reconstructed native summary mask differs')
            overlap = {arm: overlap_stats(masks[arm], masks['Constant']) for arm in ('TG', 'QA', 'REZE')}
            invariance = {'TG_scale_same_mask': bool(np.array_equal(masks['TG'], masks['TG_x5'])),
                'QA_scale_same_mask': bool(np.array_equal(masks['QA'], masks['QA_div5'])),
                'GT_native_matches_released': bool(np.array_equal(masks['GT_native_oracle'], truth)),
                'GT_native_disagreement_seconds': int(np.count_nonzero(masks['GT_native_oracle'] != truth))}
            item = {'vid': row['vid'], 'n_seconds': n, 'budget_seconds': budget,
                'n_shots': len(lengths), 'mean_all_shot_seconds': float(np.mean(lengths)),
                'segment_length_total': sum(lengths),
                'zero_cost_segments': sum(x == 0 for x in lengths),
                'segments_contiguous_from_zero': bool(cps[0, 0] == 0 and np.array_equal(cps[:-1, 1], cps[1:, 0])),
                'GT_selected_seconds': int(truth.sum()), 'variants': variants,
                'score_distribution': {arm: distribution(v) for arm, v in values.items()},
                'compared_with_constant': overlap, 'invariance': invariance,
                'native_HD': result['per_case'][key],
                'shot_rows': [{'id': j, 'start': int(a), 'end': int(b), 'length': lengths[j],
                    'TG': float(values['TG'][j]), 'QA': float(values['QA'][j]),
                    'TG_order_QA_values': float(counterfactuals['TG_order_QA_values'][j]),
                    'QA_order_TG_values': float(counterfactuals['QA_order_TG_values'][j]),
                    'GT_importance': float(counterfactuals['GT_native_oracle'][j])}
                    for j, (a, b) in enumerate(cps)]}
            per_case[key] = item
            shot_lengths.extend(lengths)
            if index % 100 == 0:
                atomic(output / 'progress.json', {'completed': index + 1, 'total': 1888, 'phase': 'CPU counterfactuals'})
    names = list(next(iter(per_case.values()))['variants'])
    aggregate = {arm: {'F1': float(np.mean([v['variants'][arm]['F1'] for v in per_case.values()])),
        'mean_selected_seconds': float(np.mean([v['variants'][arm]['selected_seconds'] for v in per_case.values()]))}
        for arm in names}
    for arm in counterfactuals:
        aggregate[arm].update(mean_shot_count=float(np.mean([v['variants'][arm]['shot_count'] for v in per_case.values()])),
            mean_selected_shot_seconds=float(np.mean(picked_lengths[arm])),
            mean_selected_positive_shot_seconds=float(np.mean([x for x in picked_lengths[arm] if x > 0])),
            median_selected_shot_seconds=float(np.median(picked_lengths[arm])),
            mean_budget_utilization=float(np.mean([v['variants'][arm]['budget_utilization'] for v in per_case.values()])))
    pairs = [('QA', 'TG'), ('TG_order_QA_values', 'TG'), ('QA_order_TG_values', 'QA'),
        ('QA', 'TG_order_QA_values'), ('QA_order_TG_values', 'TG'), ('QA_rank', 'TG_rank'),
        ('QA_duration_value', 'TG_duration_value'), ('QA_top_seconds_expected', 'TG_top_seconds_expected'),
        ('QA_halfopen', 'TG_halfopen')]
    paired = {a + '_minus_' + b: bootstrap([v['variants'][a]['F1'] - v['variants'][b]['F1'] for v in per_case.values()])
        for a, b in pairs}
    differences = [v['variants']['QA']['F1'] - v['variants']['TG']['F1'] for v in per_case.values()]
    ordered = list(per_case)
    case_keys = list(dict.fromkeys([ordered[0], ordered[int(np.argmax(differences))],
        ordered[int(np.argmin(np.abs(np.asarray(differences) - np.median(differences))))]]))
    summary = {'n': 1888, 'new_model_calls': 0, 'new_experiment_tokens': 0, 'gpu_allocations': 0,
        'variants': aggregate, 'paired_F1': paired,
        'invariance_counts': {k: sum(v['invariance'][k] for v in per_case.values()) for k in
            ('TG_scale_same_mask', 'QA_scale_same_mask', 'GT_native_matches_released')},
        'GT_native_disagreement_seconds_total': sum(v['invariance']['GT_native_disagreement_seconds'] for v in per_case.values()),
        'geometry': {'mean_all_shots_seconds': float(np.mean(shot_lengths)),
            'median_all_shots_seconds': float(np.median(shot_lengths)),
            'contiguous_videos': sum(v['segments_contiguous_from_zero'] for v in per_case.values()),
            'length_N_minus_1': sum(v['segment_length_total'] == v['n_seconds'] - 1 for v in per_case.values())},
        'score_distribution': {arm: {stat: float(np.mean([v['score_distribution'][arm][stat] for v in per_case.values()]))
            for stat in ('mean', 'std', 'cv')} for arm in values},
        'vs_constant': {arm: {'same_summary': sum(v['compared_with_constant'][arm]['identical'] for v in per_case.values()),
            'mean_jaccard': float(np.mean([v['compared_with_constant'][arm]['jaccard'] for v in per_case.values()]))}
            for arm in ('TG', 'QA', 'REZE')},
        'example_keys': case_keys, 'full_denominator': True,
        'zero_cost_segments': sum(v['zero_cost_segments'] for v in per_case.values()),
        'videos_with_zero_cost_segments': sum(v['zero_cost_segments'] > 0 for v in per_case.values()),
        'limits': ['CPU transformations only; no new model predictions or replacement official scores',
            'Exploratory checks on previously viewed labels, no parameter sweep or GT fitting',
            'Distribution transfer changes numeric spacing and may merge ties; not a pure ranking experiment',
            'Top-seconds expected F1 permits fragmented outputs; not a deliverable summary policy',
            'Counterfactual differences are not additive causal attribution percentages']}
    write_json(output / 'results.json', {'summary': summary, 'per_case': per_case})
    write_json(output / 'summary.json', summary)
    write_json(output / 'examples.json', {k: per_case[k] for k in case_keys})
    for relative, sha in protected.items():
        if file_digest(run / relative) != sha:
            raise ValueError('Original source/prediction/ledger changed during CPU diagnosis')
    if helpers['torch'].cuda.is_initialized():
        raise RuntimeError('CPU diagnosis initialized CUDA')
    write_json(output / 'complete.json', {'status': 'complete', 'videos': 1888,
        'original_native_conditions_reconstructed': 7552, 'native_renderer_masks_checked': 3776,
        'original_files_unchanged': len(protected), 'new_model_calls': 0, 'new_experiment_tokens': 0,
        'gpu_allocations': 0, 'gpu_seconds': 0, 'cuda_initialized': False,
        'cpu_seconds': time.monotonic() - start, 'results_sha256': file_digest(output / 'results.json'),
        'summary_sha256': file_digest(output / 'summary.json')})
    atomic(output / 'progress.json', {'phase': 'complete', 'completed': 1888, 'total': 1888})
    print(json.dumps(summary, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    diagnose(args.run, args.output)
