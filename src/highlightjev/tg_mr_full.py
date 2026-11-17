"""Native Cached TG probability curves on the frozen available Mr.HiSum test set."""

import argparse
import concurrent.futures
import importlib.util
import json
import math
import multiprocessing
import os
import shutil
import time
from collections import Counter
from pathlib import Path

from . import tg_full
from .campaign import atomic, read
from .contracts import file_digest, write_json
from .official import add_vendor, load_processor, make_batch, tensor_digest
from .process_guard import worker_is_alive
from .tg_pilot import grounding_question, project_curve

GENERIC_QUERY = 'Highlight of this video.'
METRICS = ('mAP50', 'mAP15', 'F1')


def transfer_rows(rows, baseline):
    """Keep the complete existing order; generic request is not a dataset query."""
    selected = [r for r in rows if r['dataset'] == 'mrhisum']
    if (len(selected) != 1888 or len({r['key'] for r in selected}) != 1888
            or any(r['query'] != GENERIC_QUERY or r['query_condition'] is not None
                   or r['grid_seconds'] != 1 for r in selected)):
        raise ValueError('Expected the original complete 1888-video generic-highlight scope')
    result = []
    for i, row in enumerate(selected):
        result.append(row | {'query_condition': GENERIC_QUERY, 'original_L1_query_condition': None,
            'query_source': 'fixed historical generic request; not a human query annotation',
            'annotation_duration': row['duration'], 'shard': i % 4, 'reuse_tg': False,
            'qa_source': str(baseline / 'cases' / row['key']),
            'qa_input_source': str(baseline / 'inputs' / row['key']),
            'L1_reused_pilot': bool(row['reuse'])})
    return result


def check_plan(spec):
    rows = spec['cases']
    if (len(rows) != 1888 or len({r['key'] for r in rows}) != 1888
            or len({r['source_video'] for r in rows}) != 1888
            or any(r['dataset'] != 'mrhisum' or r['query_condition'] != GENERIC_QUERY
                   or r['query'] != GENERIC_QUERY or r['grid_seconds'] != 1 or r['reuse_tg']
                   or r['duration'] != r['annotation_duration'] or r['shard'] != i % 4
                   for i, r in enumerate(rows))):
        raise ValueError('Mr.HiSum frozen generic query, input scope, or grid changed')
    expected = {'total_cases': 1888, 'reused_cases': 0, 'formal_new_questions': 1888,
        'cache_diagnostic_new_questions': 3776, 'max_attempts': 5664,
        'max_attempts_per_shard': [1416] * 4, 'max_logical_input_tokens': 139198464,
        'max_worker_starts': 4, 'max_concurrent_gpus': 4, 'max_worker_seconds': 7200,
        'max_gpu_seconds': 28800, 'retries': 0, 'generated_tokens': 0,
        'context': 24576, 'execution_authorized': True}
    if any(spec.get(k) != v for k, v in expected.items()):
        raise ValueError('Independent full-Mr.HiSum budget or authorization changed')


def load_qa_scores(row):
    from .evaluate_l1 import validate_dense

    folder = Path(row['qa_source'])
    receipt = read(folder / 'complete.json')
    if receipt['status'] != 'complete' or file_digest(folder / 'dense.json') != receipt['files']['dense.json']:
        raise ValueError('Frozen original-L1 prediction changed')
    return validate_dense(read(folder / 'dense.json'), row['duration'], 1)


def prepare(root, baseline, reference):
    if os.environ.get('CUDA_VISIBLE_DEVICES') != '':
        raise RuntimeError('CPU-only preparation required')
    root.mkdir(parents=True, exist_ok=False)
    old, native = read(baseline / 'scope.json'), read(reference / 'scope.json')
    protected = {}
    for source in (baseline, reference):
        receipt = read(source / 'complete.json')
        if receipt['status'] != 'complete' or file_digest(source / 'results.json') != receipt['results_sha256']:
            raise ValueError('Source run is not completed with unchanged predictions')
        for name in ('scope.json', 'complete.json', 'results.json'):
            tg_full.protect(source / name, protected)
    fields = ('model', 'model_manifest_sha256', 'model_revision', 'vendor', 'upstream_commit',
              'fps', 'max_frames', 'visual_tokens', 'context', 'window_seconds', 'max_pts_drift_seconds')
    if any(old[k] != native[k] for k in fields):
        raise ValueError('Original L1 and native TG model/input contracts differ')
    rows = transfer_rows(old['cases'], baseline)
    for row in rows:
        folder = root / 'inputs' / row['key']
        folder.mkdir(parents=True)
        for name in ('input.json', 'cpu_complete.json'):
            source = Path(row['qa_input_source']) / name
            tg_full.protect(source, protected)
            shutil.copy2(source, folder / ('reference_cpu_complete.json' if name == 'cpu_complete.json' else name))
        record = read(folder / 'input.json')
        receipt = read(folder / 'reference_cpu_complete.json')
        if (file_digest(folder / 'input.json') != receipt['files']['input.json']
                or record['target_duration'] != row['duration']
                or math.ceil(record['sampled_duration']) != row['duration']):
            raise ValueError('Original Mr.HiSum timeline/hash does not cover its native one-second grid')
        project_curve([0.] * len(record['score_bounds']), record['score_bounds'], row['duration'], step=1)
        load_qa_scores(row)
        for name in ('dense.json', 'complete.json'):
            tg_full.protect(Path(row['qa_source']) / name, protected)
        tg_full.protect(Path(row['historical_prediction']), protected)
    exclusions = read(baseline / 'excluded_media.json')
    excluded_ids = {r['vid'] for r in exclusions['excluded']}
    if (exclusions['official_test'] != 2000 or exclusions['available_test'] != 1888
            or len(excluded_ids) != 112 or excluded_ids & {r['vid'] for r in rows}):
        raise ValueError('Official-test coverage changed')
    tg_full.protect(baseline / 'excluded_media.json', protected)
    shutil.copy2(baseline / 'excluded_media.json', root / 'excluded_media.json')
    spec = {k: old[k] for k in fields} | {
        'version': 'native_TG_full_MrHiSum1888_20261113_v1', 'client_date': '2026-11-13',
        'authorization': 'User: 那同样的方法在MRhisums上也全量测试一下', 'execution_authorized': True,
        'cases': rows, 'baseline_root': str(baseline), 'reference_TG_root': str(reference),
        'budget_owner': 'Independent Mr.HiSum TG full available test; all old budgets remain separate',
        'total_cases': 1888, 'official_test_cases': 2000, 'unavailable_cases': 112, 'reused_cases': 0,
        'formal_new_questions': 1888, 'cache_diagnostic_new_questions': 3776,
        'max_attempts': 5664, 'max_attempts_per_shard': [1416] * 4,
        'max_logical_input_tokens': 139198464, 'generated_tokens': 0, 'retries': 0,
        'max_worker_starts': 4, 'max_concurrent_gpus': 4, 'max_worker_seconds': 7200,
        'max_gpu_seconds': 28800, 'max_queue_seconds': 21600, 'max_stall_seconds': 900,
        'cpu_timeout_seconds': 900, 'min_free_disk_bytes': 50 * 1024**3,
        'decoder': native['decoder'], 'question_policy': GENERIC_QUERY,
        'score_policy': 'Independent sigmoid TG cells -> overlap-weighted 1s probabilities -> native HD 5s means',
        'tail_policy': 'Real support only; ceil(decoded duration) equals native annotation seconds',
        'label_policy': 'Read saliency labels only after every model worker exits and predictions freeze',
        'failure_policy': 'All failed/unattempted cases stay in the 1888 denominator with zero credit',
        'official_2000_complete_claimed': False, 'L2_L3_run': False, 'grounding_metrics': False,
        'new_sampling_or_value_prompts': False}
    check_plan(spec)
    write_json(root / 'scope.json', spec)
    write_json(root / 'prior_predictions.json', {'files': protected, 'completed_predictions_rerun': 0})
    for name in ('model_manifest.json', 'evaluation_binding.json'):
        shutil.copy2(baseline / name, root / name)
    binding = read(root / 'evaluation_binding.json')
    helper_root = Path(binding['mr_helpers'])
    sources = [helper_root / 'native_metrics_frozen.py', *(helper_root / 'vendor').rglob('*.py')]
    write_json(root / 'metric_sources.json', {str(p): file_digest(p) for p in sources})
    add_vendor(spec['vendor'])
    processor = load_processor(spec['model'])
    tokens, max_tokens = 0, 0
    for i, row in enumerate(rows):
        folder = root / 'inputs' / row['key']
        record = read(folder / 'input.json')
        question = grounding_question(row)
        batch = make_batch(processor, record, question, spec['context'])
        if batch['decision_tasks'].tolist() != [0] or batch['score_mask'].sum().item() != record['grid_thw'][0]:
            raise ValueError('TG must score every native time cell, not QA options')
        n = batch['input_ids'].numel()
        write_json(folder / 'tg_contract.json', {'query': question,
            'input_ids_sha256': tensor_digest(batch['input_ids']), 'input_tokens': n,
            'score_mask_sha256': tensor_digest(batch['score_mask']),
            'candidate_count': record['grid_thw'][0], 'old_L1_pixels_required_identical': True})
        tokens += 3 * n
        max_tokens = max(max_tokens, n)
        if i % 100 == 0:
            atomic(root / 'preparation_status.json', {'prepared_contracts': i + 1, 'total': 1888, 'time': time.time()})
    if tokens > spec['max_logical_input_tokens'] or max_tokens > spec['context']:
        raise ValueError('Prepared input exceeds the frozen context/token ceiling')
    write_json(root / 'cpu_contracts.json', {'queries': 1888, 'new_queries': 1888,
        'exact_new_logical_tokens_if_complete': tokens, 'max_input_tokens': max_tokens,
        'new_model_calls': 0, 'gpu_allocations': 0})
    print(json.dumps({'prepared': len(rows), 'calls_planned': 5664, 'logical_tokens': tokens}), flush=True)


def preflight(root):
    if os.environ.get('CUDA_VISIBLE_DEVICES') != '':
        raise RuntimeError('CPU-only preflight required')
    spec = read(root / 'scope.json')
    check_plan(spec)
    rows = spec['cases']
    first = [next(r['key'] for r in rows if r['shard'] == i) for i in range(4)]
    # Metadata only: test the longest existing input without inspecting scores/GT.
    keys = list(dict.fromkeys(first + [max(rows, key=lambda r: r['duration'])['key']]))
    with concurrent.futures.ProcessPoolExecutor(max_workers=4, mp_context=multiprocessing.get_context('spawn')) as pool:
        receipts = list(pool.map(tg_full.prepare_pixels, [str(root)] * len(keys), keys))
    write_json(root / 'preflight.json', {'cases': receipts, 'new_model_calls': 0, 'gpu_allocations': 0,
        'remaining': 'Exact original pixel and PTS hashes required by CPU prefetch before every model call'})


def freeze(root):
    if os.environ.get('CUDA_VISIBLE_DEVICES') != '' or not (root / 'preflight.json').exists():
        raise RuntimeError('CPU preflight must precede source freeze')
    spec = read(root / 'scope.json')
    check_plan(spec)
    tg_full.verify_prior(root)
    original = Path(spec['reference_TG_root']) / 'source_snapshot/highlightjev'
    for name in ('official.py', 'tg_pilot.py', 'run.py'):
        if file_digest(original / name) != file_digest(Path(__file__).parent / name):
            raise ValueError('Native TG model, probability semantics or cache implementation changed')
    for name, sha in read(root / 'model_manifest.json').items():
        if file_digest(Path(spec['model']) / name) != sha:
            raise ValueError('Frozen VideoJev weights changed')
    target = root / 'source_snapshot/highlightjev'
    target.mkdir(parents=True, exist_ok=False)
    for p in Path(__file__).parent.glob('*.py'):
        shutil.copy2(p, target / p.name)
    names = ('scope.json', 'prior_predictions.json', 'model_manifest.json', 'evaluation_binding.json',
             'cpu_contracts.json', 'preflight.json', 'PROTOCOL.md', 'metric_sources.json', 'cpu_review.json',
             'excluded_media.json')
    files = {name: file_digest(root / name) for name in names}
    for row in spec['cases']:
        for name in ('input.json', 'reference_cpu_complete.json', 'tg_contract.json'):
            p = root / 'inputs' / row['key'] / name
            files[str(p.relative_to(root))] = file_digest(p)
    write_json(root / 'preparation.json', {'files': files,
        'sources': {str(p.relative_to(root)): file_digest(p) for p in target.glob('*.py')},
        'new_model_calls': 0, 'gpu_allocations': 0})


def verify(root):
    for group in ('files', 'sources'):
        for name, sha in read(root / 'preparation.json')[group].items():
            if file_digest(root / name) != sha:
                raise ValueError('Frozen Mr.HiSum TG contract/source changed: ' + name)
    spec = read(root / 'scope.json')
    check_plan(spec)
    add_vendor(spec['vendor'])
    return spec


def worker(root, index):
    return tg_full.worker(root, index, verify_fn=verify)


def queue(root):
    return tg_full.queue(root, verify_fn=verify, module='highlightjev.tg_mr_full')


def native_metrics(values, gt, cps, summary, helpers):
    import numpy as np

    if values is None:
        return dict.fromkeys(METRICS, 0.)
    if len(values) != len(gt) or not np.isfinite(values).all():
        raise ValueError('Incomplete or nonfinite Mr.HiSum score grid')
    hd, sm = helpers['hd_metrics'](values, gt), helpers['summary_metric'](values, cps, summary)
    return {'mAP50': float(hd['AP50']), 'mAP15': float(hd['AP15']), 'F1': float(sm['F1'])}


def account(root, spec, complete):
    costs, phases = [], {}
    for i in range(4):
        path = root / f'shard_{i}/requests.jsonl'
        counts, tokens, started, terminal = Counter(), 0, set(), set()
        if path.exists():
            for line in path.read_text().splitlines():
                event = json.loads(line)
                counts[event['status']] += 1
                attempt = event['attempt']
                if event['status'] == 'started':
                    if attempt in started:
                        raise ValueError('Duplicate request reservation')
                    started.add(attempt)
                    tokens += event['input_tokens']
                elif event['status'] in ('complete', 'failed'):
                    if attempt not in started or attempt in terminal:
                        raise ValueError('Duplicate or unreserved completed/failed call')
                    terminal.add(attempt)
                if event['status'] == 'complete':
                    p = phases.setdefault(event['phase'], {'count': 0, 'seconds': 0.})
                    p['count'] += 1
                    p['seconds'] += event['seconds']
        if counts['started'] > spec['max_attempts_per_shard'][i]:
            raise ValueError('Shard attempt limit exceeded')
        costs.append({'shard': i, 'counts': dict(counts), 'logical_input_tokens': tokens,
            'unfinished_attempts': len(started - terminal),
            'ledger_sha256': file_digest(path) if path.exists() else None})
        receipt = root / f'shard_{i}/complete.json'
        if receipt.exists():
            c = read(receipt)
            if (c['attempts'] != counts['started'] or c['successes'] != counts['complete']
                    or c['logical_input_tokens'] != tokens or c['ledger_sha256'] != file_digest(path)):
                raise ValueError('Shard completion and request ledger disagree')
    attempts = sum(c['counts'].get('started', 0) for c in costs)
    tokens = sum(c['logical_input_tokens'] for c in costs)
    if attempts > spec['max_attempts'] or tokens > spec['max_logical_input_tokens']:
        raise ValueError('Independent experiment budget exceeded')
    if complete and (attempts != 5664 or sum(c['counts'].get('complete', 0) for c in costs) != 5664
            or tokens != read(root / 'cpu_contracts.json')['exact_new_logical_tokens_if_complete']):
        raise ValueError('Full result does not match its frozen call/token contract')
    return costs, phases


def evaluate(root):
    import h5py
    import numpy as np

    from .evaluate_l1 import validate_dense
    from .full_eval import paired_cluster_interval

    if os.environ.get('CUDA_VISIBLE_DEVICES') != '':
        raise RuntimeError('Evaluate on CPU only')
    spec, exits = verify(root), read(root / 'all_workers_exited.json')
    if any(worker_is_alive(root, e) for e in exits['exits'].values()):
        raise ValueError('Wait for every model worker to exit before reading annotations')
    tg_full.verify_prior(root)
    predictions, frozen, diagnostics = {}, {}, {}
    for row in spec['cases']:
        key = row['key']
        folder = root / 'cases' / key
        if not (folder / 'complete.json').exists():
            predictions[key] = None
            continue
        for name, sha in read(folder / 'complete.json')['files'].items():
            if file_digest(folder / name) != sha:
                raise ValueError('Completed TG prediction changed')
            frozen[str(folder / name)] = sha
        pred, dense = read(folder / 'prediction.json'), read(folder / 'dense.json')
        if (pred['question'] != grounding_question(row) or pred['decoder'] != spec['decoder']
                or dense != project_curve(pred['probabilities'], pred['bounds'], row['duration'], step=1)):
            raise ValueError('HD curve differs from saved independent TG probabilities')
        predictions[key] = validate_dense(dense, row['duration'], 1)
        diagnostics[key] = {'unique_scores': len(set(predictions[key])),
            'all_below_decoder_threshold': pred['all_below_threshold'],
            'cache': read(folder / 'cache_validation.json')}
    missing = [k for k, v in predictions.items() if v is None]
    write_json(root / 'prediction_freeze.json', {'files': frozen, 'failed_or_unattempted': missing,
        'full_denominator': 1888, 'official_denominator': 2000, 'unavailable': 112,
        'all_model_workers_exited_before_annotation_access': True, 'labels_previously_viewed': True})
    costs, phases = account(root, spec, not missing)
    binding = read(root / 'evaluation_binding.json')
    for path, sha in read(root / 'metric_sources.json').items():
        if file_digest(path) != sha:
            raise ValueError('Frozen native metric source changed')
    if file_digest(binding['mr_labels']) != binding['mr_labels_sha256']:
        raise ValueError('Frozen Mr.HiSum annotation file changed')
    loader = importlib.util.spec_from_file_location('highlightjev_mr_tg_native',
        Path(binding['mr_helpers']) / 'native_metrics_frozen.py')
    module = importlib.util.module_from_spec(loader)
    loader.loader.exec_module(module)
    helpers = module._official_helpers()
    helpers['torch'].set_num_threads(2)
    old_result = read(Path(spec['baseline_root']) / 'results.json')['per_case']['mrhisum']
    per_case = {}
    with h5py.File(binding['mr_labels'], 'r') as annotations:
        for row in spec['cases']:
            key, group = row['key'], annotations[row['vid']]
            gt, cps, summary = (np.asarray(group[k][:]) for k in ('gtscore', 'change_points', 'gt_summary'))
            if gt.shape != (row['duration'],) or summary.shape != gt.shape:
                raise ValueError('Mr.HiSum native annotation time domain mismatch')
            historical = read(row['historical_prediction'])
            if historical['vid'] != row['vid']:
                raise ValueError('Historical REZE identity mismatch')
            arms = {'TG_4B': predictions[key], 'L1_QA_4B': load_qa_scores(row),
                'REZE_8B': historical['second_scores'], 'Constant': [.5] * row['duration']}
            item = {arm: native_metrics(v, gt, cps, summary, helpers) for arm, v in arms.items()}
            for arm, old_arm in (('L1_QA_4B', 'L1_4B'), ('REZE_8B', 'REZE_8B'), ('Constant', 'Constant')):
                if any(abs(item[arm][m] - old_result[key][old_arm][m]) > 1e-8 for m in METRICS):
                    raise ValueError('Historical metric reconstruction differs from completed L1 result')
            per_case[key] = item
    arms = ('TG_4B', 'L1_QA_4B', 'REZE_8B', 'Constant')
    hd = {arm: {m: float(np.mean([r[arm][m] for r in per_case.values()])) for m in METRICS} for arm in arms}
    paired = {arm: {m: paired_cluster_interval([per_case[r['key']]['TG_4B'][m]
        - per_case[r['key']][arm][m] for r in spec['cases']], [r['source_video'] for r in spec['cases']])
        for m in METRICS} for arm in arms[1:]}
    result = {'n': 1888, 'completed': 1888 - len(missing), 'official_test': 2000, 'unavailable': 112,
        'official_2000_complete': False, 'units': 'percent', 'hd': hd, 'paired_TG_minus': paired,
        'per_case': per_case, 'diagnostics': diagnostics, 'failures_or_unattempted': missing,
        'new_costs': costs, 'phases': phases, 'worker_lifecycle': exits, 'grounding_metrics': False,
        'completed_predictions_rerun': 0, 'generic_query': GENERIC_QUERY,
        'coverage_adjusted_lower_bound_not_official_full_result': {
            m: v * 1888 / 2000 for m, v in hd['TG_4B'].items()},
        'limits': ['Generic highlight request, not annotated per-video event queries',
            'Same L1 2fps/cap512 pixels; TG probabilities are temporal relevance, not trained highlight probabilities',
            'Historical REZE model/sampling differs; this is not a single-variable comparison',
            'F1 is secondary, uses original native keyshot/15% knapsack and each arm raw score scale',
            'Existing test labels/results previously viewed; do not claim untouched or strict zero-shot test']}
    write_json(root / 'results.json', result)
    lines = ['# VideoJev-4B TG 概率评分：Mr.HiSum 全量可用集结果', '',
        f"完成 {result['completed']}/1888；官方2000条中112条既有不可用记录另列，未称为完整2000条结果。", '',
        '| 方法 | mAP50 | mAP15 | 摘要 F1（次要） |', '|---|---:|---:|---:|']
    for arm, v in hd.items():
        lines.append(f"| {arm} | {v['mAP50']:.4f} | {v['mAP15']:.4f} | {v['F1']:.4f} |")
    lines += ['', f'统一请求：`{GENERIC_QUERY}`；独立sigmoid时间概率按真实覆盖映射1秒，原评价器5秒聚合。',
        '使用全部概率曲线，最终解码区间不参与HD评分；本数据集不计算query grounding定位指标。',
        '原L1像素/PTS/模型一致；QA与TG输出目标不同，历史REZE还存在模型/采样差异。',
        '逐视频指标、完整分母配对置信区间、调用账本和运行成本见 results.json。']
    (root / 'REPORT.md').write_text('\n'.join(lines) + '\n')
    tg_full.verify_prior(root)
    write_json(root / 'complete.json', {'status': 'complete' if not missing else 'partial',
        'completed': result['completed'], 'results_sha256': file_digest(root / 'results.json'),
        'report_sha256': file_digest(root / 'REPORT.md'), 'completed_predictions_rerun': 0})
    print(json.dumps({'completed': result['completed'], 'hd': hd}, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('prepare', 'preflight', 'freeze', 'queue', 'worker', 'evaluate'))
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--baseline', type=Path)
    parser.add_argument('--reference', type=Path)
    parser.add_argument('--shard', type=int)
    args = parser.parse_args()
    if args.action == 'prepare':
        prepare(args.root, args.baseline, args.reference)
    elif args.action == 'worker':
        worker(args.root, args.shard)
    else:
        globals()[args.action](args.root)
