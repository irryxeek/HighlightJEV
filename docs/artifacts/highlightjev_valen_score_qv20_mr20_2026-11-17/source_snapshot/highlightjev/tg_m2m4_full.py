"""Full QV M2/M4 TG continuation; immutable pilot reuse and paired CPU max/mean."""

import argparse
import concurrent.futures
import csv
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
from . import tg_m2m4_pilot as pilot
from .campaign import atomic, read
from .contracts import DIMENSIONS, digest, file_digest, write_json
from .official import add_vendor, load_processor, make_batch, tensor_digest
from .process_guard import worker_is_alive
from .tg_fusion_analysis import mean_fusion
from .tg_pilot import TGBackend, grounding_question, project_curve
from .tg_value_pilot import cache_checks, fuse_max

VERSION = 'm2_m4_TG_full_QV1550_20261114_v1'
ARMS = ('TG_single', 'TG5_M2M4_max', 'TG5_M2M4_mean')


def schedule(rows, reused):
    result = tg_full.assign_shards(rows, reused, 4)
    first = set()
    for row in result:
        shard = row['shard']
        diagnostic = not row['reuse_tg'] and shard not in first
        row.update(cache_diagnostic=diagnostic, formal_questions=0 if row['reuse_tg'] else 5,
                   new_attempts=0 if row['reuse_tg'] else 15 if diagnostic else 5)
        if diagnostic:
            first.add(shard)
    return result


def check_plan(spec):
    rows = spec['cases']
    keys = [r['key'] for r in rows]
    reused = {r['key'] for r in rows if r['reuse_tg']}
    if (len(rows) != 1550 or len(set(keys)) != 1550 or len(reused) != 20
            or any(r['dataset'] != 'qv' or r['query_condition'] != r['query'] for r in rows)
            or schedule(rows, reused) != rows):
        raise ValueError('Full frozen QV order/reuse/scheduling changed')
    expected = {'version': VERSION, 'total_cases': 1550, 'reused_cases': 20,
        'formal_new_questions': 7650, 'diagnostic_new_questions': 40, 'max_attempts': 7690,
        'max_attempts_per_shard': [1925, 1925, 1920, 1920],
        'context': 24576, 'max_logical_input_tokens': 7690 * 24576,
        'max_worker_starts': 4, 'max_concurrent_gpus': 4, 'max_worker_seconds': 7200,
        'max_gpu_seconds': 28800, 'generated_tokens': 0, 'retries': 0,
        'execution_authorized': True, 'fusion': 'native_cell_max_then_original_grid_projection',
        'reported_fusions': ['max', 'arithmetic_mean'], 'prompt_spec': pilot.prompt_spec(),
        'prompt_sha256': digest(pilot.prompt_spec())}
    if any(spec.get(k) != v for k, v in expected.items()):
        raise ValueError('Frozen independent full-QV budget/prompt/fusion changed')


def completed_source(root):
    receipt = read(root / 'complete.json')
    if receipt['status'] != 'complete' or receipt['results_sha256'] != file_digest(root / 'results.json'):
        raise ValueError('Source is incomplete or changed')
    return read(root / 'scope.json')


def protect_receipt(folder, protected):
    receipt = read(folder / 'complete.json')
    tg_full.protect(folder / 'complete.json', protected)
    for name, sha in receipt['files'].items():
        if file_digest(folder / name) != sha:
            raise ValueError('Source prediction changed: ' + str(folder / name))
        protected[str(folder / name)] = sha
    return receipt


def prepare(root, baseline, small, mean_reference):
    if os.environ.get('CUDA_VISIBLE_DEVICES') != '':
        raise RuntimeError('Explicit CPU-only preparation required')
    old, value = completed_source(baseline), completed_source(small)
    pilot.verify(small)
    tg_full.verify_prior(small)
    tg_full.verify(baseline)
    tg_full.verify_prior(baseline)
    mean_receipt = read(mean_reference / 'complete.json')
    if (mean_receipt['status'] != 'complete'
            or mean_receipt['results_sha256'] != file_digest(mean_reference / 'results.json')):
        raise ValueError('Previous offline mean reference changed')
    small_rows = [r for r in value['cases'] if r['dataset'] == 'qv']
    if [r['key'] for r in old['cases'][:20]] != [r['key'] for r in small_rows]:
        raise ValueError('Completed M2/M4 QV20 does not match the original manifest prefix')
    fields = ('model', 'model_revision', 'model_manifest_sha256', 'vendor', 'upstream_commit',
              'fps', 'max_frames', 'visual_tokens', 'context', 'max_pts_drift_seconds')
    if any(old[k] != value[k] for k in fields):
        raise ValueError('Full/pilot model or input settings differ')
    root.mkdir(parents=True, exist_ok=False)
    protected = dict(read(small / 'prior_predictions.json')['files'])
    protected.update(read(baseline / 'prior_predictions.json')['files'])
    for origin in (baseline, small, mean_reference):
        for p in origin.rglob('*'):
            if p.is_file() and '__pycache__' not in p.parts and p.suffix in ('.json', '.jsonl', '.py', '.md', '.log', '.csv'):
                tg_full.protect(p, protected)
    reused = {r['key'] for r in small_rows}
    rows = schedule([r | {'single_tg_source': str(baseline / 'cases' / r['key'])} for r in old['cases']], reused)
    for row in rows:
        key, target = row['key'], root / 'inputs' / row['key']
        target.mkdir(parents=True)
        for name in ('input.json', 'reference_cpu_complete.json'):
            shutil.copy2(baseline / 'inputs' / key / name, target / name)
        record, reference = read(target / 'input.json'), read(target / 'reference_cpu_complete.json')
        if file_digest(target / 'input.json') != reference['files']['input.json']:
            raise ValueError('Frozen original visual input changed')
        project_curve([0.] * len(record['score_bounds']), record['score_bounds'], row['annotation_duration'])
        protect_receipt(baseline / 'cases' / key, protected)
        if row['reuse_tg']:
            source, output = small / 'cases' / key, root / 'cases' / key
            receipt = protect_receipt(source, protected)
            if (file_digest(small / 'inputs' / key / 'input.json') != file_digest(target / 'input.json')
                    or read(source / 'prediction.json')['questions'] != pilot.value_questions(row)
                    or not read(source / 'cache_validation.json')['cached_gate_passed']):
                raise ValueError('Completed M2/M4 case cannot be reused under this contract')
            output.mkdir(parents=True)
            for name in [*receipt['files'], 'complete.json']:
                shutil.copy2(source / name, output / name)
            write_json(output / 'reuse.json', {'source': str(source), 'new_model_calls': 0})
    spec = {k: old[k] for k in fields} | {
        'version': VERSION, 'cases': rows, 'baseline_root': str(baseline), 'pilot_root': str(small),
        'mean_reference_root': str(mean_reference), 'total_cases': 1550, 'reused_cases': 20,
        'authorization': 'User: 用 M2/M4 五维 TG 在 QV 全量上测，同时比较 max 和平均融合，与不加五维对比，已完成不重跑',
        'execution_authorized': True, 'budget_owner': 'New full-QV M2/M4 continuation; no old allowances transferred',
        'formal_new_questions': 7650, 'diagnostic_new_questions': 40, 'max_attempts': 7690,
        'max_attempts_per_shard': [1925, 1925, 1920, 1920], 'max_logical_input_tokens': 7690 * old['context'],
        'generated_tokens': 0, 'retries': 0, 'max_worker_starts': 4, 'max_concurrent_gpus': 4,
        'max_worker_seconds': 7200, 'max_gpu_seconds': 28800, 'max_queue_seconds': 21600,
        'max_stall_seconds': 900, 'cpu_timeout_seconds': 900, 'min_free_disk_bytes': 50 * 1024**3,
        'prompt_spec': pilot.prompt_spec(), 'prompt_sha256': value['prompt_sha256'],
        'fusion': value['fusion'], 'reported_fusions': ['max', 'arithmetic_mean'],
        'cache_policy': 'Fresh5 + Cached formal5 + repeated5 on first new case per shard; otherwise Cached formal5 with structural/prefix checks',
        'cache_repeat_tolerance': 1e-5, 'cross_path_equivalence_claimed': False,
        'label_policy': 'Previously viewed validation set; all predictions frozen before CPU label access',
        'failure_policy': 'Retain every failed/unattempted query with zero metric credit; stop on technical failure, zero retry',
        'sampling': 'Exact original 2fps/cap512 pixels and PTS; 26 audited tails retained',
        'task': 'HD VeryGood mAP and Hit@1 on original 2s grid; no new MR interval decoder or summary selector',
        'no_L2_L3_or_rewatch': True}
    check_plan(spec)
    write_json(root / 'scope.json', spec)
    write_json(root / 'prior_predictions.json', {'files': protected, 'completed_predictions_rerun': 0})
    for name in ('model_manifest.json', 'evaluation_binding.json', 'metric_sources.json'):
        shutil.copy2(baseline / name, root / name)
    add_vendor(spec['vendor'])
    processor = load_processor(spec['model'])
    markers = [processor.tokenizer.convert_tokens_to_ids(s) for s in ('<|vision_end|>', '<|video_pad|>')]
    tokens, maximum = 0, 0
    per_shard_tokens = [0] * 4
    for i, row in enumerate(rows):
        target = root / 'inputs' / row['key']
        record = read(target / 'input.json')
        original = make_batch(processor, record, grounding_question(row), spec['context'])
        old_contract = read(baseline / 'inputs' / row['key'] / 'tg_contract.json')
        if tensor_digest(original['input_ids']) != old_contract['input_ids_sha256']:
            raise ValueError('Original single TG input changed')
        prefix = pilot.visual_prefix(original['input_ids'][0].tolist(), *markers)
        contracts = []
        for question in pilot.value_questions(row):
            batch = make_batch(processor, record, question, spec['context'])
            if (batch['decision_tasks'].tolist() != [0]
                    or batch['score_mask'].sum().item() != record['grid_thw'][0]
                    or tensor_digest(batch['score_mask']) != old_contract['score_mask_sha256']
                    or pilot.visual_prefix(batch['input_ids'][0].tolist(), *markers) != prefix):
                raise ValueError('Value TG changed the frozen visual/time prefix or output grid')
            contracts.append({'question': question, 'input_tokens': batch['input_ids'].numel(),
                'input_ids_sha256': tensor_digest(batch['input_ids']),
                'score_mask_sha256': tensor_digest(batch['score_mask']),
                'visual_prefix_sha256': tensor_digest(batch['input_ids'][0, :len(prefix)])})
            maximum = max(maximum, batch['input_ids'].numel())
        if row['reuse_tg']:
            old_contracts = read(small / 'inputs' / row['key'] / 'tg5_contracts.json')
            if any(any(c[k] != old_c[k] for k in c) for c, old_c in zip(contracts, old_contracts, strict=True)):
                raise ValueError('Reused question/input contract changed')
        else:
            count = sum(c['input_tokens'] for c in contracts) * (3 if row['cache_diagnostic'] else 1)
            tokens += count
            per_shard_tokens[row['shard']] += count
        write_json(target / 'tg5_contracts.json', contracts)
        if i % 100 == 0:
            atomic(root / 'preparation_status.json', {'prepared': i + 1, 'total': 1550, 'time': time.time()})
    if tokens > spec['max_logical_input_tokens'] or maximum > spec['context']:
        raise ValueError('Absolute token/context budget exceeded')
    write_json(root / 'cpu_contracts.json', {'cases': 1550, 'reused': 20, 'new_cases': 1530,
        'new_attempts': 7690, 'exact_new_logical_tokens_if_complete': tokens,
        'exact_logical_tokens_per_shard': per_shard_tokens, 'max_input_tokens': maximum,
        'new_model_calls': 0, 'gpu_allocations': 0, 'prompt_matches_completed_pilot': True})
    print(json.dumps({'prepared': 1550, 'reused': 20, 'new_attempts': 7690, 'logical_tokens': tokens}), flush=True)


def freeze(root):
    if os.environ.get('CUDA_VISIBLE_DEVICES') != '' or not (root / 'preflight.json').exists():
        raise RuntimeError('CPU review/preflight required')
    spec = read(root / 'scope.json')
    check_plan(spec)
    tg_full.verify_prior(root)
    for name in ('official.py', 'tg_pilot.py', 'run.py', 'tg_m2m4_pilot.py'):
        if file_digest(Path(spec['pilot_root']) / 'source_snapshot/highlightjev' / name) != file_digest(Path(__file__).parent / name):
            raise ValueError('Completed pilot native backend/prompt source changed')
    for name, sha in read(root / 'model_manifest.json').items():
        if file_digest(Path(spec['model']) / name) != sha:
            raise ValueError('Frozen weights changed')
    target = root / 'source_snapshot/highlightjev'
    target.mkdir(parents=True, exist_ok=False)
    for p in Path(__file__).parent.glob('*.py'):
        shutil.copy2(p, target / p.name)
    names = ('scope.json', 'prior_predictions.json', 'model_manifest.json', 'evaluation_binding.json',
        'metric_sources.json', 'cpu_contracts.json', 'preflight.json', 'PROTOCOL.md', 'cpu_review.json', 'archive_script.py')
    files = {name: file_digest(root / name) for name in names}
    for p in (root / 'cpu_review_sources').glob('*.py'):
        files[str(p.relative_to(root))] = file_digest(p)
    for row in spec['cases']:
        for name in ('input.json', 'reference_cpu_complete.json', 'tg5_contracts.json'):
            path = root / 'inputs' / row['key'] / name
            files[str(path.relative_to(root))] = file_digest(path)
    write_json(root / 'preparation.json', {'files': files,
        'sources': {str(p.relative_to(root)): file_digest(p) for p in target.glob('*.py')},
        'new_model_calls': 0, 'gpu_allocations': 0})


def verify(root):
    for group in ('files', 'sources'):
        for name, sha in read(root / 'preparation.json')[group].items():
            if file_digest(root / name) != sha:
                raise ValueError('Full M2/M4 frozen file changed: ' + name)
    spec = read(root / 'scope.json')
    check_plan(spec)
    add_vendor(spec['vendor'])
    return spec


def cache_audit(first, repeated, fresh, stats):
    if repeated is not None:
        result = cache_checks(first, repeated, fresh, stats)
        result['numerical_repeat_tested'] = True
    else:
        fuse_max(first)
        result = {'cached_gate_passed': stats['misses'] == 1 and stats['queries'] == 5 and stats['hits'] == 4,
            'numerical_repeat_tested': False, 'repeat_max_abs_error': None, 'fresh_max_abs_error': None,
            'cache': dict(stats), 'cross_path_equivalence_claimed': False}
    if not result['cached_gate_passed']:
        raise ValueError('Official Cached isolation/structure check failed')
    return result


def worker(root, index):
    from .full_l1 import release_new_pixels
    from .run import Ledger

    spec = verify(root)
    if os.environ.get('CUDA_VISIBLE_DEVICES') != read(root / f'launch_{index}.json')['gpu_uuid']:
        raise RuntimeError('Use the bounded supervisor')
    folder = root / f'shard_{index}'
    folder.mkdir(exist_ok=False)
    import numpy as np
    import torch

    write_json(folder / 'started.json', {'pid': os.getpid(), 'time': time.time()})
    count = spec['max_attempts_per_shard'][index]
    ledger = Ledger(folder / 'requests.jsonl', None, {'max_attempts': count,
        'max_logical_input_tokens': read(root / 'cpu_contracts.json')['exact_logical_tokens_per_shard'][index],
        'max_worker_seconds': spec['max_worker_seconds']})
    rows = [r for r in spec['cases'] if r['shard'] == index and not r['reuse_tg']]
    backend, completed, current, tokens = None, [], None, 0
    pool = concurrent.futures.ProcessPoolExecutor(max_workers=1, mp_context=multiprocessing.get_context('spawn'))
    try:
        processor = load_processor(spec['model'])
        future = pool.submit(tg_full.prepare_pixels, str(root), rows[0]['key'])
        for i, row in enumerate(rows):
            current = row['key']
            atomic(folder / 'progress.json', {'case': current, 'phase': 'cpu_input', 'completed': len(completed),
                'total': len(rows), 'attempts': ledger.attempts, 'time': time.time()})
            future.result(timeout=spec['cpu_timeout_seconds'])
            if i + 1 < len(rows):
                future = pool.submit(tg_full.prepare_pixels, str(root), rows[i + 1]['key'])
            inputs, outputs = root / 'inputs' / current, root / 'cases' / current
            outputs.mkdir(parents=True, exist_ok=False)
            record, contracts = read(inputs / 'input.json'), read(inputs / 'tg5_contracts.json')
            if file_digest(inputs / 'pixels.npy') != read(inputs / 'cpu_complete.json')['files']['pixels.npy']:
                raise ValueError('Prepared pixel file changed')
            pixels = torch.from_numpy(np.load(inputs / 'pixels.npy', allow_pickle=False))
            if tensor_digest(pixels) != record['pixels_sha256']:
                raise ValueError('Frozen pixel tensor changed')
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
            questions = pilot.value_questions(row)
            for q, c in zip(questions, contracts, strict=True):
                batch, info = backend.cpu_batch(q)
                if (q != c['question'] or info['input_tokens'] != c['input_tokens']
                        or tensor_digest(batch['input_ids']) != c['input_ids_sha256']
                        or tensor_digest(batch['score_mask']) != c['score_mask_sha256']
                        or backend.prefix_sha256 != c['visual_prefix_sha256']):
                    raise ValueError('Frozen prompt/input/prefix differs at inference')
            atomic(folder / 'progress.json', {'case': current, 'phase': 'five_value_inference',
                'completed': len(completed), 'total': len(rows), 'attempts': ledger.attempts, 'time': time.time()})
            with torch.no_grad():
                fresh = {d: ledger(q, 'cache_reference_fresh') for d, q in zip(DIMENSIONS, questions, strict=True)} if row['cache_diagnostic'] else None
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
                        for d, q in zip(DIMENSIONS, questions, strict=True)} if row['cache_diagnostic'] else None
                    checks = cache_audit(first, repeated, fresh, stats)
                    checks.update(prefix_sha256=backend.prefix_sha256, feature_id=backend.feature_id)
                write_json(outputs / 'cache_validation.json', checks)
            fused = fuse_max(first)
            write_json(outputs / 'prediction.json', {'key': current, 'questions': questions,
                'dimension_probabilities': first, 'dimension_logits': logits, 'probabilities': fused,
                'times': record['score_times'], 'bounds': record['score_bounds'], 'fusion': spec['fusion'],
                'encoding_or_load_seconds': encoding, 'formal_seconds_including_ledger': formal_seconds})
            write_json(outputs / 'dense.json', project_curve(fused, record['score_bounds'], row['annotation_duration']))
            names = ['prediction.json', 'dense.json', 'cache_validation.json'] + [d + '_formal.json' for d in DIMENSIONS]
            write_json(outputs / 'complete.json', {'status': 'complete', 'formal_calls': 5,
                'diagnostic_calls': 10 if row['cache_diagnostic'] else 0,
                'files': {name: file_digest(outputs / name) for name in names}})
            release_new_pixels(root, current)
            completed.append(current)
            tokens += sum(c['input_tokens'] for c in contracts) * (3 if row['cache_diagnostic'] else 1)
            ledger.answers.clear()
        if ledger.attempts != count or ledger.successes != count or ledger.tokens != tokens:
            raise ValueError('Complete shard cost mismatch')
        write_json(folder / 'complete.json', {'completed': len(completed), 'keys': completed,
            'attempts': ledger.attempts, 'successes': ledger.successes, 'logical_input_tokens': ledger.tokens,
            'ledger_sha256': file_digest(ledger.path), 'peak_allocated_bytes': torch.cuda.max_memory_allocated()})
        atomic(folder / 'progress.json', {'phase': 'complete', 'completed': len(completed), 'total': len(rows),
            'attempts': ledger.attempts, 'time': time.time()})
    except BaseException as exc:
        write_json(folder / 'failure.json', {'case': current, 'error': repr(exc), 'traceback': traceback.format_exc(),
            'completed': len(completed), 'attempts': ledger.attempts, 'logical_input_tokens': ledger.tokens, 'retry': False})
        raise
    finally:
        pool.shutdown(wait=True, cancel_futures=True)


def summarize(per_case, rows):
    import numpy as np

    from .full_eval import paired_cluster_interval

    metrics = {arm: {m: float(np.mean([per_case[r['key']][arm][m] for r in rows]))
        for m in ('VeryGood_mAP', 'VeryGood_Hit1')} for arm in ARMS}
    pairs = [('TG5_M2M4_max', 'TG_single'), ('TG5_M2M4_mean', 'TG_single'), ('TG5_M2M4_mean', 'TG5_M2M4_max')]
    paired = {a + '_minus_' + b: {m: paired_cluster_interval([
        per_case[r['key']][a][m] - per_case[r['key']][b][m] for r in rows], [r['source_video'] for r in rows])
        for m in ('VeryGood_mAP', 'VeryGood_Hit1')} for a, b in pairs}
    return {'n': len(rows), 'source_videos': len({r['source_video'] for r in rows}), 'metrics': metrics, 'paired': paired}


def evaluate(root):
    import numpy as np

    from .evaluate_l1 import validate_dense

    if os.environ.get('CUDA_VISIBLE_DEVICES') != '':
        raise RuntimeError('Explicit CPU-only post-exit evaluation required')
    spec, exits = verify(root), read(root / 'all_workers_exited.json')
    if any(worker_is_alive(root, e) for e in exits['exits'].values()):
        raise ValueError('Model workers must exit before evaluation')
    tg_full.verify_prior(root)
    derived, frozen, missing, caches = {}, {}, [], {}
    for row in spec['cases']:
        key, folder = row['key'], root / 'cases' / row['key']
        curves = {'TG_single': validate_dense(read(Path(row['single_tg_source']) / 'dense.json'), row['annotation_duration'], 2)}
        if (folder / 'complete.json').exists():
            protect_receipt(folder, frozen)
            pred, record = read(folder / 'prediction.json'), read(root / 'inputs' / key / 'input.json')
            if (pred['questions'] != pilot.value_questions(row) or pred['bounds'] != record['score_bounds']
                    or pred['times'] != record['score_times'] or pred['probabilities'] != fuse_max(pred['dimension_probabilities'])):
                raise ValueError('Completed M2/M4 prediction contract changed')
            maximum = project_curve(fuse_max(pred['dimension_probabilities']), pred['bounds'], row['annotation_duration'])
            if maximum != read(folder / 'dense.json'):
                raise ValueError('Frozen max projection mismatch')
            curves.update(TG5_M2M4_max=validate_dense(maximum, row['annotation_duration'], 2),
                TG5_M2M4_mean=validate_dense(project_curve(mean_fusion(pred['dimension_probabilities']),
                    pred['bounds'], row['annotation_duration']), row['annotation_duration'], 2))
            caches[key] = read(folder / 'cache_validation.json')
            if not caches[key]['cached_gate_passed']:
                raise ValueError('Completed case has a failed cache check')
        else:
            curves.update(TG5_M2M4_max=None, TG5_M2M4_mean=None)
            missing.append(key)
        out = root / 'evaluation' / key
        out.mkdir(parents=True, exist_ok=False)
        write_json(out / 'curves.json', {'curves': curves, 'labels_used_for_fusion': False,
            'fusion': 'All five independent probabilities fused on native cells before original 2s projection',
            'reused_prediction': row['reuse_tg']})
        frozen[str(out / 'curves.json')] = file_digest(out / 'curves.json')
        derived[key] = curves
    write_json(root / 'prediction_freeze.json', {'files': frozen, 'failed_or_unattempted': missing,
        'full_denominator': 1550, 'new_workers_exited': True, 'labels_loaded_in_this_evaluation': False})
    binding = read(root / 'evaluation_binding.json')
    for path, sha in read(root / 'metric_sources.json').items():
        if file_digest(path) != sha:
            raise ValueError('Frozen evaluator changed')
    if file_digest(binding['qv_labels']) != binding['qv_labels_sha256']:
        raise ValueError('Frozen labels changed')
    sys.path.insert(0, binding['qv_official_source'])
    from standalone_eval import eval as qv

    labels = {str(r['qid']): r for r in (json.loads(s) for s in Path(binding['qv_labels']).read_text().splitlines())}
    baseline = read(Path(spec['baseline_root']) / 'results.json')
    old_max = read(Path(spec['pilot_root']) / 'results.json')
    old_mean = read(Path(spec['mean_reference_root']) / 'results.json')
    per_case = {}
    for row in spec['cases']:
        key, label = row['key'], labels[str(row['qid'])]
        if label['vid'] != row['vid'] or label['query'] != row['query'] or label['duration'] != row['annotation_duration']:
            raise ValueError('QV label identity mismatch')
        truth, item = qv.mk_gt_scores(label) >= 4, {}
        for arm, scores in derived[key].items():
            if scores is None:
                item[arm] = {'VeryGood_mAP': 0., 'VeryGood_Hit1': 0.}
            else:
                if len(scores) != len(truth) or not np.isfinite(scores).all():
                    raise ValueError('Nonfinite/incomplete QV score grid')
                item[arm] = {'VeryGood_mAP': 100 * float(np.mean([
                    qv.compute_ap_from_tuple((0, j, truth[:, j], np.asarray(scores)))[2] for j in range(3)])),
                    'VeryGood_Hit1': 100 * float(truth[int(np.argmax(scores))].max())}
        checks = [(item['TG_single'], baseline['per_case'][key]['hd']['TG_4B'])]
        if row['reuse_tg']:
            checks.extend([(item['TG5_M2M4_max'], old_max['per_case'][key]['TG5_M2M4_max']),
                (item['TG5_M2M4_mean'], old_mean['per_case'][key]['TG5_mean'])])
        if any(any(abs(now[m] - before[m]) > 1e-8 for m in now) for now, before in checks):
            raise ValueError('Frozen old per-query metrics do not reproduce')
        per_case[key] = item
    costs, phases = [], {}
    for index in range(4):
        path = root / f'shard_{index}/requests.jsonl'
        counts, tokens = Counter(), 0
        if path.exists():
            for line in path.read_text().splitlines():
                entry = json.loads(line)
                counts[entry['status']] += 1
                if entry['status'] == 'started':
                    tokens += entry['input_tokens']
                    if entry['question']['id'].split(':')[0] in {r['key'] for r in spec['cases'] if r['reuse_tg']}:
                        raise ValueError('An already completed query was rerun')
                if entry['status'] == 'complete':
                    phase = phases.setdefault(entry['phase'], {'count': 0, 'seconds': 0.})
                    phase['count'] += 1
                    phase['seconds'] += entry['seconds']
        receipt = root / f'shard_{index}/complete.json'
        if receipt.exists():
            c = read(receipt)
            if (counts['started'] != c['attempts'] or counts['complete'] != c['successes']
                    or tokens != c['logical_input_tokens'] or file_digest(path) != c['ledger_sha256']):
                raise ValueError('Shard ledger mismatch')
        costs.append({'shard': index, 'counts': dict(counts), 'logical_input_tokens': tokens,
            'ledger_sha256': file_digest(path) if path.exists() else None})
    if not missing and (sum(c['counts'].get('started', 0) for c in costs) != spec['max_attempts']
            or sum(c['logical_input_tokens'] for c in costs) != read(root / 'cpu_contracts.json')['exact_new_logical_tokens_if_complete']):
        raise ValueError('Full cost differs from frozen contracts')
    result = {'n': 1550, 'completed': 1550 - len(missing), 'reused': 20,
        'new_completed': 1530 - len(missing), 'summary': summarize(per_case, spec['cases']),
        'old20': summarize(per_case, [r for r in spec['cases'] if r['reuse_tg']]),
        'new1530': summarize(per_case, [r for r in spec['cases'] if not r['reuse_tg']]),
        'per_case': per_case, 'failures_or_unattempted': missing, 'new_costs': costs, 'phases': phases,
        'worker_lifecycle': exits, 'completed_predictions_rerun': 0,
        'cache': {'completed_checks': len(caches), 'new_numerical_repeat_cases': 4 if not missing else None,
            'numerical_repeat_policy': spec['cache_policy']},
        'old_M2M4_QV20_costs': {'attempts': 300, 'source': spec['pilot_root'],
            'receipt': read(Path(spec['pilot_root']) / 'shard_0/complete.json'),
            'exit': read(Path(spec['pilot_root']) / 'exit_0.json')},
        'limits': ['Previously viewed QV validation set; full20/new1530 split is not an independent holdout',
            'Five queries vs one changes task wording, query count and fusion, not pure value presence alone',
            'Native TG probabilities are query matches, not calibrated value intensity',
            'Visual-only, original 2fps/cap512; no L2/L3, new evidence, rewatch or new selector']}
    write_json(root / 'results.json', result)
    with (root / 'per_case.csv').open('w') as stream:
        writer = csv.writer(stream)
        writer.writerow(['key', 'source_video', 'reused', 'method', 'VeryGood_mAP', 'VeryGood_Hit1'])
        for row in spec['cases']:
            for arm in ARMS:
                m = per_case[row['key']][arm]
                writer.writerow([row['key'], row['source_video'], row['reuse_tg'], arm, m['VeryGood_mAP'], m['VeryGood_Hit1']])
    lines = ['# M2/M4 五维 TG：QVHighlights 全量 max/mean 对比', '',
        f"完成 {result['completed']}/1550，复用20，新增{result['new_completed']}/1530；旧结果重跑0。", '']
    for section, name in [('summary', '全量1550'), ('old20', '原20'), ('new1530', '新增1530')]:
        lines += [f'## {name}', '', '| 方法 | HD VeryGood mAP (%) | Hit@1 (%) |', '|---|---:|---:|']
        for arm in ARMS:
            m = result[section]['metrics'][arm]
            lines.append(f"| {arm} | {m['VeryGood_mAP']:.4f} | {m['VeryGood_Hit1']:.4f} |")
        lines.append('')
    lines += ['同一份五维输出在原生网格取max或等权平均，再用原2秒投影。融合不新增推理。',
        '完整逐query指标、源视频聚类配对区间和成本见 results.json；失败按完整分母零信用报告。',
        '五维规则和概率头未改；没有理由生成、音频、回看、L2/L3。']
    (root / 'REPORT.md').write_text('\n'.join(lines) + '\n')
    tg_full.verify_prior(root)
    write_json(root / 'complete.json', {'status': 'complete' if not missing else 'partial',
        'completed': result['completed'], 'reused': 20, 'new_completed': result['new_completed'],
        'results_sha256': file_digest(root / 'results.json'), 'report_sha256': file_digest(root / 'REPORT.md'),
        'old_files_unchanged': len(read(root / 'prior_predictions.json')['files']), 'completed_predictions_rerun': 0})
    print(json.dumps({'completed': result['completed'], 'summary': result['summary']}, ensure_ascii=False))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('prepare', 'preflight', 'freeze', 'queue', 'worker', 'evaluate'))
    parser.add_argument('--root', required=True, type=Path)
    parser.add_argument('--baseline', type=Path)
    parser.add_argument('--pilot', type=Path)
    parser.add_argument('--mean-reference', type=Path)
    parser.add_argument('--shard', type=int)
    args = parser.parse_args()
    if args.action == 'prepare':
        prepare(args.root, args.baseline, args.pilot, args.mean_reference)
    elif args.action == 'preflight':
        tg_full.preflight(args.root)
    elif args.action == 'queue':
        tg_full.queue(args.root, verify_fn=verify, module='highlightjev.tg_m2m4_full')
    elif args.action == 'worker':
        worker(args.root, args.shard)
    else:
        globals()[args.action](args.root)
