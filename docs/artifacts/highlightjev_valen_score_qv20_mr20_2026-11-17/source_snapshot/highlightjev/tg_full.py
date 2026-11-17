"""Frozen full-QV native TG continuation with exact pilot reuse and CPU prefetch."""

import argparse
import concurrent.futures
import json
import multiprocessing
import os
import shutil
import signal
import subprocess
import sys
import time
import traceback
from collections import Counter
from functools import lru_cache
from pathlib import Path

from .campaign import atomic, read
from .contracts import file_digest, write_json
from .official import add_vendor, load_processor, make_batch, tensor_digest
from .process_guard import process_identity, worker_is_alive
from .tg_pilot import TGBackend, cache_check, grounding_question, project_curve


def assign_shards(rows, reused, count=4):
    """Keep the pre-inference order; never assign a reused prediction to a worker."""
    if len({r['key'] for r in rows}) != len(rows) or not set(reused) <= {r['key'] for r in rows}:
        raise ValueError('Duplicate cases or foreign reused IDs')
    result, index = [], 0
    for row in rows:
        reuse = row['key'] in reused
        result.append(row | {'reuse_tg': reuse, 'shard': None if reuse else index % count})
        index += int(not reuse)
    return result


def check_plan(spec):
    rows = spec['cases']
    if (len(rows) != 1550 or len({r['key'] for r in rows}) != 1550
            or sum(r['reuse_tg'] for r in rows) != 20
            or any(r['dataset'] != 'qv' or r['query_condition'] != r['query'] for r in rows)):
        raise ValueError('Expected all 1550 QV queries, including exactly 20 reused TG results')
    counts = Counter(r['shard'] for r in rows if not r['reuse_tg'])
    if any(r['shard'] is not None for r in rows if r['reuse_tg']):
        raise ValueError('Completed TG cases must not enter a worker')
    expected = [3 * counts[i] for i in range(4)]
    if (spec['max_attempts_per_shard'] != expected or spec['max_attempts'] != sum(expected)
            or sum(expected) != 4590 or spec['max_worker_starts'] != 4 or spec['retries'] != 0
            or not spec['execution_authorized']):
        raise ValueError('Frozen TG continuation budget or authorization changed')


def protect(path, frozen):
    frozen[str(path)] = file_digest(path)


def verify_prior(root):
    for path, sha in read(root / 'prior_predictions.json')['files'].items():
        if file_digest(path) != sha:
            raise ValueError('A prior prediction/input changed: ' + path)


def prepare(root, baseline, repair, pilot):
    if os.environ.get('CUDA_VISIBLE_DEVICES') != '':
        raise RuntimeError('CPU-only preparation required')
    root.mkdir(parents=True, exist_ok=False)
    old, repaired, small = (read(p / 'scope.json') for p in (baseline, repair, pilot))
    for p in (baseline, repair, pilot):
        receipt = read(p / 'complete.json')
        if receipt['status'] != 'complete' or file_digest(p / 'results.json') != receipt['results_sha256']:
            raise ValueError('A source run is incomplete or changed')
    qv = [r for r in old['cases'] if r['dataset'] == 'qv']
    if [r['key'] for r in qv[:20]] != [r['key'] for r in small['cases']]:
        raise ValueError('TG20 is not the original fixed prefix')
    fields = ('model', 'model_manifest_sha256', 'model_revision', 'vendor', 'upstream_commit',
              'fps', 'max_frames', 'visual_tokens', 'context', 'window_seconds', 'max_pts_drift_seconds')
    if any(old[k] != small[k] or old[k] != repaired[k] for k in fields):
        raise ValueError('Source model or sampling contracts differ')
    repair_rows = {r['key']: r for r in repaired['cases']}
    reused = {r['key'] for r in small['cases']}
    protected, rows = {}, []
    for p in (baseline, repair, pilot):
        for name in ('scope.json', 'complete.json', 'results.json'):
            protect(p / name, protected)
    for row in qv:
        key = row['key']
        source = repair if key in repair_rows else baseline
        actual = repair_rows.get(key, row)
        for field in ('key', 'qid', 'vid', 'query', 'query_condition', 'media_sha256', 'source_video'):
            if actual[field] != row[field]:
                raise ValueError('Repaired input changes QV identity')
        annotation_duration = row['duration']
        folder = root / 'inputs' / key
        folder.mkdir(parents=True)
        for name in ('input.json', 'cpu_complete.json'):
            source_file = source / 'inputs' / key / name
            protect(source_file, protected)
            shutil.copy2(source_file, folder / ('reference_cpu_complete.json' if name == 'cpu_complete.json' else name))
        record = read(folder / 'input.json')
        previous = read(folder / 'reference_cpu_complete.json')
        if (file_digest(folder / 'input.json') != previous['files']['input.json']
                or record['target_duration'] != actual['duration']):
            raise ValueError('Frozen L1 visual input identity mismatch')
        # Covers every native cell, including the audited partly observed last cell.
        project_curve([0.] * len(record['score_bounds']), record['score_bounds'], annotation_duration)
        qa_folder = source / 'cases' / key
        receipt = read(qa_folder / 'complete.json')
        for name in ('dense.json', 'complete.json'):
            protect(qa_folder / name, protected)
        if actual['duration'] != annotation_duration:
            protect(qa_folder / 'dense_annotation.json', protected)
        if file_digest(qa_folder / 'dense.json') != receipt['files']['dense.json']:
            raise ValueError('Historical QA curve changed')
        rows.append(actual | {'annotation_duration': annotation_duration, 'qa_source': str(qa_folder),
                             'qa_input_source': str(source / 'inputs' / key)})
        if key in reused:
            src, dst = pilot / 'cases' / key, root / 'cases' / key
            dst.mkdir(parents=True)
            receipt = read(src / 'complete.json')
            for name, sha in receipt['files'].items():
                if file_digest(src / name) != sha:
                    raise ValueError('Completed TG20 prediction changed')
                protect(src / name, protected)
                shutil.copy2(src / name, dst / name)
            protect(src / 'complete.json', protected)
            shutil.copy2(src / 'complete.json', dst / 'complete.json')
            write_json(dst / 'reuse.json', {'source': str(src), 'new_model_calls': 0})
    rows = assign_shards(rows, reused)
    counts = Counter(r['shard'] for r in rows if not r['reuse_tg'])
    spec = {k: old[k] for k in fields} | {
        'version': 'native_TG_full_QV1550_20261113_v1', 'client_date': '2026-11-13', 'cases': rows,
        'authorization': 'User: 用TG模式测一下qv全量', 'execution_authorized': True,
        'baseline_root': str(baseline), 'repair_root': str(repair), 'pilot_root': str(pilot),
        'budget_owner': 'Independent full-QV TG continuation; no old allowances reset or transferred',
        'formal_new_questions': 1530, 'cache_diagnostic_new_questions': 3060,
        'max_attempts': 4590, 'max_attempts_per_shard': [3 * counts[i] for i in range(4)],
        'max_logical_input_tokens': 4590 * old['context'], 'generated_tokens': 0,
        'reused_cases': 20, 'reused_attempts': 60, 'reused_logical_tokens': 1069308,
        'max_worker_starts': 4, 'max_concurrent_gpus': 4, 'max_worker_seconds': 7200,
        'max_gpu_seconds': 28800, 'max_queue_seconds': 21600, 'max_stall_seconds': 900,
        'cpu_timeout_seconds': 900, 'retries': 0, 'min_free_disk_bytes': 50 * 1024**3,
        'decoder': small['decoder'], 'sampling': 'Same L1/TG20 2fps/cap512 pixels and timestamps',
        'label_policy': 'Full fixed validation scope; labels read only after new workers exit; previously viewed dataset',
        'failure_policy': 'Retain all failed and unattempted queries in 1550 denominator with zero credit',
        'question_policy': 'Original QV query once; native TG independent sigmoid timeline and one decoded interval',
        'cpu_optimization': 'Regenerate only exact frozen pixels; do not re-tokenize obsolete five-dimensional QA questions',
        'tail_policy': 'Reuse all 26 audited repair inputs; keep original nominal 2s evaluation cells and observed fractions'}
    check_plan(spec)
    write_json(root / 'scope.json', spec)
    write_json(root / 'prior_predictions.json', {'files': protected, 'completed_predictions_rerun': 0})
    for name in ('model_manifest.json', 'evaluation_binding.json'):
        shutil.copy2(baseline / name, root / name)
    evaluation = read(root / 'evaluation_binding.json')
    metric_sources = Path(evaluation['qv_official_source']) / 'standalone_eval'
    write_json(root / 'metric_sources.json', {str(p): file_digest(p) for p in metric_sources.glob('*.py')})
    add_vendor(spec['vendor'])
    processor = load_processor(spec['model'])
    token_total = 0
    for i, row in enumerate(rows):
        folder = root / 'inputs' / row['key']
        record = read(folder / 'input.json')
        batch = make_batch(processor, record, grounding_question(row), spec['context'])
        if batch['decision_tasks'].tolist() != [0] or batch['score_mask'].sum().item() != record['grid_thw'][0]:
            raise ValueError('TG must score every native timestamp')
        contract = {'query': grounding_question(row), 'input_ids_sha256': tensor_digest(batch['input_ids']),
            'input_tokens': batch['input_ids'].numel(), 'score_mask_sha256': tensor_digest(batch['score_mask']),
            'candidate_count': record['grid_thw'][0], 'old_L1_pixels_required_identical': True}
        if row['reuse_tg']:
            old_contract = read(pilot / 'inputs' / row['key'] / 'tg_contract.json')
            for k in ('query', 'input_ids_sha256', 'input_tokens', 'score_mask_sha256', 'candidate_count'):
                if contract[k] != old_contract[k]:
                    raise ValueError('Reused TG question/input contract differs')
        else:
            token_total += 3 * contract['input_tokens']
        write_json(folder / 'tg_contract.json', contract)
        if i % 100 == 0:
            atomic(root / 'preparation_status.json', {'prepared_contracts': i + 1, 'time': time.time()})
    write_json(root / 'cpu_contracts.json', {'queries': 1550, 'new_queries': 1530,
        'exact_new_logical_tokens_if_complete': token_total, 'new_model_calls': 0, 'gpu_allocations': 0})


@lru_cache(maxsize=1)
def cpu_processor(model):
    return load_processor(model)


def prepare_pixels(root, key):
    """Rebuild the same released-processor pixels and require original byte hashes."""
    os.environ['CUDA_VISIBLE_DEVICES'] = ''
    import numpy as np
    import torch
    from transformers.video_utils import VideoMetadata

    root = Path(root)
    start = time.monotonic()
    spec = read(root / 'scope.json')
    row = next(r for r in spec['cases'] if r['key'] == key)
    if row['reuse_tg']:
        raise ValueError('Never prepare a completed TG case for reinference')
    folder = root / 'inputs' / key
    if (folder / 'cpu_complete.json').exists():
        receipt = read(folder / 'cpu_complete.json')
        for name, sha in receipt['files'].items():
            if file_digest(folder / name) != sha:
                raise ValueError('Prepared pixels changed')
        return receipt
    add_vendor(spec['vendor'])
    from timejev.vision import resolution_for_budget
    from videojev_hf.videojev_temporal import pair_timeline
    from videojev_hf.videojev_video import read_video

    torch.set_num_threads(2)
    record = read(folder / 'input.json')
    reference = read(folder / 'reference_cpu_complete.json')
    if file_digest(folder / 'input.json') != reference['files']['input.json']:
        raise ValueError('Frozen input record changed')
    if file_digest(row['video_path']) != row['media_sha256']:
        raise ValueError('Frozen source video changed')
    processor = cpu_processor(spec['model'])
    sample = read_video({'video_path': row['video_path'], 'duration': row['duration']},
                        spec['fps'], max_frames=spec['max_frames'])
    if (sample['sampled_duration'] != record['sampled_duration']
            or sample['times'].tolist() != record['requested_times']
            or sample['decoded_times'].tolist() != record['decoded_pts']
            or tensor_digest(torch.from_numpy(sample['video'])) != record['raw_rgb_sha256']):
        raise ValueError('Reconstructed frames or timestamps differ from frozen L1')
    n, h, w, _ = sample['video'].shape
    resolution = resolution_for_budget(processor, n, h, w, spec['visual_tokens'])
    if resolution != record['resolution']:
        raise ValueError('Frozen visual resolution differs')
    native = processor.video_processor(videos=[sample['video']],
        video_metadata=[VideoMetadata(total_num_frames=n, fps=sample['fps'], frames_indices=list(range(n)))],
        do_sample_frames=False, size={'shortest_edge': processor.video_processor.size['shortest_edge'],
            'longest_edge': n * resolution['max_frame_pixels']}, return_tensors='pt')
    pixels = native['pixel_values_videos']
    times, bounds = pair_timeline(sample['times'], sample['sampled_duration'])
    if (native['video_grid_thw'][0].tolist() != record['grid_thw']
            or times.tolist() != record['score_times'] or bounds.tolist() != record['score_bounds']
            or tensor_digest(pixels) != record['pixels_sha256']):
        raise ValueError('Reconstructed processor pixels/timeline differ from frozen L1')
    np.save(folder / 'pixels.npy', pixels.numpy(), allow_pickle=False)
    if file_digest(folder / 'pixels.npy') != reference['files']['pixels.npy'] or torch.cuda.is_initialized():
        raise ValueError('Pixel file bytes changed or CPU preparation initialized CUDA')
    receipt = {'key': key, 'files': {name: file_digest(folder / name) for name in ('pixels.npy', 'input.json')},
        'cpu_seconds': time.monotonic() - start, 'new_model_calls': 0, 'cuda_initialized': False,
        'original_pixels_and_PTS_identical': True}
    write_json(folder / 'cpu_complete.json', receipt)
    return receipt


def preflight(root):
    if os.environ.get('CUDA_VISIBLE_DEVICES') != '':
        raise RuntimeError('CPU-only preflight required')
    spec = read(root / 'scope.json')
    first = [next(r['key'] for r in spec['cases'] if r['shard'] == i) for i in range(4)]
    repaired = next(r['key'] for r in spec['cases'] if r['duration'] != r['annotation_duration'])
    keys = list(dict.fromkeys(first + [repaired]))
    with concurrent.futures.ProcessPoolExecutor(max_workers=4, mp_context=multiprocessing.get_context('spawn')) as pool:
        results = list(pool.map(prepare_pixels, [str(root)] * len(keys), keys))
    write_json(root / 'preflight.json', {'cases': results, 'new_model_calls': 0, 'gpu_allocations': 0,
        'remaining': 'Exact pixel/PTS hashes verified by CPU prefetch before each first model call'})


def freeze(root):
    if os.environ.get('CUDA_VISIBLE_DEVICES') != '' or not (root / 'preflight.json').exists():
        raise RuntimeError('CPU preflight must precede freeze')
    spec = read(root / 'scope.json')
    check_plan(spec)
    verify_prior(root)
    pilot_source = Path(spec['pilot_root']) / 'source_snapshot/highlightjev'
    for name in ('official.py', 'tg_pilot.py', 'run.py'):
        if file_digest(pilot_source / name) != file_digest(Path(__file__).parent / name):
            raise ValueError('Native pilot inference implementation changed')
    for name, sha in read(root / 'model_manifest.json').items():
        if file_digest(Path(spec['model']) / name) != sha:
            raise ValueError('Model weights changed')
    target = root / 'source_snapshot/highlightjev'
    target.mkdir(parents=True, exist_ok=False)
    for p in Path(__file__).parent.glob('*.py'):
        shutil.copy2(p, target / p.name)
    names = ('scope.json', 'prior_predictions.json', 'model_manifest.json', 'evaluation_binding.json',
             'cpu_contracts.json', 'preflight.json', 'PROTOCOL.md', 'metric_sources.json', 'cpu_review.json')
    files = {n: file_digest(root / n) for n in names}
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
                raise ValueError('Frozen TG full protocol/input/source changed: ' + name)
    spec = read(root / 'scope.json')
    check_plan(spec)
    add_vendor(spec['vendor'])
    return spec


def worker(root, index, *, verify_fn=None):
    from .full_l1 import release_new_pixels
    from .run import Ledger

    spec = (verify_fn or verify)(root)
    if os.environ.get('CUDA_VISIBLE_DEVICES') != read(root / f'launch_{index}.json')['gpu_uuid']:
        raise RuntimeError('Use the bounded full-TG launcher')
    directory = root / f'shard_{index}'
    directory.mkdir(exist_ok=False)
    import numpy as np
    import torch
    from videojev_hf.videojev_temporal import decode

    write_json(directory / 'started.json', {'pid': os.getpid(), 'time': time.time()})
    count = spec['max_attempts_per_shard'][index]
    ledger = Ledger(directory / 'requests.jsonl', None, {'max_attempts': count,
        'max_logical_input_tokens': count * spec['context'], 'max_worker_seconds': spec['max_worker_seconds']})
    rows = [r for r in spec['cases'] if r['shard'] == index and not r['reuse_tg']]
    backend, complete, current, token_total = None, [], None, 0
    pool = concurrent.futures.ProcessPoolExecutor(max_workers=1, mp_context=multiprocessing.get_context('spawn'))
    try:
        processor = load_processor(spec['model'])
        future = pool.submit(prepare_pixels, str(root), rows[0]['key'])
        for i, row in enumerate(rows):
            current = row['key']
            atomic(directory / 'progress.json', {'case': current, 'phase': 'cpu_input', 'completed': len(complete),
                'total': len(rows), 'attempts': ledger.attempts, 'time': time.time()})
            future.result(timeout=spec['cpu_timeout_seconds'])
            if i + 1 < len(rows):
                future = pool.submit(prepare_pixels, str(root), rows[i + 1]['key'])
            folder, output = root / 'inputs' / current, root / 'cases' / current
            output.mkdir(parents=True, exist_ok=False)
            record, contract = read(folder / 'input.json'), read(folder / 'tg_contract.json')
            if file_digest(folder / 'pixels.npy') != read(folder / 'cpu_complete.json')['files']['pixels.npy']:
                raise ValueError('Prepared pixel bytes changed')
            pixels = torch.from_numpy(np.load(folder / 'pixels.npy', allow_pickle=False))
            if tensor_digest(pixels) != record['pixels_sha256']:
                raise ValueError('Frozen pixel tensor changed')
            first_video = backend is None
            start = time.monotonic()
            if first_video:
                backend = TGBackend(spec['model'], processor, record, pixels, spec['context'])
                write_json(directory / 'model_load_receipt.json', backend.load_audit)
            else:
                backend.set_video(record, pixels)
            torch.cuda.synchronize()
            encoding_seconds = time.monotonic() - start
            del pixels
            ledger.backend = backend
            question = grounding_question(row)
            batch, info = backend.cpu_batch(question)
            if (tensor_digest(batch['input_ids']) != contract['input_ids_sha256']
                    or info['input_tokens'] != contract['input_tokens']
                    or tensor_digest(batch['score_mask']) != contract['score_mask_sha256']):
                raise ValueError('Frozen TG token contract differs')
            atomic(directory / 'progress.json', {'case': current, 'phase': 'inference', 'completed': len(complete),
                'total': len(rows), 'attempts': ledger.attempts, 'time': time.time()})
            with torch.no_grad():
                fresh = ledger(question, 'cache_reference_fresh')
                with backend.model.video_cache(max_tokens=spec['context']) as stats:
                    start = time.monotonic()
                    first = ledger(question, 'pipeline')
                    formal_seconds = time.monotonic() - start
                    logits = list(backend.last_logits)
                    write_json(output / 'formal_raw.json', {'question': question, 'logits': logits,
                        'probabilities': first, 'cache_gate_not_yet_checked': True})
                    repeated = ledger(question, 'cache_repeat_same_query')
                    check = cache_check(first, repeated, fresh, stats)
                    check.update(cache=dict(stats), prefix_sha256=backend.prefix_sha256, feature_id=backend.feature_id)
                write_json(output / 'cache_validation.json', check)
                if not check['cached_gate_passed']:
                    raise ValueError('Native TG Cached repeat/cache-miss gate failed')
            interval, raw = decode(logits, record['score_times'], record['sampled_duration'],
                spec['decoder']['threshold'], spec['decoder']['smooth'], bounds=record['score_bounds'],
                postprocess=spec['decoder']['postprocess'], return_raw=True)
            write_json(output / 'prediction.json', {'key': current, 'question': question, 'logits': logits,
                'probabilities': first, 'interval': interval, 'raw_interval': raw, 'times': record['score_times'],
                'bounds': record['score_bounds'], 'decoder': spec['decoder'],
                'all_below_threshold': all(p < spec['decoder']['threshold'] for p in first),
                'native_decoder_requires_one_interval_even_when_all_negative': True,
                'formal_seconds_including_ledger': formal_seconds,
                'model_load_and_first_encoding_seconds' if first_video else 'video_encoding_seconds': encoding_seconds})
            write_json(output / 'dense.json', project_curve(first, record['score_bounds'],
                row['annotation_duration'], step=row.get('grid_seconds', 2.)))
            write_json(output / 'complete.json', {'status': 'complete', 'key': current, 'formal_calls': 1,
                'cache_diagnostic_calls': 2, 'files': {n: file_digest(output / n) for n in
                    ('prediction.json', 'dense.json', 'cache_validation.json', 'formal_raw.json')}})
            release_new_pixels(root, current)
            complete.append(current)
            token_total += 3 * contract['input_tokens']
            ledger.answers.clear()
        if ledger.attempts != count or ledger.successes != count or ledger.tokens != token_total:
            raise ValueError('Shard request/token accounting mismatch')
        write_json(directory / 'complete.json', {'completed': len(complete), 'keys': complete,
            'attempts': ledger.attempts, 'successes': ledger.successes, 'logical_input_tokens': ledger.tokens,
            'ledger_sha256': file_digest(ledger.path), 'peak_allocated_bytes': torch.cuda.max_memory_allocated()})
        atomic(directory / 'progress.json', {'phase': 'complete', 'completed': len(complete),
            'total': len(rows), 'attempts': ledger.attempts, 'time': time.time()})
    except BaseException as exc:
        write_json(directory / 'failure.json', {'case': current, 'error': repr(exc), 'traceback': traceback.format_exc(),
            'completed': len(complete), 'attempts': ledger.attempts, 'logical_input_tokens': ledger.tokens, 'retry': False})
        raise
    finally:
        pool.shutdown(wait=True, cancel_futures=True)


def queue(root, *, verify_fn=None, module='highlightjev.tg_full'):
    from .run import gpu_status

    spec = (verify_fn or verify)(root)
    verify_prior(root)
    with (root / 'queue_started.json').open('x') as stream:
        json.dump({'pid': os.getpid(), 'time': time.time()}, stream)
    for name, sha in read(root / 'model_manifest.json').items():
        if file_digest(Path(spec['model']) / name) != sha:
            raise ValueError('Frozen model changed before launch')
    workers = spec.get('max_worker_starts', 4)
    total, reused = spec.get('total_cases', 1550), spec.get('reused_cases', 20)
    pending, running, exits, started, stop = list(range(workers)), {}, {}, time.monotonic(), None
    identities = {}
    env_base = dict(os.environ, PYTHONPATH=str(root / 'source_snapshot'), OMP_NUM_THREADS='2',
        MKL_NUM_THREADS='2', OPENBLAS_NUM_THREADS='2', TOKENIZERS_PARALLELISM='false',
        FLA_INTRACARD_CP='0', PYTHONUNBUFFERED='1')
    try:
        while pending or running:
            now = time.monotonic()
            if shutil.disk_usage(root).free < spec['min_free_disk_bytes']:
                stop = 'disk_floor'
            for index, entry in list(running.items()):
                child, began, uuid, log = entry
                code = child.poll()
                if code is not None:
                    log.close()
                    ok = code == 0 and (root / f'shard_{index}/complete.json').exists()
                    exits[index] = {'worker_pid': child.pid, 'gpu_uuid': uuid, 'exit_code': code,
                        'gpu_seconds': now - began, 'status': 'complete' if ok else 'failed', 'retries': 0}
                    exits[index]['worker_identity'] = identities.get(index)
                    write_json(root / f'exit_{index}.json', exits[index])
                    del running[index]
                    if not ok:
                        stop = 'worker_failure'
                elif now - began >= spec['max_worker_seconds']:
                    stop = 'worker_lifecycle_limit'
                else:
                    progress = root / f'shard_{index}/progress.json'
                    if progress.exists() and time.time() - read(progress)['time'] > spec['max_stall_seconds']:
                        stop = 'worker_no_progress'
            if stop:
                break
            if pending and now - started < spec['max_queue_seconds']:
                devices = subprocess.check_output(['nvidia-smi', '--query-gpu=uuid', '--format=csv,noheader'], text=True)
                for uuid in devices.splitlines():
                    if not pending or uuid in {v[2] for v in running.values()}:
                        continue
                    try:
                        gpu_status(uuid)
                        time.sleep(1)
                        before = gpu_status(uuid)
                    except RuntimeError:
                        continue
                    index = pending.pop(0)
                    with (root / f'launch_{index}.json').open('x') as stream:
                        json.dump({'gpu_uuid': uuid, 'before': before, 'time': time.time(),
                            'preparation_sha256': file_digest(root / 'preparation.json')}, stream)
                    log = (root / f'worker_{index}.log').open('x')
                    began = time.monotonic()
                    child = subprocess.Popen([sys.executable, '-m', module, 'worker',
                        '--root', str(root), '--shard', str(index)], env=dict(env_base, CUDA_VISIBLE_DEVICES=uuid),
                        stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
                    running[index] = (child, began, uuid, log)
                    identities[index] = process_identity(child.pid)
                    write_json(root / f'worker_identity_{index}.json', identities[index])
            elif pending:
                stop = 'queue_deadline'
                break
            progress = {str(i): read(root / f'shard_{i}/progress.json') for i in range(workers)
                        if (root / f'shard_{i}/progress.json').exists()}
            atomic(root / 'status.json', {'phase': 'running' if running else 'waiting_for_idle_gpu',
                'completed': reused + sum(v.get('completed', 0) for v in progress.values()), 'total': total,
                'reused': reused, 'pending_shards': pending, 'progress': progress,
                'workers': {str(i): {'pid': e[0].pid, 'gpu_uuid': e[2]} for i, e in running.items()},
                'time': time.time()})
            if pending or running:
                remaining = [spec['max_worker_seconds'] - (time.monotonic() - e[1]) for e in running.values()]
                time.sleep(max(0., min([10.] + remaining)))
    finally:
        for index, (child, began, uuid, log) in running.items():
            if child.poll() is None:
                os.killpg(child.pid, signal.SIGKILL)
            code = child.wait()
            log.close()
            exits[index] = {'worker_pid': child.pid, 'gpu_uuid': uuid, 'exit_code': code,
                'gpu_seconds': time.monotonic() - began, 'status': 'failed', 'stop_reason': stop, 'retries': 0}
            exits[index]['worker_identity'] = identities.get(index)
            write_json(root / f'exit_{index}.json', exits[index])
        write_json(root / 'all_workers_exited.json', {'exits': exits, 'worker_starts': len(exits),
            'gpu_seconds': sum(e['gpu_seconds'] for e in exits.values()), 'stop_reason': stop,
            'unstarted_shards': pending, 'retries': 0})
    atomic(root / 'status.json', {'phase': 'evaluating', 'time': time.time(), 'stop_reason': stop})
    with (root / 'evaluation.log').open('x') as log:
        result = subprocess.run(['/ssd/linyifei/longvt-repro/env/inference/bin/python', '-m',
            module, 'evaluate', '--root', str(root)],
            env=dict(env_base, CUDA_VISIBLE_DEVICES=''), stdout=log, stderr=subprocess.STDOUT, timeout=1200)
    completion = read(root / 'complete.json') if (root / 'complete.json').exists() else {}
    atomic(root / 'status.json', {'phase': completion.get('status', 'evaluation_failed'),
        'completed': completion.get('completed'), 'total': total, 'reused': reused,
        'evaluation_exit_code': result.returncode, 'time': time.time()})


def load_qa_scores(row):
    """Use the already saved annotation-grid export for audited partial tails."""
    from .evaluate_l1 import validate_dense
    from .qv_tail_repair import annotation_grid

    folder = Path(row['qa_source'])
    receipt = read(folder / 'complete.json')
    name = 'dense_annotation.json' if row['duration'] != row['annotation_duration'] else 'dense.json'
    required = {name, 'dense.json'}
    for filename in required:
        if (filename not in receipt['files']
                or file_digest(folder / filename) != receipt['files'][filename]):
            raise ValueError('Frozen QA baseline prediction changed: ' + filename)
    cells = read(folder / name)
    if name == 'dense_annotation.json':
        expected = annotation_grid(read(folder / 'dense.json'), row['annotation_duration'], row['duration'])
        if cells != expected:
            raise ValueError('Saved QA annotation-grid export changes original scores or temporal support')
    return validate_dense(cells, row['annotation_duration'], 2)


def evaluate(root):
    import numpy as np

    from .evaluate_l1 import validate_dense
    from .full_eval import paired_cluster_interval

    if os.environ.get('CUDA_VISIBLE_DEVICES') != '':
        raise RuntimeError('CPU-only evaluation required')
    spec, exits = verify(root), read(root / 'all_workers_exited.json')
    if any(worker_is_alive(root, e) for e in exits['exits'].values()):
        raise ValueError('Wait for every TG worker to exit')
    verify_prior(root)
    rows, predictions, frozen = spec['cases'], {}, {}
    for row in rows:
        key, nominal = row['key'], row['annotation_duration']
        folder = root / 'cases' / key
        if not (folder / 'complete.json').exists():
            predictions[key] = None
            continue
        for name, sha in read(folder / 'complete.json')['files'].items():
            if file_digest(folder / name) != sha:
                raise ValueError('Completed TG prediction changed')
            frozen[str(folder / name)] = sha
        pred = read(folder / 'prediction.json')
        if pred['question'] != grounding_question(row) or pred['decoder'] != spec['decoder']:
            raise ValueError('Completed prediction query/decoder differs')
        predictions[key] = {'prediction': pred,
            'scores': validate_dense(read(folder / 'dense.json'), nominal, 2)}
    missing = [k for k, v in predictions.items() if v is None]
    write_json(root / 'prediction_freeze.json', {'files': frozen, 'failed_or_unattempted': missing,
        'full_denominator': 1550, 'model_workers_exited_before_label_access': True,
        'labels_previously_viewed': True})
    binding = read(root / 'evaluation_binding.json')
    for path, sha in read(root / 'metric_sources.json').items():
        if file_digest(path) != sha:
            raise ValueError('Frozen official evaluator changed')
    if file_digest(binding['qv_labels']) != binding['qv_labels_sha256']:
        raise ValueError('Frozen QV annotations changed')
    sys.path.insert(0, binding['qv_official_source'])
    from standalone_eval import eval as qv
    from videojev_hf.videojev_temporal import interval_iou

    labels = {str(r['qid']): r for r in (json.loads(s) for s in Path(binding['qv_labels']).read_text().splitlines())}
    per_case, ap_vectors, submission, gt_rows = {}, [], [], []
    for row in rows:
        key = row['key']
        label = labels[str(row['qid'])]
        if (label['vid'] != row['vid'] or label['query'] != row['query']
                or label['duration'] != row['annotation_duration']):
            raise ValueError('QV annotation identity differs')
        truth = qv.mk_gt_scores(label) >= 4
        qa = load_qa_scores(row)
        reze_path = Path(row['historical_prediction'])
        if file_digest(reze_path) != binding['files_sha256'][str(reze_path)]:
            raise ValueError('Frozen REZE prediction changed')
        reze = read(reze_path)['prediction']['pred_saliency_scores']
        tg, item = predictions[key], {}
        for arm, values in (('TG_4B', tg['scores'] if tg else None), ('L1_QA_4B', qa), ('REZE_8B', reze)):
            if values is None:
                item[arm] = {'VeryGood_mAP': 0., 'VeryGood_Hit1': 0.}
            else:
                if len(values) != len(truth) or not np.isfinite(values).all():
                    raise ValueError('Incomplete HD score grid')
                aps = [qv.compute_ap_from_tuple((0, j, truth[:, j], np.asarray(values)))[2] for j in range(3)]
                item[arm] = {'VeryGood_mAP': 100 * float(np.mean(aps)),
                    'VeryGood_Hit1': 100 * float(truth[int(np.argmax(values))].max())}
        iou = max(interval_iou(tg['prediction']['interval'], span) for span in label['relevant_windows']) if tg else 0.
        if tg:
            span = tg['prediction']['interval']
            submission.append({'qid': row['qid'], 'pred_relevant_windows': [list(span) + [1.]]})
            gt_rows.append(label)
            truth_ap = [{'video-id': row['qid'], 't-start': a, 't-end': b} for a, b in label['relevant_windows']]
            pred_ap = [{'video-id': row['qid'], 't-start': span[0], 't-end': span[1], 'score': 1.}]
            _, aps = qv.compute_average_precision_detection_wrapper((row['qid'], truth_ap, pred_ap))
            ap_vectors.append(aps)
        else:
            ap_vectors.append(np.zeros(10))
        per_case[key] = {'hd': item, 'TG_best_GT_IoU': iou,
            'TG_interval': tg['prediction']['interval'] if tg else None, 'reused': row['reuse_tg']}
    hd = {arm: {m: float(np.mean([v['hd'][arm][m] for v in per_case.values()]))
        for m in ('VeryGood_mAP', 'VeryGood_Hit1')} for arm in ('TG_4B', 'L1_QA_4B', 'REZE_8B')}
    paired = {arm: {m: paired_cluster_interval([per_case[r['key']]['hd']['TG_4B'][m]
        - per_case[r['key']]['hd'][arm][m] for r in rows], [r['source_video'] for r in rows])
        for m in ('VeryGood_mAP', 'VeryGood_Hit1')} for arm in ('L1_QA_4B', 'REZE_8B')}
    ious = np.asarray([v['TG_best_GT_IoU'] for v in per_case.values()])
    ap_mean = 100 * np.mean(ap_vectors, axis=0)
    grounding = {'mIoU': float(100 * ious.mean()),
        **{f'R1@{t}': float(100 * np.mean(ious >= t)) for t in (.3, .5, .7)},
        'MR_mAP@0.5': float(ap_mean[0]), 'MR_mAP@0.75': float(ap_mean[5]),
        'MR_mAP@0.5:0.95': float(ap_mean.mean()), 'predicted_intervals_per_query': 1}
    if submission:
        official = qv.compute_mr_r1(submission, gt_rows, iou_thds=np.asarray([.3, .5, .7]))
        valid_ious = [per_case[r['key']]['TG_best_GT_IoU'] for r in rows if predictions[r['key']] is not None]
        if any(abs(official[str(t)] - 100 * np.mean(np.asarray(valid_ious) >= t)) > .0051 for t in (.3, .5, .7)):
            raise ValueError('Grounding recall disagrees with official evaluator')
    costs, phases = [], {}
    for i in range(4):
        path = root / f'shard_{i}/requests.jsonl'
        counts, tokens = Counter(), 0
        if path.exists():
            for line in path.read_text().splitlines():
                event = json.loads(line)
                counts[event['status']] += 1
                if event['status'] == 'started':
                    tokens += event['input_tokens']
                if event['status'] == 'complete':
                    p = phases.setdefault(event['phase'], {'count': 0, 'seconds': 0.})
                    p['count'] += 1
                    p['seconds'] += event['seconds']
        receipt = root / f'shard_{i}/complete.json'
        if receipt.exists():
            c = read(receipt)
            if (counts['started'] != c['attempts'] or counts['complete'] != c['successes']
                    or tokens != c['logical_input_tokens'] or file_digest(path) != c['ledger_sha256']):
                raise ValueError('Shard ledger accounting differs')
        costs.append({'shard': i, 'counts': dict(counts), 'logical_input_tokens': tokens,
            'ledger_sha256': file_digest(path) if path.exists() else None})
    if not missing and (sum(c['counts'].get('started', 0) for c in costs) != 4590
            or sum(c['logical_input_tokens'] for c in costs) != read(root / 'cpu_contracts.json')['exact_new_logical_tokens_if_complete']):
        raise ValueError('Complete full-run accounting differs from frozen budget')
    new = [r for r in rows if not r['reuse_tg']]
    new_hd = {arm: {m: float(np.mean([per_case[r['key']]['hd'][arm][m] for r in new]))
        for m in ('VeryGood_mAP', 'VeryGood_Hit1')} for arm in hd}
    result = {'n': 1550, 'completed': 1550 - len(missing), 'reused': 20, 'new_completed': 1530 - len(missing),
        'hd': hd, 'new1530_hd': new_hd, 'paired_TG_minus': paired, 'grounding': grounding,
        'per_case': per_case, 'failures_or_unattempted': missing, 'new_costs': costs, 'phases': phases,
        'worker_lifecycle': exits, 'old_TG20_costs': read(Path(spec['pilot_root']) / 'results.json')['timing']['worker'],
        'old_TG20_attempts': 60, 'old_TG20_logical_tokens': 1069308, 'completed_predictions_rerun': 0,
        'limits': ['2fps controlled L1 input, not official 4fps/TimeLens reproduction',
            'Native query grounding differs from five-dimensional QA value scoring',
            'Historical REZE uses different model/sampling; not a single-variable comparison',
            'One predicted interval; MR AP is distinct from highlight score AP',
            'Previously viewed validation set; no test-generalization or strict zero-shot claim']}
    write_json(root / 'results.json', result)
    lines = ['# VideoJev-4B 原生 TG：QVHighlights 全量结果', '',
        f"完成 {result['completed']}/1550；复用 TG20，新增 {result['new_completed']}/1530。失败保留完整分母。", '',
        '| 方法 | VeryGood mAP | Hit@1 |', '|---|---:|---:|']
    for arm, values in hd.items():
        lines.append(f"| {arm} | {values['VeryGood_mAP']:.4f} | {values['VeryGood_Hit1']:.4f} |")
    lines += ['', '定位指标（%）：' + json.dumps(grounding, ensure_ascii=False), '',
        '同原 L1/TG20 像素、PTS、模型和原始 query，复用26条已审计尾段输入。解码阈值0.25保持不变。',
        '全部逐查询结果、源视频配对置信区间、新增1530成绩与成本见 results.json。',
        '这是原生事件相关性 TG；与五维价值 QA 的任务不同，历史 REZE 的模型/采样也不同。',
        '同2fps受控输入，不作为官方4fps/TimeLens复现或严格零样本成绩声明。']
    (root / 'REPORT.md').write_text('\n'.join(lines) + '\n')
    verify_prior(root)
    write_json(root / 'complete.json', {'status': 'complete' if not missing else 'partial',
        'completed': result['completed'], 'reused': 20, 'new_completed': result['new_completed'],
        'results_sha256': file_digest(root / 'results.json'), 'report_sha256': file_digest(root / 'REPORT.md'),
        'completed_predictions_rerun': 0})
    print(json.dumps({'completed': result['completed'], 'hd': hd, 'grounding': grounding}, ensure_ascii=False))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('prepare', 'preflight', 'freeze', 'queue', 'worker', 'evaluate'))
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--baseline', type=Path)
    parser.add_argument('--repair', type=Path)
    parser.add_argument('--pilot', type=Path)
    parser.add_argument('--shard', type=int)
    args = parser.parse_args()
    if args.action == 'prepare':
        prepare(args.root, args.baseline, args.repair, args.pilot)
    elif args.action == 'worker':
        worker(args.root, args.shard)
    else:
        globals()[args.action](args.root)
