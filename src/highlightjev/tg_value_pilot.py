"""Frozen QV20/Mr.HiSum20 five-dimensional native TG pilot; unchanged inputs and selectors."""

import argparse
import concurrent.futures
import importlib.util
import json
import multiprocessing
import os
import shutil
import sys
import time
import traceback
from collections import Counter
from pathlib import Path

from . import tg_full
from .campaign import atomic, read
from .contracts import DIMENSIONS, file_digest, write_json
from .official import add_vendor, load_processor, make_batch, tensor_digest
from .process_guard import worker_is_alive
from .tg_pilot import TGBackend, independent_probabilities, project_curve

VALUE_DESCRIPTIONS = {
    'outcome': 'a key step changes how the main event unfolds, an important result becomes visible, '
        'or a clear turning point occurs. Mere preparation, repetition, or an uncompleted attempt does not '
        'establish an outcome; an important failure can still qualify',
    'information': 'visible information reveals a key answer, explains a necessary step, enables a meaningful '
        'comparison, or substantially changes understanding of the event. Identity, logos, branding, '
        'or the setting alone are not key new information',
    'affect': 'a reaction clearly attributable to the event is sustained, intense, or forms an emotional '
        'climax. A polite smile or routine reaction alone does not establish high emotional contribution',
    'kinetic': 'a key action, outstanding execution, notable difficulty, or an action climax makes a '
        'substantial contribution to the event. Routine movement, preparation, or repetition alone does not qualify',
    'sensory': 'a striking, unusual, event-relevant visual presentation or meaningful visual change is itself '
        'a key reason to keep the moment. Ordinary clear footage or a decorative change alone does not qualify',
}


def value_questions(row):
    if row['dataset'] == 'qv':
        query = row['query']
        if not isinstance(query, str) or not query.strip() or '<|' in query:
            raise ValueError('Expected the frozen original QV request')
        condition = f'Within moments satisfying the user request {json.dumps(query, ensure_ascii=False)}, '
    elif row['dataset'] == 'mrhisum':
        condition = 'Within this video, '
    else:
        raise ValueError('Unsupported frozen dataset')
    return [{'id': f"{row['key']}:TG5:{d}", 'task': 'grounding',
        'query': condition + 'locate highlight moments where ' + VALUE_DESCRIPTIONS[d]
        + '. Assess contribution in the context of the main event, not mere presence or topic relevance. '
          'Use visible evidence; do not infer unheard speech or audio.'} for d in DIMENSIONS]


def fuse_max(curves):
    if set(curves) != set(DIMENSIONS):
        raise ValueError('All five native TG dimensions are required')
    n = len(curves[DIMENSIONS[0]])
    checked = [independent_probabilities(curves[d], n) for d in DIMENSIONS]
    return [max(values) for values in zip(*checked, strict=True)]


def cache_checks(first, repeated, fresh, stats):
    fuse_max(first)
    fuse_max(repeated)
    fuse_max(fresh)
    errors = {d: max(abs(a - b) for a, b in zip(first[d], repeated[d], strict=True)) for d in DIMENSIONS}
    return {'cached_gate_passed': max(errors.values()) <= 1e-5 and stats['misses'] == 1 and stats['queries'] == 10,
        'repeat_max_abs_error': errors,
        'fresh_max_abs_error': {d: max(abs(a - b) for a, b in zip(first[d], fresh[d], strict=True)) for d in DIMENSIONS},
        'cross_path_equivalence_claimed': False, 'cache': dict(stats)}


def check_plan(spec, *, descriptions=None):
    rows = spec['cases']
    if (len(rows) != 40 or len({r['key'] for r in rows}) != 40
            or Counter(r['dataset'] for r in rows) != {'qv': 20, 'mrhisum': 20}
            or any(r['shard'] != (0 if r['dataset'] == 'qv' else 1) or r['reuse_tg'] for r in rows)):
        raise ValueError('Expected the complete fixed QV20 and Mr.HiSum20 scope')
    expected = {'total_cases': 40, 'reused_cases': 0, 'max_attempts': 600, 'max_attempts_per_shard': [300, 300],
        'formal_new_questions': 200, 'diagnostic_new_questions': 400, 'max_logical_input_tokens': 14745600,
        'context': 24576, 'generated_tokens': 0, 'retries': 0, 'max_worker_starts': 2,
        'max_concurrent_gpus': 2, 'max_worker_seconds': 900, 'max_gpu_seconds': 1800,
        'execution_authorized': True, 'fusion': 'native_cell_max_then_original_grid_projection'}
    if any(spec.get(k) != v for k, v in expected.items()):
        raise ValueError('Frozen independent pilot budget or fusion changed')
    if spec['value_descriptions'] != (VALUE_DESCRIPTIONS if descriptions is None else descriptions):
        raise ValueError('Frozen value queries changed')


def prepare(root, qv_source, mr_source):
    if os.environ.get('CUDA_VISIBLE_DEVICES') != '':
        raise RuntimeError('CPU-only preparation required')
    root.mkdir(parents=True, exist_ok=False)
    rows, protected, specs = [], {}, []
    for index, source in enumerate((qv_source, mr_source)):
        spec, complete = read(source / 'scope.json'), read(source / 'complete.json')
        if complete['status'] != 'complete' or file_digest(source / 'results.json') != complete['results_sha256']:
            raise ValueError('A frozen baseline is incomplete or changed')
        specs.append(spec)
        for name in ('scope.json', 'complete.json', 'results.json'):
            tg_full.protect(source / name, protected)
        if index == 1:
            tg_full.protect(source / 'evaluation_recovery_v1/environment.json', protected)
        for old in spec['cases'][:20]:
            row = old | {'shard': index, 'reuse_tg': False, 'single_tg_source': str(source / 'cases' / old['key'])}
            rows.append(row)
            key, folder = row['key'], root / 'inputs' / row['key']
            folder.mkdir(parents=True)
            for name in ('input.json', 'reference_cpu_complete.json'):
                original = source / 'inputs' / key / name
                tg_full.protect(original, protected)
                shutil.copy2(original, folder / name)
            record, reference = read(folder / 'input.json'), read(folder / 'reference_cpu_complete.json')
            if file_digest(folder / 'input.json') != reference['files']['input.json']:
                raise ValueError('Original pixel/PTS reference changed')
            project_curve([0.] * len(record['score_bounds']), record['score_bounds'],
                row['annotation_duration'], row['grid_seconds'])
            for origin in (Path(row['single_tg_source']), Path(row['qa_source'])):
                receipt = read(origin / 'complete.json')
                tg_full.protect(origin / 'complete.json', protected)
                for name, sha in receipt['files'].items():
                    if file_digest(origin / name) != sha:
                        raise ValueError('Existing single-query TG or QA prediction changed')
                    tg_full.protect(origin / name, protected)
    fields = ('model', 'model_revision', 'model_manifest_sha256', 'vendor', 'upstream_commit',
              'fps', 'max_frames', 'visual_tokens', 'context', 'max_pts_drift_seconds')
    if any(specs[0][k] != specs[1][k] for k in fields):
        raise ValueError('QV and Mr.HiSum model/input settings differ')
    spec = {k: specs[0][k] for k in fields} | {
        'version': 'five_value_TG_QV20_Mr20_20261113_v1', 'cases': rows,
        'authorization': 'User: 在QV和Mr.HiSum上小规模测试五维TG，保持输入和选片器不变，与当前单query TG和五维QA对比',
        'execution_authorized': True, 'source_runs': {'qv': str(qv_source), 'mrhisum': str(mr_source)},
        'selection': 'First 20 rows of each existing full frozen manifest, no score/label filtering',
        'total_cases': 40, 'reused_cases': 0, 'formal_new_questions': 200, 'diagnostic_new_questions': 400,
        'max_attempts': 600, 'max_attempts_per_shard': [300, 300], 'max_logical_input_tokens': 14745600,
        'generated_tokens': 0, 'retries': 0, 'max_worker_starts': 2, 'max_concurrent_gpus': 2,
        'max_worker_seconds': 900, 'max_gpu_seconds': 1800, 'max_queue_seconds': 3600,
        'max_stall_seconds': 180, 'min_free_disk_bytes': 50 * 1024**3,
        'value_descriptions': VALUE_DESCRIPTIONS, 'fusion': 'native_cell_max_then_original_grid_projection',
        'max_fusion_reason': 'Same any-one-dimension principle as original five-dimensional QA; no GT weight fitting',
        'selector': 'Original QV HD grid; original Mr.HiSum KTS mean-score knapsack with 15% duration budget',
        'budget_owner': 'Independent five-value TG pilot; no original allowances transferred',
        'failure_policy': 'Zero-credit full 20/20 denominators; preserve failed outputs; stop owned workers, no retries',
        'no_L2_L3_or_rewatch': True, 'known_label_exposure': True}
    check_plan(spec)
    write_json(root / 'scope.json', spec)
    write_json(root / 'prior_predictions.json', {'files': protected, 'completed_predictions_rerun': 0})
    for name in ('model_manifest.json', 'evaluation_binding.json'):
        shutil.copy2(qv_source / name, root / name)
    metric_sources = read(qv_source / 'metric_sources.json') | read(mr_source / 'metric_sources.json')
    write_json(root / 'metric_sources.json', metric_sources)
    add_vendor(spec['vendor'])
    processor, total_tokens, max_tokens = load_processor(spec['model']), 0, 0
    for row in rows:
        folder = root / 'inputs' / row['key']
        record, questions = read(folder / 'input.json'), value_questions(row)
        contracts = []
        for q in questions:
            batch = make_batch(processor, record, q, spec['context'])
            if batch['decision_tasks'].tolist() != [0] or batch['score_mask'].sum().item() != record['grid_thw'][0]:
                raise ValueError('Value query must remain a full native grounding task')
            n = batch['input_ids'].numel()
            contracts.append({'question': q, 'input_tokens': n,
                'input_ids_sha256': tensor_digest(batch['input_ids']),
                'score_mask_sha256': tensor_digest(batch['score_mask'])})
            total_tokens += 3 * n
            max_tokens = max(max_tokens, n)
        write_json(folder / 'tg5_contracts.json', contracts)
    if total_tokens > spec['max_logical_input_tokens'] or max_tokens > spec['context']:
        raise ValueError('Frozen question token/context ceiling exceeded')
    write_json(root / 'cpu_contracts.json', {'videos': 40, 'formal_queries': 200, 'total_attempts': 600,
        'exact_logical_tokens_if_complete': total_tokens, 'max_input_tokens': max_tokens,
        'new_model_calls': 0, 'gpu_allocations': 0})
    print(json.dumps({'cases': len(rows), 'logical_tokens': total_tokens}), flush=True)


def preflight(root):
    if os.environ.get('CUDA_VISIBLE_DEVICES') != '':
        raise RuntimeError('CPU-only preflight required')
    spec = read(root / 'scope.json')
    with concurrent.futures.ProcessPoolExecutor(max_workers=4, mp_context=multiprocessing.get_context('spawn')) as pool:
        receipts = list(pool.map(tg_full.prepare_pixels, [str(root)] * 40, [r['key'] for r in spec['cases']]))
    write_json(root / 'preflight.json', {'cases': receipts, 'all_40_exact_pixels_and_PTS_verified': True,
        'new_model_calls': 0, 'gpu_allocations': 0})


def metric_runtime(root):
    import numpy as np

    spec = read(root / 'scope.json')
    # Reuse the exact existing CPU dependency recovered for the full Mr.HiSum run.
    environment = read(Path(spec['source_runs']['mrhisum']) / 'evaluation_recovery_v1/environment.json')
    for path, sha in environment['h5py_files_sha256'].items():
        if file_digest(path) != sha:
            raise ValueError('Existing h5py dependency changed')
    support = Path(environment['modules']['h5py']['file']).parents[1]
    sys.path.append(str(support))
    import h5py

    binding = read(root / 'evaluation_binding.json')
    sys.path.insert(0, binding['qv_official_source'])
    from standalone_eval import eval as qv

    loader = importlib.util.spec_from_file_location('tg_value_mr_native',
        Path(binding['mr_helpers']) / 'native_metrics_frozen.py')
    module = importlib.util.module_from_spec(loader)
    loader.loader.exec_module(module)
    helpers = module._official_helpers()
    helpers['torch'].set_num_threads(2)
    if helpers['torch'].cuda.is_initialized():
        raise RuntimeError('Metric process must not initialize CUDA')
    return binding, qv, helpers, h5py, np


def metric_preflight(root):
    if os.environ.get('CUDA_VISIBLE_DEVICES') != '':
        raise RuntimeError('CPU-only metrics required')
    _, qv, helpers, h5py, np = metric_runtime(root)
    synthetic = np.linspace(0, 1, 40)
    hd = helpers['hd_metrics'](synthetic, synthetic)
    sm = helpers['summary_metric'](synthetic, np.array([[0, 2], [2, 8], [8, 20], [20, 39]]),
        np.array([1, 1] + [0] * 38))
    write_json(root / 'metric_preflight.json', {'status': 'passed', 'interpreter': sys.executable,
        'h5py': {'file': h5py.__file__, 'version': h5py.__version__}, 'qv_evaluator': qv.__file__,
        'synthetic_AP50': hd['AP50'], 'synthetic_AP15': hd['AP15'], 'synthetic_summary_F1': sm['F1'],
        'real_labels_opened': False, 'cuda_initialized': False, 'new_model_calls': 0})


def freeze(root, *, check_fn=None, extra_names=()):
    if os.environ.get('CUDA_VISIBLE_DEVICES') != '' or not (root / 'metric_preflight.json').exists():
        raise RuntimeError('CPU and metric preflight must precede freeze')
    spec = read(root / 'scope.json')
    (check_fn or check_plan)(spec)
    tg_full.verify_prior(root)
    if not read(root / 'preflight.json')['all_40_exact_pixels_and_PTS_verified']:
        raise ValueError('Missing full input pixel preflight')
    reference = Path(spec['source_runs']['mrhisum']) / 'source_snapshot/highlightjev'
    for name in ('official.py', 'tg_pilot.py', 'run.py'):
        if file_digest(reference / name) != file_digest(Path(__file__).parent / name):
            raise ValueError('Native TG weights/cache/backend implementation changed')
    for name, sha in read(root / 'model_manifest.json').items():
        if file_digest(Path(spec['model']) / name) != sha:
            raise ValueError('Frozen model weights changed')
    target = root / 'source_snapshot/highlightjev'
    target.mkdir(parents=True, exist_ok=False)
    for p in Path(__file__).parent.glob('*.py'):
        shutil.copy2(p, target / p.name)
    names = ('scope.json', 'prior_predictions.json', 'model_manifest.json', 'evaluation_binding.json',
        'metric_sources.json', 'cpu_contracts.json', 'preflight.json', 'metric_preflight.json', 'cpu_review.json', 'PROTOCOL.md') + tuple(extra_names)
    files = {name: file_digest(root / name) for name in names}
    for p in (root / 'inputs').rglob('*.json'):
        files[str(p.relative_to(root))] = file_digest(p)
    write_json(root / 'preparation.json', {'files': files,
        'sources': {str(p.relative_to(root)): file_digest(p) for p in target.glob('*.py')},
        'new_model_calls': 0, 'gpu_allocations': 0})


def verify(root):
    for group in ('files', 'sources'):
        for name, sha in read(root / 'preparation.json')[group].items():
            if file_digest(root / name) != sha:
                raise ValueError('Frozen five-value TG source/input changed: ' + name)
    spec = read(root / 'scope.json')
    check_plan(spec)
    add_vendor(spec['vendor'])
    return spec


def worker(root, index, *, verify_fn=None, questions_fn=None):
    from .full_l1 import release_new_pixels
    from .run import Ledger

    spec = (verify_fn or verify)(root)
    if os.environ.get('CUDA_VISIBLE_DEVICES') != read(root / f'launch_{index}.json')['gpu_uuid']:
        raise RuntimeError('Use the bounded pilot supervisor')
    folder = root / f'shard_{index}'
    folder.mkdir(exist_ok=False)
    import numpy as np
    import torch

    write_json(folder / 'started.json', {'pid': os.getpid(), 'time': time.time()})
    rows = [r for r in spec['cases'] if r['shard'] == index]
    ledger = Ledger(folder / 'requests.jsonl', None, {'max_attempts': 300,
        'max_logical_input_tokens': 300 * spec['context'], 'max_worker_seconds': spec['max_worker_seconds']})
    backend, completed, current, tokens = None, [], None, 0
    try:
        processor = load_processor(spec['model'])
        for row in rows:
            current = row['key']
            atomic(folder / 'progress.json', {'case': current, 'completed': len(completed), 'total': 20,
                'phase': 'input_and_encoding', 'attempts': ledger.attempts, 'time': time.time()})
            inputs, outputs = root / 'inputs' / current, root / 'cases' / current
            outputs.mkdir(parents=True, exist_ok=False)
            record, contracts = read(inputs / 'input.json'), read(inputs / 'tg5_contracts.json')
            if file_digest(inputs / 'pixels.npy') != read(inputs / 'cpu_complete.json')['files']['pixels.npy']:
                raise ValueError('Prepared pixel file changed')
            pixels = torch.from_numpy(np.load(inputs / 'pixels.npy', allow_pickle=False))
            if tensor_digest(pixels) != record['pixels_sha256']:
                raise ValueError('Original pixel tensor changed')
            start = time.monotonic()
            if backend is None:
                backend = TGBackend(spec['model'], processor, record, pixels, spec['context'])
                write_json(folder / 'model_load_receipt.json', backend.load_audit)
            else:
                backend.set_video(record, pixels)
            torch.cuda.synchronize()
            encoding = time.monotonic() - start
            del pixels
            ledger.backend = backend
            questions = (questions_fn or value_questions)(row)
            for q, contract in zip(questions, contracts, strict=True):
                batch, info = backend.cpu_batch(q)
                if (q != contract['question'] or info['input_tokens'] != contract['input_tokens']
                        or tensor_digest(batch['input_ids']) != contract['input_ids_sha256']
                        or tensor_digest(batch['score_mask']) != contract['score_mask_sha256']):
                    raise ValueError('Frozen value-query token contract changed')
            atomic(folder / 'progress.json', {'case': current, 'completed': len(completed), 'total': 20,
                'phase': 'five_value_inference', 'attempts': ledger.attempts, 'time': time.time()})
            with torch.no_grad():
                fresh = {d: ledger(q, 'cache_reference_fresh') for d, q in zip(DIMENSIONS, questions, strict=True)}
                first, logits = {}, {}
                with backend.model.video_cache(max_tokens=spec['context']) as stats:
                    start = time.monotonic()
                    for d, q in zip(DIMENSIONS, questions, strict=True):
                        first[d] = ledger(q, 'pipeline')
                        logits[d] = list(backend.last_logits)
                        write_json(outputs / (d + '_formal.json'), {'question': q, 'logits': logits[d],
                            'probabilities': first[d], 'cache_check_pending': True})
                    formal_seconds = time.monotonic() - start
                    repeated = {d: ledger(q, 'cache_repeat_after_other_dimensions')
                        for d, q in zip(DIMENSIONS, questions, strict=True)}
                    checks = cache_checks(first, repeated, fresh, stats)
                    checks.update(prefix_sha256=backend.prefix_sha256, feature_id=backend.feature_id)
                write_json(outputs / 'cache_validation.json', checks)
                if not checks['cached_gate_passed']:
                    raise ValueError('Multi-query official Cached isolation gate failed')
            fused = fuse_max(first)
            write_json(outputs / 'prediction.json', {'key': current, 'questions': questions,
                'dimension_probabilities': first, 'dimension_logits': logits, 'probabilities': fused,
                'times': record['score_times'], 'bounds': record['score_bounds'], 'fusion': spec['fusion'],
                'encoding_or_load_seconds': encoding, 'formal_seconds_including_ledger': formal_seconds})
            write_json(outputs / 'dense.json', project_curve(fused, record['score_bounds'],
                row['annotation_duration'], row['grid_seconds']))
            names = ['prediction.json', 'dense.json', 'cache_validation.json'] + [d + '_formal.json' for d in DIMENSIONS]
            write_json(outputs / 'complete.json', {'status': 'complete', 'formal_calls': 5, 'diagnostic_calls': 10,
                'files': {name: file_digest(outputs / name) for name in names}})
            release_new_pixels(root, current)
            completed.append(current)
            tokens += 3 * sum(c['input_tokens'] for c in contracts)
            ledger.answers.clear()
        if ledger.attempts != 300 or ledger.successes != 300 or ledger.tokens != tokens:
            raise ValueError('Completed shard request/token accounting differs')
        write_json(folder / 'complete.json', {'completed': len(completed), 'attempts': ledger.attempts,
            'successes': ledger.successes, 'logical_input_tokens': ledger.tokens, 'ledger_sha256': file_digest(ledger.path),
            'peak_allocated_bytes': torch.cuda.max_memory_allocated()})
        atomic(folder / 'progress.json', {'phase': 'complete', 'completed': 20, 'total': 20,
            'attempts': ledger.attempts, 'time': time.time()})
    except BaseException as exc:
        write_json(folder / 'failure.json', {'case': current, 'error': repr(exc), 'traceback': traceback.format_exc(),
            'completed': len(completed), 'attempts': ledger.attempts, 'logical_input_tokens': ledger.tokens, 'retry': False})
        raise


def queue(root):
    return tg_full.queue(root, verify_fn=verify, module='highlightjev.tg_value_pilot')


def evaluate(root):
    from .evaluate_l1 import validate_dense
    from .full_eval import paired_cluster_interval
    from .tg_mr_full import load_qa_scores as mr_qa_scores
    from .tg_mr_full import native_metrics

    if os.environ.get('CUDA_VISIBLE_DEVICES') != '':
        raise RuntimeError('CPU-only evaluation required')
    spec, exits = verify(root), read(root / 'all_workers_exited.json')
    if any(worker_is_alive(root, e) for e in exits['exits'].values()):
        raise ValueError('Evaluate only after all model workers exit')
    tg_full.verify_prior(root)
    frozen, predictions, missing = {}, {}, []
    for row in spec['cases']:
        key, directory = row['key'], root / 'cases' / row['key']
        if not (directory / 'complete.json').exists():
            predictions[key] = None
            missing.append(key)
            continue
        for name, sha in read(directory / 'complete.json')['files'].items():
            if file_digest(directory / name) != sha:
                raise ValueError('Completed value-TG output changed')
            frozen[str(directory / name)] = sha
        pred, dense = read(directory / 'prediction.json'), read(directory / 'dense.json')
        if (pred['questions'] != value_questions(row) or pred['probabilities'] != fuse_max(pred['dimension_probabilities'])
                or dense != project_curve(pred['probabilities'], pred['bounds'], row['annotation_duration'], row['grid_seconds'])):
            raise ValueError('Frozen fusion or export contract differs')
        predictions[key] = {'TG5_max': validate_dense(dense, row['annotation_duration'], row['grid_seconds']),
            **{d: [c['score'] for c in project_curve(pred['dimension_probabilities'][d], pred['bounds'],
                row['annotation_duration'], row['grid_seconds'])] for d in DIMENSIONS}}
    write_json(root / 'prediction_freeze.json', {'files': frozen, 'failed_or_unattempted': missing,
        'denominators': {'qv': 20, 'mrhisum': 20}, 'all_workers_exited_before_labels': True})
    for path, sha in read(root / 'metric_sources.json').items():
        if file_digest(path) != sha:
            raise ValueError('Original evaluator source changed')
    binding, qv, helpers, h5py, np = metric_runtime(root)
    for dataset in ('qv', 'mr'):
        if file_digest(binding[dataset + '_labels']) != binding[dataset + '_labels_sha256']:
            raise ValueError('Frozen dataset annotation changed')
    qv_labels = {str(r['qid']): r for r in (json.loads(line) for line in Path(binding['qv_labels']).read_text().splitlines())}
    previous = {ds: read(Path(source) / 'results.json') for ds, source in spec['source_runs'].items()}
    per_case, score_shapes = {}, {}
    arms = ('TG5_max', 'TG_single', 'QA5') + tuple(DIMENSIONS)
    with h5py.File(binding['mr_labels'], 'r') as labels:
        for row in spec['cases']:
            key, dataset = row['key'], row['dataset']
            curves = predictions[key] or dict.fromkeys(('TG5_max',) + tuple(DIMENSIONS))
            curves['TG_single'] = validate_dense(read(Path(row['single_tg_source']) / 'dense.json'),
                row['annotation_duration'], row['grid_seconds'])
            curves['QA5'] = tg_full.load_qa_scores(row) if dataset == 'qv' else mr_qa_scores(row)
            metrics, shape = {}, {}
            if dataset == 'qv':
                label = qv_labels[str(row['qid'])]
                if label['query'] != row['query'] or label['vid'] != row['vid'] or label['duration'] != row['annotation_duration']:
                    raise ValueError('QV annotation identity differs')
                truth = qv.mk_gt_scores(label) >= 4
                for arm in arms:
                    v = curves[arm]
                    metrics[arm] = {'VeryGood_mAP': 0., 'VeryGood_Hit1': 0.} if v is None else {
                        'VeryGood_mAP': 100 * float(np.mean([qv.compute_ap_from_tuple((0, j, truth[:, j], np.asarray(v)))[2]
                            for j in range(3)])), 'VeryGood_Hit1': 100 * float(truth[int(np.argmax(v))].max())}
            else:
                group = labels[row['vid']]
                gt, cps, summary = (np.asarray(group[k][:]) for k in ('gtscore', 'change_points', 'gt_summary'))
                if gt.shape != (row['duration'],):
                    raise ValueError('Mr.HiSum native timeline differs')
                metrics = {arm: native_metrics(curves[arm], gt, cps, summary, helpers) for arm in arms}
            for arm, values in curves.items():
                if values is not None:
                    shape[arm] = {'mean': float(np.mean(values)), 'std': float(np.std(values)),
                        'min': float(min(values)), 'max': float(max(values)), 'unique': len(set(values))}
            old = previous[dataset]['per_case'][key]
            if dataset == 'qv':
                old = old['hd']
            for arm, baseline in (('TG_single', 'TG_4B'), ('QA5', 'L1_QA_4B')):
                if any(abs(value - old[baseline][metric]) > 1e-8 for metric, value in metrics[arm].items()):
                    raise ValueError('Frozen baseline metric reconstruction changed')
            per_case[key], score_shapes[key] = metrics, shape
    summaries, paired = {}, {}
    for dataset in ('qv', 'mrhisum'):
        rows = [r for r in spec['cases'] if r['dataset'] == dataset]
        metric_names = list(per_case[rows[0]['key']]['TG5_max'])
        summaries[dataset] = {arm: {m: float(np.mean([per_case[r['key']][arm][m] for r in rows]))
            for m in metric_names} for arm in arms}
        paired[dataset] = {arm: {m: paired_cluster_interval([per_case[r['key']]['TG5_max'][m]
            - per_case[r['key']][arm][m] for r in rows], [r['source_video'] for r in rows])
            for m in metric_names} for arm in ('TG_single', 'QA5')}
    costs, phases = [], {}
    for i in range(2):
        p = root / f'shard_{i}/requests.jsonl'
        records = [json.loads(line) for line in p.read_text().splitlines()] if p.exists() else []
        counts = Counter(r['status'] for r in records)
        tokens = sum(r['input_tokens'] for r in records if r['status'] == 'started')
        if counts['started'] > 300 or tokens > 300 * spec['context']:
            raise ValueError('Independent pilot budget exceeded')
        for event in records:
            if event['status'] == 'complete':
                item = phases.setdefault(event['phase'], {'count': 0, 'seconds': 0.})
                item['count'] += 1
                item['seconds'] += event['seconds']
        costs.append({'shard': i, 'counts': dict(counts), 'logical_input_tokens': tokens,
            'ledger_sha256': file_digest(p) if p.exists() else None})
    if not missing and (sum(c['counts'].get('complete', 0) for c in costs) != 600
            or sum(c['logical_input_tokens'] for c in costs) != read(root / 'cpu_contracts.json')['exact_logical_tokens_if_complete']):
        raise ValueError('Complete pilot call/token accounting differs')
    result = {'completed': 40 - len(missing), 'denominators': {'qv': 20, 'mrhisum': 20},
        'summary': summaries, 'paired_TG5_minus': paired, 'per_case': per_case, 'score_shapes': score_shapes,
        'failures_or_unattempted': missing, 'new_costs': costs, 'phases': phases, 'worker_lifecycle': exits,
        'completed_old_predictions_rerun': 0, 'fusion': spec['fusion'],
        'limits': ['Previously viewed development subsets; not full-set or unseen-test conclusions',
            'Five value-query match probabilities are not calibrated 0-5 strength judgments and have no explicit U',
            'Max fusion can change score distribution and summary selection; F1 alone is not proof of value understanding',
            'Per-dimension metrics are diagnostic; do not select a winning dimension or fit weights on these results']}
    write_json(root / 'results.json', result)
    report = ['# 五维TG小规模测试：QV20与Mr.HiSum20', '', '固定旧输入、模型、官方Cached及原选片器。', '',
        '| 范围／指标 | 五维TG max | 单query TG | 五维QA |', '|---|---:|---:|---:|']
    for dataset, summary in summaries.items():
        for metric in summary['TG5_max']:
            report.append(f"| {dataset} / {metric} | {summary['TG5_max'][metric]:.4f} | "
                f"{summary['TG_single'][metric]:.4f} | {summary['QA5'][metric]:.4f} |")
    report += ['', '完整样本与失败分母均保留。所有旧对照只复用，不重跑。',
        '逐维成绩、配对区间、概率曲线及成本见results.json；本小样本结果不能直接推广为全量收益。']
    (root / 'REPORT.md').write_text('\n'.join(report) + '\n')
    tg_full.verify_prior(root)
    write_json(root / 'complete.json', {'status': 'complete' if not missing else 'partial',
        'completed': result['completed'], 'results_sha256': file_digest(root / 'results.json'),
        'report_sha256': file_digest(root / 'REPORT.md'), 'old_predictions_rerun': 0})
    print(json.dumps({'completed': result['completed'], 'summary': summaries}, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('prepare', 'preflight', 'metric_preflight', 'freeze', 'worker', 'queue', 'evaluate'))
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--qv-source', type=Path)
    parser.add_argument('--mr-source', type=Path)
    parser.add_argument('--shard', type=int)
    args = parser.parse_args()
    if args.action == 'prepare':
        prepare(args.root, args.qv_source, args.mr_source)
    elif args.action == 'worker':
        worker(args.root, args.shard)
    else:
        globals()[args.action](args.root)
