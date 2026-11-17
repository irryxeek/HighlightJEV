"""Mr.HiSum20 L2 transfer: unchanged QA task, one-second grid and native selector."""

import argparse
import concurrent.futures
import json
import multiprocessing
import os
import shutil
from dataclasses import asdict
from pathlib import Path

from . import l2_pilot as base
from .campaign import read
from .contracts import dense_export, digest, file_digest, write_json
from .official import add_vendor, load_processor, make_batch, tensor_digest
from .process_guard import worker_is_alive
from .tg_full import verify_prior
from .tg_pilot import project_curve

VERSION = 'L2_QA_MRHISUM20_20261114_v1'
PRIMARY = base.PRIMARY
REFERENCE = ('TG_single', 'TG5_original_max', 'TG5_M2M4_max', 'TG5_M2M4_mean')
METRICS = ('mAP50', 'mAP15', 'F1')


def fixed_rows(source):
    rows = [r for r in source['cases'] if r['dataset'] == 'mrhisum']
    if (len(rows) != 20 or len({r['vid'] for r in rows}) != 20
            or any(r['grid_seconds'] != 1 or r['original_L1_query_condition'] is not None
                or r['duration'] != r['annotation_duration'] for r in rows)):
        raise ValueError('Require the complete unchanged query-free original Mr.HiSum20')
    return rows


def check_plan(spec):
    if (spec['version'] != VERSION or spec['cases'] != fixed_rows(read(Path(spec['reference_root']) / 'scope.json'))
            or spec['config'] != asdict(base.CONFIG) or not spec['execution_authorized']
            or spec['max_worker_starts'] != 1 or spec['max_concurrent_gpus'] != 1
            or spec['max_worker_seconds'] != 1800 or spec['max_gpu_seconds'] != 1800
            or spec['retries'] != 0 or spec['max_attempts'] > 1000
            or spec['max_logical_input_tokens'] != spec['max_attempts'] * spec['context']):
        raise ValueError('Frozen Mr.HiSum L2 scope or independent budget changed')


def prepare(root, reference, mean_root, protocol):
    if os.environ.get('CUDA_VISIBLE_DEVICES') != '':
        raise RuntimeError('CPU-only preparation required')
    root.mkdir(parents=True, exist_ok=False)
    old = read(reference / 'scope.json')
    rows, protected, plans = fixed_rows(old), {}, {}

    def protect(path):
        protected[str(path)] = file_digest(path)

    for source in (reference, mean_root):
        complete = read(source / 'complete.json')
        if complete['status'] != 'complete' or file_digest(source / 'results.json') != complete['results_sha256']:
            raise ValueError('Old reference must already be complete and immutable')
        for name in ('complete.json', 'results.json'):
            protect(source / name)
    protect(reference / 'scope.json')
    for path in reference.glob('shard_*/requests.jsonl'):
        protect(path)
    qv = Path('/ssd/linyifei/highlightjev/runs/l2_qa_qv20_20261114_v1')
    for name in ('preparation.json', 'results.json', 'complete.json', 'shard_0/requests.jsonl'):
        protect(qv / name)
    from .tg_fusion_analysis import mean_fusion

    for row in rows:
        key, qa = row['key'], Path(row['qa_source'])
        receipt = read(qa / 'complete.json')
        if receipt['status'] != 'complete':
            raise ValueError('Do not rerun incomplete L1')
        for name, expected in receipt['files'].items():
            if file_digest(qa / name) != expected:
                raise ValueError('Old L1 prediction changed')
            protect(qa / name)
        protect(qa / 'complete.json')
        l1 = base.load_l1(qa / 'l1.json')
        if dense_export(l1, row['duration'], 1.) != read(qa / 'dense.json'):
            raise ValueError('Original one-second QA curve does not reconstruct exactly')
        plan = base.plan_questions(row, l1)
        plans[key] = plan
        folder = root / 'inputs' / key
        folder.mkdir(parents=True)
        for name in ('input.json', 'reference_cpu_complete.json'):
            source = reference / 'inputs' / key / name
            protect(source)
            shutil.copy2(source, folder / name)
        curves = {}
        sources = {'TG_single': Path(row['single_tg_source']),
            'TG5_original_max': Path(row['value_tg_source']), 'TG5_M2M4_max': reference / 'cases' / key}
        for arm, source in sources.items():
            done = read(source / 'complete.json')
            if done['status'] != 'complete':
                raise ValueError('Old TG reference is incomplete')
            for name, expected in done['files'].items():
                if file_digest(source / name) != expected:
                    raise ValueError('Old TG source changed')
                protect(source / name)
            protect(source / 'complete.json')
            curves[arm] = [x['score'] for x in read(source / 'dense.json')]
            if len(curves[arm]) != row['duration']:
                raise ValueError('Reference timeline changed')
        pred = read(reference / 'cases' / key / 'prediction.json')
        curves['TG5_M2M4_mean'] = [x['score'] for x in project_curve(
            mean_fusion(pred['dimension_probabilities']), pred['bounds'], row['duration'], 1.)]
        write_json(folder / 'l2_plan.json', plan)
        write_json(folder / 'reference_curves.json', curves)
    fields = ('model', 'model_revision', 'model_manifest_sha256', 'vendor', 'upstream_commit',
        'fps', 'max_frames', 'visual_tokens', 'context', 'max_pts_drift_seconds', 'source_runs')
    formal = sum(p['max_formal_calls'] for p in plans.values())
    diagnostic = sum(p['diagnostic_calls'] for p in plans.values())
    attempts = formal + diagnostic
    spec = {k: old[k] for k in fields} | {'version': VERSION, 'cases': rows,
        'reference_root': str(reference), 'mean_reference_root': str(mean_root), 'config': asdict(base.CONFIG),
        'total_cases': 20, 'reused_cases': 0, 'execution_authorized': True,
        'authorization': 'User: mrhisum上也测试一下',
        'scope_decision': 'Same original Mr.HiSum20, query-free QA L1, original one-second export and KTS 15% summary selector',
        'budget_owner': 'Independent Mr.HiSum L2 pilot; no QV L2 or historical allowances transferred',
        'max_attempts': attempts, 'formal_max': formal, 'diagnostic_max': diagnostic,
        'absolute_attempt_cap': 1000, 'max_logical_input_tokens': attempts * old['context'],
        'max_worker_starts': 1, 'max_concurrent_gpus': 1, 'max_worker_seconds': 1800, 'max_gpu_seconds': 1800,
        'max_queue_seconds': 3600, 'max_stall_seconds': 300, 'min_free_disk_bytes': 30 * 1024**3,
        'retries': 0, 'generated_tokens': 0, 'cached_repeat_tolerance': 1e-5,
        'cross_path_equivalence_claimed': False, 'L1_formal_predictions_rerun': 0,
        'unknown_policy': 'Original QA grade; U wins ties; all unknown exports -1 without fallback',
        'no_L3_new_frames_audio_or_boundary_search': True}
    check_plan(spec)
    write_json(root / 'scope.json', spec)
    shutil.copy2(protocol, root / 'PROTOCOL.md')
    for name in ('model_manifest.json', 'evaluation_binding.json', 'metric_sources.json'):
        protect(reference / name)
        shutil.copy2(reference / name, root / name)
    environment = Path(spec['source_runs']['mrhisum']) / 'evaluation_recovery_v1/environment.json'
    protect(environment)
    write_json(root / 'prior_predictions.json', {'files': protected, 'L1_predictions_rerun': 0})
    add_vendor(spec['vendor'])
    processor = load_processor(spec['model'])
    max_tokens, checks = 0, {}
    for row in rows:
        key = row['key']
        folder = root / 'inputs' / key
        record, plan = read(folder / 'input.json'), plans[key]
        contracts = {}
        for qid, planned in plan['questions'].items():
            question = planned['question']
            batch = make_batch(processor, record, question, spec['context'])
            n = int(batch['input_ids'].numel())
            if batch['decision_tasks'].tolist() != [1] or int(batch['score_mask'].sum()) != len(question['options']):
                raise ValueError('Use the unchanged official QA choice head')
            max_tokens = max(max_tokens, n)
            contracts[qid] = {'question_sha256': digest(question), 'input_ids_sha256': tensor_digest(batch['input_ids']),
                'input_tokens': n, 'option_count': len(question['options'])}
        write_json(folder / 'contracts.json', contracts)
        checks[key] = {'merge_edges': len(plan['merge_question_ids']),
            'max_formal_calls': plan['max_formal_calls'], 'diagnostic_calls': plan['diagnostic_calls'],
            'possible_merged_intervals': len(plan['possible_merged_intervals'])}
    if max_tokens > spec['context']:
        raise ValueError('L2 context budget exceeded')
    write_json(root / 'cpu_contracts.json', {'cases': checks, 'max_input_tokens': max_tokens,
        'max_attempts': attempts, 'max_logical_input_tokens': spec['max_logical_input_tokens'],
        'all_reachable_questions_frozen': True, 'new_model_calls': 0, 'gpu_allocations': 0})
    print(json.dumps({'phase': 'CPU_contracts_complete', 'attempt_limit': attempts, 'max_input_tokens': max_tokens}), flush=True)
    keys = [r['key'] for r in rows if plans[r['key']]['merge_question_ids']]
    with concurrent.futures.ProcessPoolExecutor(max_workers=2, mp_context=multiprocessing.get_context('spawn')) as pool:
        pixels = list(pool.map(base.prepare_l2_pixels, [str(root)] * len(keys), keys))
    write_json(root / 'preflight.json', {'pixel_receipts': pixels, 'all_required_pixels_verified': True,
        'new_model_calls': 0, 'gpu_allocations': 0})
    print(json.dumps({'prepared_cases': len(pixels), 'formal_max': formal, 'diagnostic_max': diagnostic}), flush=True)


def verify(root):
    spec = base.verify(root)
    check_plan(spec)
    return spec


def evaluate(root):
    import numpy as np

    from .full_eval import paired_cluster_interval
    from .tg_mr_full import native_metrics
    from .tg_value_pilot import metric_runtime

    if os.environ.get('CUDA_VISIBLE_DEVICES') != '':
        raise RuntimeError('CPU-only evaluation required')
    spec, exits = verify(root), read(root / 'all_workers_exited.json')
    if any(worker_is_alive(root, x) for x in exits['exits'].values()):
        raise ValueError('Wait for owned workers to exit')
    verify_prior(root)
    curves, missing, events = {}, [], {}
    for row in spec['cases']:
        key, output = row['key'], root / 'cases' / row['key']
        item = {'QA_L1': [x['score'] for x in read(Path(row['qa_source']) / 'dense.json')]}
        if (output / 'complete.json').exists():
            for name, expected in read(output / 'complete.json')['files'].items():
                if file_digest(output / name) != expected:
                    raise ValueError('New L2 prediction changed')
            for arm, name in (('QA_L2_pool', 'pool.json'), ('QA_L2_rescore', 'rescore.json')):
                item[arm] = [x['score'] for x in read(output / name)['dense']]
            events[key] = read(output / 'l2.json')
        else:
            item.update(QA_L2_pool=None, QA_L2_rescore=None)
            missing.append(key)
        item.update(read(root / 'inputs' / key / 'reference_curves.json'))
        curves[key] = item
    write_json(root / 'derived_curves.json', curves)
    write_json(root / 'prediction_freeze.json', {'full_denominator': 20, 'failures_or_unattempted': missing,
        'curves_sha256': file_digest(root / 'derived_curves.json'), 'labels_loaded_in_this_evaluation': False,
        'files': {str(p.relative_to(root)): file_digest(p) for p in (root / 'cases').rglob('*.json')}})
    for path, expected in read(root / 'metric_sources.json').items():
        if file_digest(path) != expected:
            raise ValueError('Original evaluator changed')
    binding, _, helpers, h5py, _ = metric_runtime(root)
    if file_digest(binding['mr_labels']) != binding['mr_labels_sha256']:
        raise ValueError('Original Mr.HiSum labels changed')
    reference = read(Path(spec['reference_root']) / 'results.json')
    mean = read(Path(spec['mean_reference_root']) / 'results.json')
    per_case, mechanisms, summaries = {}, {}, {}
    with h5py.File(binding['mr_labels'], 'r') as labels:
        for row in spec['cases']:
            key, group = row['key'], labels[row['vid']]
            gt, cps, summary = (np.asarray(group[k][:]) for k in ('gtscore', 'change_points', 'gt_summary'))
            if gt.shape != (row['duration'],):
                raise ValueError('Original native timeline changed')
            per_case[key] = {a: native_metrics(v, gt, cps, summary, helpers) for a, v in curves[key].items()}
            controls = {'QA_L1': reference['per_case'][key]['QA5'],
                **{a: reference['per_case'][key][a] for a in REFERENCE if a != 'TG5_M2M4_mean'},
                'TG5_M2M4_mean': mean['per_case'][key]['TG5_mean']}
            if any(abs(per_case[key][a][m] - controls[a][m]) > 1e-8 for a in controls for m in METRICS):
                raise ValueError('Original L1/TG/selector metrics do not reproduce')
            summaries[key] = {a: helpers['summary_metric'](v, cps, summary) for a, v in curves[key].items() if v is not None}
            if key in events:
                record = events[key]
                merged = [e for e in record['events'] if e['interval']['parents']]
                mechanisms[key] = {'pairs_asked': len(record['decisions']),
                    'yes_edges': sum(d['merge'] for d in record['decisions']), 'merged_events': len(merged),
                    'all_unknown_merged_events': sum(e['score'] is None for e in merged),
                    'merged_seconds': sum(e['interval']['end']-e['interval']['start'] for e in merged),
                    'changed_seconds': sum(abs(a-b) > 1e-9 for a,b in zip(curves[key]['QA_L1'], curves[key]['QA_L2_rescore'], strict=True)),
                    'summary_selected_seconds': {a: summaries[key][a]['selected_seconds'] for a in PRIMARY},
                    'event_details': [{**e, 'pooled_score': next(p['score'] for p in read(root / 'cases' / key / 'pool.json')['pieces']
                        if p['id'] == e['interval']['id'])} for e in merged]}
    aggregate = {a: {m: float(np.mean([per_case[r['key']][a][m] for r in spec['cases']])) for m in METRICS}
        for a in PRIMARY + REFERENCE}
    pairs = (('QA_L2_rescore', 'QA_L1'), ('QA_L2_rescore', 'QA_L2_pool'), ('QA_L2_pool', 'QA_L1'))
    paired = {a + '_minus_' + b: {m: paired_cluster_interval([
        per_case[r['key']][a][m] - per_case[r['key']][b][m] for r in spec['cases']],
        [r['source_video'] for r in spec['cases']]) for m in METRICS} for a,b in pairs}
    path = root / 'shard_0/requests.jsonl'
    entries = [json.loads(s) for s in path.read_text().splitlines()] if path.exists() else []
    charged = [e for e in entries if e['status'] == 'started']
    successes = [e for e in entries if e['status'] == 'complete']
    if (len({e['attempt'] for e in charged}) != len(charged)
            or len(charged) > spec['max_attempts'] or any(':L1:' in e['question']['id'] for e in charged)):
        raise ValueError('Attempt budget, uniqueness or no-L1-rerun contract violated')
    tokens = sum(e['input_tokens'] for e in charged)
    if tokens > spec['max_logical_input_tokens']:
        raise ValueError('Independent token budget exceeded')
    cost = {'attempts': len(charged), 'successes': len(successes), 'logical_input_tokens': tokens,
        'formal_attempts': sum(e['phase'] == 'pipeline' for e in charged),
        'diagnostic_attempts': sum(e['phase'] != 'pipeline' for e in charged),
        'ledger_sha256': file_digest(path) if path.exists() else None,
        'gpu_seconds': exits['gpu_seconds'], 'worker_starts': exits['worker_starts'], 'retries': 0}
    if (root / 'shard_0/complete.json').exists():
        done = read(root / 'shard_0/complete.json')
        if any(cost[k] != done[k] for k in ('attempts', 'successes', 'logical_input_tokens', 'ledger_sha256')):
            raise ValueError('Worker receipt and ledger differ')
        cost['peak_allocated_bytes'] = done['peak_allocated_bytes']
    verify_prior(root)
    result = {'status': 'complete' if not missing else 'incomplete', 'n': 20, 'completed': 20-len(missing),
        'source_videos': 20, 'summary': aggregate, 'paired': paired, 'per_case': per_case,
        'mechanisms': mechanisms, 'summary_masks': summaries, 'cost': cost,
        'failures_or_unattempted': missing, 'old_files_unchanged': len(read(root / 'prior_predictions.json')['files']),
        'L1_predictions_rerun': 0, 'limits': ['Previously viewed fixed Mr.HiSum20; not the full 1888 available test videos',
            'Original query-free five-QA L1; TG is separate reference, not a mixed-scale L2 contrast',
            'Original one-second grid, native 5-second HD means and unchanged KTS 15% knapsack',
            'Event-constant export; no L3, new observation, audio or boundary search',
            'Failed/unattempted L2 cases retain full denominator with zero metric credit']}
    write_json(root / 'results.json', result)
    text = ['# L2 Mr.HiSum20：结果', '', '| 方法 | mAP50 | mAP15 | F1 |', '|---|---:|---:|---:|']
    for arm, values in aggregate.items():
        text.append('| ' + arm + ' | ' + ' | '.join(f'{values[m]:.4f}' for m in METRICS) + ' |')
    text += ['', f"完成 {result['completed']}/20；新增 {cost['attempts']} 次尝试，GPU {cost['gpu_seconds']:.6f} 秒；旧 L1 未重跑。",
        '', '主对照为原 QA→L2；TG 单列参考。完整逐例、失败分母、配对区间与选片掩码见 results.json。']
    (root / 'REPORT.md').write_text('\n'.join(text) + '\n')
    write_json(root / 'complete.json', {'status': result['status'], 'completed': result['completed'],
        'results_sha256': file_digest(root / 'results.json'), 'attempts': cost['attempts'],
        'gpu_seconds': cost['gpu_seconds'], 'L1_predictions_rerun': 0})
    print(json.dumps({'completed': result['completed'], 'summary': aggregate, 'cost': cost}), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=('prepare', 'freeze', 'queue', 'worker', 'evaluate'))
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--reference', type=Path)
    parser.add_argument('--mean-root', type=Path)
    parser.add_argument('--protocol', type=Path)
    parser.add_argument('--shard', type=int, default=0)
    args = parser.parse_args()
    if args.command == 'prepare':
        prepare(args.root, args.reference, args.mean_root, args.protocol)
    elif args.command == 'freeze':
        base.freeze(args.root)
    elif args.command == 'queue':
        from .tg_full import queue
        queue(args.root, verify_fn=verify, module='highlightjev.l2_mr_pilot')
    elif args.command == 'worker':
        base.worker(args.root, args.shard, verify_fn=verify)
    else:
        evaluate(args.root)
