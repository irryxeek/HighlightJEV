"""QV20 / Mr.HiSum20 Valen score pilot with CPU contracts and owned workers."""

import argparse
import concurrent.futures
import json
import math
import multiprocessing
import os
import shutil
import signal
import subprocess
import sys
import time
import traceback
from dataclasses import asdict
from pathlib import Path

from .campaign import atomic, read
from .contracts import DIMENSIONS, file_digest, write_json
from .official import tensor_digest
from .process_guard import process_identity, worker_is_alive
from .valen_score import (
    CONTEXT,
    MODEL_REVISION,
    VISUAL_TOKENS,
    checked_answers,
    compile_questions,
    compiler_for,
    export,
    groups,
    interval_list,
    load_processor,
    native_module,
    state_messages,
)

BASELINE = Path('/ssd/linyifei/highlightjev/runs/tg_value_qv20_mr20_20261113_v1')
MODEL = Path('/ssd/linyifei/highlightjev/models/Valen-Decision-1.5-4B')
RESEARCH = Path('/home/linyifei/MERIT')


def cpu_only():
    if os.environ.get('CUDA_VISIBLE_DEVICES') != '':
        raise RuntimeError('Explicit CPU-only process required')


def initialize(root):
    cpu_only()
    root.mkdir(parents=True, exist_ok=False)
    old = read(BASELINE / 'scope.json')
    rows = []
    for i, original in enumerate(old['cases']):
        # Only input identities enter the new inference manifest; no baseline scores.
        row = {k: original[k] for k in ['key', 'qid', 'vid', 'dataset', 'query', 'duration',
               'annotation_duration', 'video_path', 'media_sha256', 'grid_seconds', 'source_video']}
        row['shard'] = i % 4
        rows.append(row)
    if len(rows) != 40 or any(sum(r['dataset'] == d for r in rows) != 20 for d in ['qv', 'mrhisum']):
        raise ValueError('Expected the complete original forty cases')
    spec = {'version': 'valen_score_qv20_mr20_20261117_v1', 'cases': rows,
        'authorization': 'User requested Valen-Decision-1.5-4B five-dimensional score-head small tests on QV and Mr.HiSum',
        'execution_authorized': True, 'selection': 'Unchanged prior fixed QV20 val / Mr.HiSum20 available-test manifest',
        'known_label_exposure': True, 'model': str(MODEL), 'model_revision': MODEL_REVISION,
        'baseline': str(BASELINE), 'vendor': old['vendor'], 'fps': 2.0, 'max_frames': 512,
        'visual_tokens': VISUAL_TOKENS, 'context': CONTEXT, 'window_seconds': 3.0,
        'max_windows_per_forward': 3, 'max_worker_starts': 4, 'max_concurrent_gpus': 4,
        'max_seconds_per_worker': 7200, 'max_gpu_seconds': 28800, 'max_stall_seconds': 900,
        'max_queue_seconds': 7200, 'retries': 0, 'generated_tokens': 0,
        'budget_owner': 'Independent user-authorized Valen pilot; no legacy allowances reused',
        'fusion_primary': 'max of five expected 0-5 grades, then overlap projection',
        'fusion_secondary': 'arithmetic mean, then overlap projection',
        'unknown': 'Native ordered score has six grades and no U. Do not encode U as a seventh numeric grade.',
        'failure_policy': 'Preserve failed attempts; incomplete case gets zero metric credit in full denominator',
        'runtime': 'Unmodified pinned native shared_state forward; BF16 backbone, FP32 decision head, temperature 1',
        'evaluation_python': '/ssd/linyifei/longvt-repro/env/inference/bin/python',
        'comparison_limits': 'Different checkpoint, head, tokenizer/template, absence of U, shared question context and spatial resolution; not a head-only ablation'}
    protected = {str(BASELINE / name): file_digest(BASELINE / name) for name in
                 ['scope.json', 'results.json', 'complete.json', 'evaluation_binding.json', 'prior_predictions.json']}
    for r in rows:
        for directory in [BASELINE / 'inputs' / r['key'], BASELINE / 'cases' / r['key']]:
            for p in directory.glob('*.json'):
                protected[str(p)] = file_digest(p)
    for p in BASELINE.glob('shard_*/requests.jsonl'):
        protected[str(p)] = file_digest(p)
    write_json(root / 'scope.json', spec)
    write_json(root / 'protected_prior.json', protected)
    (root / 'inputs').mkdir()
    (root / 'cases').mkdir()


def prepare_case(root, key):
    cpu_only()
    import numpy as np
    import torch
    from transformers.video_utils import VideoMetadata

    from .official import add_vendor

    torch.set_num_threads(2)
    root = Path(root)
    spec = read(root / 'scope.json')
    row = next(r for r in spec['cases'] if r['key'] == key)
    folder = root / 'inputs' / key
    folder.mkdir(exist_ok=False)
    start = time.monotonic()
    add_vendor(spec['vendor'])
    from timejev.vision import resolution_for_budget
    from videojev_hf.videojev_video import read_video

    old = read(BASELINE / 'inputs' / key / 'input.json')
    if file_digest(row['video_path']) != row['media_sha256']:
        raise ValueError('Original media changed')
    sample = read_video(row, spec['fps'], max_frames=spec['max_frames'])
    rgb_hash = tensor_digest(torch.from_numpy(sample['video']))
    if (rgb_hash != old['raw_rgb_sha256'] or sample['times'].tolist() != old['requested_times']
            or sample['decoded_times'].tolist() != old['decoded_pts']):
        raise ValueError('Original raw frames or PTS differ')
    processor = load_processor(spec['model'])
    n, h, w, _ = sample['video'].shape
    resolution = resolution_for_budget(processor, n, h, w, spec['visual_tokens'])
    metadata = VideoMetadata(total_num_frames=n, fps=sample['fps'], frames_indices=list(range(n)))
    text = processor.apply_chat_template(state_messages(row, native=True), tokenize=False,
                                         add_generation_prompt=False)
    encoded = processor(text=[text], videos=[sample['video']], video_metadata=[metadata],
        do_sample_frames=False, size={'shortest_edge': processor.video_processor.size['shortest_edge'],
        'longest_edge': n * resolution['max_frame_pixels']}, return_tensors='pt')
    names = ['input_ids', 'attention_mask', 'mm_token_type_ids', 'pixel_values_videos', 'video_grid_thw']
    base = {k: encoded[k] for k in names}
    grid = base['video_grid_thw'][0].tolist()
    visual = int(np.prod(grid)) // 4
    if (visual > VISUAL_TOKENS or grid[0] != math.ceil(n / 2)
            or (base['input_ids'] == processor.video_token_id).sum().item() != visual):
        raise ValueError('Native visual coverage mismatch')
    torch.save(base, folder / 'base.pt')
    compiler = compiler_for(spec['model'], processor.tokenizer, base, row)
    contracts = []
    for i, (intervals, request, state) in enumerate(groups(row, compiler)):
        contracts.append({'index': i, 'intervals': [asdict(t) for t in intervals], 'request': request,
            'tokens': state.logical_tokens, 'readouts': len(state.questions),
            'input_ids_sha256': tensor_digest(state.inputs['input_ids']),
            'segments_sha256': tensor_digest(state.questions[0].branches[0].segments)})
    write_json(folder / 'contracts.json', contracts)
    write_json(folder / 'input.json', {'raw_rgb_sha256': rgb_hash, 'frames': n,
        'requested_times': sample['times'].tolist(), 'decoded_pts': sample['decoded_times'].tolist(),
        'native_timestamp_policy': 'Qwen3VL pair-average nominal sample times rounded to 0.1 seconds',
        'original_raw_frames_and_PTS_identical': True, 'processed_pixels_identical_to_old': False,
        'grid_thw': grid, 'visual_tokens': visual, 'resolution': resolution,
        'pixels_sha256': tensor_digest(base['pixel_values_videos']),
        'base_ids_sha256': tensor_digest(base['input_ids'])})
    if torch.cuda.is_initialized():
        raise RuntimeError('CPU preparation initialized CUDA')
    receipt = {'key': key, 'calls': len(contracts), 'readouts': sum(c['readouts'] for c in contracts),
        'tokens': sum(c['tokens'] for c in contracts), 'max_tokens': max(c['tokens'] for c in contracts),
        'files': {n: file_digest(folder / n) for n in ['base.pt', 'contracts.json', 'input.json']},
        'seconds': time.monotonic() - start, 'model_calls': 0, 'cuda_initialized': False}
    write_json(folder / 'cpu_complete.json', receipt)
    print(json.dumps({'prepared': key, 'calls': receipt['calls'], 'tokens': receipt['tokens']}), flush=True)
    return receipt


def prepare(root):
    initialize(root)
    rows = read(root / 'scope.json')['cases']
    with concurrent.futures.ProcessPoolExecutor(max_workers=4, mp_context=multiprocessing.get_context('spawn')) as pool:
        jobs = [pool.submit(prepare_case, str(root), r['key']) for r in rows]
        receipts = [job.result() for job in jobs]
    write_json(root / 'cpu_complete.json', {'cases': receipts, 'calls': sum(r['calls'] for r in receipts),
        'readouts': sum(r['readouts'] for r in receipts), 'tokens': sum(r['tokens'] for r in receipts),
        'max_tokens': max(r['max_tokens'] for r in receipts), 'new_model_calls': 0})


def freeze(root):
    cpu_only()
    spec, cpu = read(root / 'scope.json'), read(root / 'cpu_complete.json')
    spec['evaluation_python'] = '/ssd/linyifei/longvt-repro/env/inference/bin/python'
    spec['max_attempts'] = cpu['calls']
    spec['max_score_readouts'] = cpu['readouts']
    spec['max_input_tokens'] = cpu['tokens']
    write_json(root / 'scope.json', spec)
    if not (root / 'metric_preflight.json').exists():
        preflight = subprocess.run([spec['evaluation_python'], '-m', 'highlightjev.valen_score_pilot',
            'metric_preflight', '--root', str(root)], check=True, capture_output=True, text=True)
        (root / 'metric_preflight.log').write_text(preflight.stdout + preflight.stderr)
    if read(root / 'metric_preflight.json')['status'] != 'passed':
        raise ValueError('CPU evaluation preflight did not pass')
    index = read(MODEL / 'model.safetensors.index.json')
    weight_names = set(index['weight_map'].values())
    if any(not (MODEL / n).is_file() for n in weight_names):
        raise ValueError('Model download incomplete')
    model_hashes = {str(p): file_digest(p) for p in sorted(MODEL.iterdir()) if p.is_file()}
    frozen = root / 'source_snapshot'
    frozen.mkdir(exist_ok=False)
    shutil.copytree(Path(__file__).parent, frozen / 'highlightjev', ignore=shutil.ignore_patterns('__pycache__'))
    files = {str(p): file_digest(p) for p in frozen.rglob('*.py')}
    files.update({str(p): file_digest(p) for p in (root / 'inputs').rglob('*') if p.is_file()})
    for name in ['scope.json', 'cpu_complete.json', 'protected_prior.json']:
        files[str(root / name)] = file_digest(root / name)
    write_json(root / 'freeze.json', {'files': files, 'model_files': model_hashes,
        'max_attempts': cpu['calls'], 'max_score_readouts': cpu['readouts'],
        'max_input_tokens': cpu['tokens'], 'generated_tokens': 0,
        'worker_starts': spec['max_worker_starts'], 'frozen_at': time.time()})
    verify(root, full=True)


def verify(root, full=False):
    spec, frozen = read(root / 'scope.json'), read(root / 'freeze.json')
    for path, sha in read(root / 'protected_prior.json').items():
        if file_digest(path) != sha:
            raise ValueError('Protected predecessor changed: ' + path)
    if full:
        for path, sha in (frozen['files'] | frozen['model_files']).items():
            if file_digest(path) != sha:
                raise ValueError('Frozen input, code, or model changed: ' + path)
    return spec


def append_event(path, event):
    with path.open('a') as f:
        f.write(json.dumps(event, allow_nan=False) + '\n')
        f.flush()
        os.fsync(f.fileno())


def worker(root, shard):
    import torch

    torch.set_num_threads(2)
    torch.set_float32_matmul_precision('highest')
    torch.backends.cudnn.allow_tf32 = False
    spec = verify(root)
    folder = root / f'shard_{shard}'
    folder.mkdir(exist_ok=False)
    start, attempt, tokens, current = time.monotonic(), 0, 0, None
    try:
        model_class = native_module(spec['model'], 'modeling_valen').ValenQwenForDecisionMaking
        config_cls = native_module(spec['model'], 'configuration_valen').ValenQwenConfig
        config = config_cls.from_pretrained(spec['model'], local_files_only=True)
        model, info = model_class.from_pretrained(spec['model'], config=config, local_files_only=True,
            dtype='auto', attn_implementation='sdpa', output_loading_info=True)
        if any(info.values()):
            raise ValueError('Model did not load strictly: ' + str(info))
        model = model.to('cuda:0').eval().requires_grad_(False)
        if any(p.dtype != torch.float32 for p in model.head.parameters()):
            raise ValueError('Trained decision head must remain FP32')
        write_json(folder / 'loading.json', {'strict': True, 'revision': MODEL_REVISION,
            'head_dtypes': sorted({str(p.dtype) for p in model.head.parameters()}),
            'backbone_dtypes': sorted({str(p.dtype) for p in model.backbone.parameters()}),
            'attention_mask': model.full_attention_mask, 'generated_tokens': 0})
        processor = load_processor(spec['model'])
        answer_fn = native_module(spec['model'], 'responses').answer
        completed = []
        for row in spec['cases']:
            if row['shard'] != shard:
                continue
            current = row['key']
            inputs = root / 'inputs' / current
            for n, sha in read(inputs / 'cpu_complete.json')['files'].items():
                if file_digest(inputs / n) != sha:
                    raise ValueError('Prepared inputs changed')
            base = torch.load(inputs / 'base.pt', map_location='cpu', weights_only=True)
            compiler = compiler_for(spec['model'], processor.tokenizer, base, row)
            output = root / 'cases' / current
            output.mkdir(exist_ok=False)
            answers = {}
            for contract in read(inputs / 'contracts.json'):
                request, state = compile_questions(compiler, row, interval_list(contract['intervals']))
                if (request != contract['request'] or state.logical_tokens != contract['tokens']
                        or tensor_digest(state.inputs['input_ids']) != contract['input_ids_sha256']
                        or tensor_digest(state.questions[0].branches[0].segments) != contract['segments_sha256']):
                    raise ValueError('Compiled inference differs from frozen CPU contract')
                if time.monotonic() - start > spec['max_seconds_per_worker']:
                    raise TimeoutError('Worker lifecycle ceiling reached')
                attempt += 1
                tokens += state.logical_tokens
                event = {'attempt': attempt, 'case': current, 'group': contract['index'],
                    'input_tokens': state.logical_tokens, 'readouts': len(state.questions)}
                append_event(folder / 'requests.jsonl', event | {'status': 'started'})
                tick = time.monotonic()
                try:
                    with torch.inference_mode():
                        logits = model.forward_state(state)
                    torch.cuda.synchronize()
                    if len(logits) != len(state.questions):
                        raise ValueError('Native forward omitted score readouts')
                    raw = {q.qid: answer_fn(q, z, 1.0) for q, z in zip(state.questions, logits, strict=True)}
                    write_json(output / f"response_{contract['index']:03d}.json", raw)
                    checked = checked_answers(raw, request['questions'])
                    if set(checked) & set(answers):
                        raise ValueError('Duplicate native score readout')
                    answers.update(checked)
                except Exception as exc:
                    append_event(folder / 'requests.jsonl', event | {'status': 'failed', 'error': repr(exc),
                        'seconds': time.monotonic() - tick})
                    raise
                append_event(folder / 'requests.jsonl', event | {'status': 'complete',
                    'seconds': time.monotonic() - tick})
                atomic(folder / 'status.json', {'stage': 'running', 'case': current, 'group': contract['index'],
                    'attempts': attempt, 'tokens': tokens, 'completed': completed, 'heartbeat': time.time()})
            l1, dense = export(row, answers)
            write_json(output / 'l1.json', l1)
            write_json(output / 'dense.json', dense)
            write_json(output / 'complete.json', {'files': {p.name: file_digest(p) for p in output.glob('*.json')}})
            completed.append(current)
            print(json.dumps({'completed': current, 'attempts': attempt, 'tokens': tokens}), flush=True)
            del base, compiler, state, logits
        atomic(folder / 'status.json', {'stage': 'inference_complete', 'completed': completed,
            'attempts': attempt, 'tokens': tokens, 'seconds': time.monotonic() - start})
    except Exception as exc:
        write_json(folder / 'failure.json', {'case': current, 'error': repr(exc), 'traceback': traceback.format_exc(),
            'attempts': attempt, 'tokens': tokens, 'retry': False})
        raise


def supervise(root):
    cpu_only()
    from .run import gpu_status

    spec = verify(root, full=True)
    with (root / 'launch.lock').open('x') as f:
        f.write(str(os.getpid()))
    running, exits, handles = {}, {}, []
    waiting = list(range(4))
    began = time.monotonic()
    try:
        while running or waiting:
            for shard, item in list(running.items()):
                proc, tick, gpu, identity = item
                elapsed = time.monotonic() - tick
                status = root / f'shard_{shard}/status.json'
                heartbeat = status.stat().st_mtime if status.exists() else None
                if (elapsed > spec['max_seconds_per_worker'] or
                        (heartbeat is not None and time.time() - heartbeat > spec['max_stall_seconds'])):
                    os.killpg(proc.pid, signal.SIGTERM)
                    try:
                        proc.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        os.killpg(proc.pid, signal.SIGKILL)
                        proc.wait()
                code = proc.poll()
                if code is not None:
                    exits[str(shard)] = {'worker_pid': proc.pid, 'worker_identity': identity, 'gpu': gpu,
                        'exit_code': code, 'worker_lifecycle_seconds': time.monotonic() - tick}
                    atomic(root / 'exits_progress.json', {'exits': exits})
                    del running[shard]
            first_status = root / 'shard_0/status.json'
            first_verified = (first_status.exists() and read(first_status).get('attempts', 0) > 0)
            if '0' in exits and exits['0']['exit_code'] != 0 and not first_verified:
                write_json(root / 'initialization_stop.json', {'unstarted_shards': waiting,
                    'reason': 'First worker failed before a valid formal score; no duplicate startup retries'})
                waiting.clear()
            if waiting and (waiting[0] == 0 or first_verified):
                raw = subprocess.check_output(['nvidia-smi', '--query-gpu=index,uuid,memory.used,utilization.gpu',
                    '--format=csv,noheader,nounits'], text=True)
                busy = {x[2] for x in running.values()}
                available = [(int(a), uuid.strip()) for a, uuid, b, c in [line.split(',') for line in raw.splitlines()]
                             if int(b) < 512 and int(c) < 5 and int(a) not in busy]
                for gpu, uuid in available:
                    if not waiting:
                        break
                    try:
                        gpu_status(uuid)
                        time.sleep(1)
                        before = gpu_status(uuid)
                    except RuntimeError:
                        continue
                    shard = waiting.pop(0)
                    log = (root / f'worker_{shard}.log').open('x')
                    handles.append(log)
                    env = dict(os.environ, CUDA_VISIBLE_DEVICES=uuid,
                        PYTHONPATH=str(root / 'source_snapshot'), HF_HUB_OFFLINE='1',
                        TRANSFORMERS_OFFLINE='1', PYTHONDONTWRITEBYTECODE='1',
                        OMP_NUM_THREADS='2', OPENBLAS_NUM_THREADS='2', MKL_NUM_THREADS='2')
                    tick = time.monotonic()
                    proc = subprocess.Popen([sys.executable, '-m', 'highlightjev.valen_score_pilot', 'worker',
                        '--root', str(root), '--shard', str(shard)], env=env,
                        stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
                    identity = process_identity(proc.pid)
                    running[shard] = (proc, tick, gpu, identity)
                    atomic(root / f'worker_{shard}_identity.json', identity)
                    atomic(root / f'worker_{shard}_launch.json', {'gpu_index': gpu, 'gpu_uuid': uuid,
                        'before': before, 'worker_identity': identity, 'time': time.time()})
                    if shard == 0 and not first_verified:
                        break
            if waiting and time.monotonic() - began > spec['max_queue_seconds']:
                write_json(root / 'queue_timeout.json', {'unstarted_shards': waiting})
                waiting.clear()
            if running or waiting:
                time.sleep(5)
    finally:
        for shard, (proc, tick, gpu, identity) in running.items():
            if proc.poll() is None:
                os.killpg(proc.pid, signal.SIGTERM)
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    os.killpg(proc.pid, signal.SIGKILL)
                    proc.wait()
            exits[str(shard)] = {'worker_pid': proc.pid, 'worker_identity': identity, 'gpu': gpu,
                'exit_code': proc.returncode, 'worker_lifecycle_seconds': time.monotonic() - tick}
        for handle in handles:
            handle.close()
        atomic(root / 'all_workers_exited.json', {'exits': exits, 'status': 'exited'})
    with (root / 'evaluation.log').open('x') as log:
        result = subprocess.run([spec['evaluation_python'], '-m', 'highlightjev.valen_score_pilot',
            'evaluate', '--root', str(root)], env=dict(os.environ, CUDA_VISIBLE_DEVICES='',
            PYTHONPATH=str(root / 'source_snapshot')), stdout=log, stderr=subprocess.STDOUT, timeout=1200)
    write_json(root / 'supervisor_complete.json', {'evaluation_exit_code': result.returncode,
        'workers_started': len(exits), 'new_worker_retries': 0, 'time': time.time()})


def metric_preflight(root):
    cpu_only()
    from .tg_value_pilot import metric_runtime

    _, qv, helpers, h5py, np = metric_runtime(BASELINE)
    synthetic = np.linspace(0, 5, 40)
    hd = helpers['hd_metrics'](synthetic, synthetic)
    sm = helpers['summary_metric'](synthetic, np.array([[0, 2], [2, 8], [8, 20], [20, 39]]),
                                   np.array([1, 1] + [0] * 38))
    write_json(root / 'metric_preflight.json', {'status': 'passed', 'python': sys.executable,
        'qv_evaluator': qv.__file__, 'h5py': h5py.__file__, 'synthetic_hd': hd,
        'synthetic_summary': sm, 'new_model_calls': 0, 'real_labels_opened': False})


def evaluate(root):
    cpu_only()
    from .audit_io import ledger_rows
    from .evaluate_l1 import validate_dense
    from .full_eval import paired_cluster_interval
    from .tg_mr_full import native_metrics
    from .tg_value_pilot import metric_runtime

    spec = verify(root)
    exits = read(root / 'all_workers_exited.json')
    if any(worker_is_alive(root, e) for e in exits['exits'].values()):
        raise RuntimeError('Model worker still alive')
    predictions, missing, frozen = {}, [], {}
    for row in spec['cases']:
        folder = root / 'cases' / row['key']
        if not (folder / 'complete.json').exists():
            missing.append(row['key'])
            continue
        for n, sha in read(folder / 'complete.json')['files'].items():
            if file_digest(folder / n) != sha:
                raise ValueError('Prediction changed')
            frozen[str(folder / n)] = sha
        predictions[row['key']] = {k: validate_dense(v, row['duration'], row['grid_seconds'])
                                  for k, v in read(folder / 'dense.json').items()}
    write_json(root / 'prediction_freeze.json', {'files': frozen, 'missing': missing,
        'labels_not_yet_read': True, 'denominator': 40})
    binding, qv, helpers, h5py, np = metric_runtime(BASELINE)
    for ds in ['qv', 'mr']:
        if file_digest(binding[ds + '_labels']) != binding[ds + '_labels_sha256']:
            raise ValueError('Evaluation labels changed')
    labels = {str(r['qid']): r for r in
              (json.loads(line) for line in Path(binding['qv_labels']).read_text().splitlines())}
    previous = read(BASELINE / 'results.json')
    arms = ['Valen_score_max', 'Valen_score_mean', *DIMENSIONS]
    per_case, shapes = {}, {}
    with h5py.File(binding['mr_labels'], 'r') as mr:
        for row in spec['cases']:
            curves = predictions.get(row['key'], dict.fromkeys(arms))
            metric = {}
            if row['dataset'] == 'qv':
                label = labels[str(row['qid'])]
                if label['vid'] != row['vid'] or label['query'] != row['query']:
                    raise ValueError('QV identity mismatch')
                truth = qv.mk_gt_scores(label) >= 4
                for arm, v in curves.items():
                    if v is not None and len(v) != len(truth):
                        raise ValueError('QV full timeline mismatch')
                    metric[arm] = {'VeryGood_mAP': 0., 'VeryGood_Hit1': 0.} if v is None else {
                        'VeryGood_mAP': 100 * float(np.mean([qv.compute_ap_from_tuple((0, j, truth[:, j], np.asarray(v)))[2]
                            for j in range(3)])), 'VeryGood_Hit1': 100 * float(truth[int(np.argmax(v))].max())}
            else:
                group = mr[row['vid']]
                gt, cps, summary = (np.asarray(group[k][:]) for k in ['gtscore', 'change_points', 'gt_summary'])
                metric = {a: native_metrics(v, gt, cps, summary, helpers) for a, v in curves.items()}
            for name in ['QA5', 'TG_single', 'TG5_max']:
                metric[name] = previous['per_case'][row['key']][name]
            per_case[row['key']] = metric
            shapes[row['key']] = {a: {'min': min(v), 'max': max(v), 'std': float(np.std(v)), 'unique': len(set(v))}
                                 for a, v in curves.items() if v is not None}
    summaries, paired = {}, {}
    for dataset in ['qv', 'mrhisum']:
        rows = [r for r in spec['cases'] if r['dataset'] == dataset]
        example = per_case[rows[0]['key']]
        summaries[dataset] = {a: {m: float(np.mean([per_case[r['key']][a][m] for r in rows]))
                                  for m in metrics} for a, metrics in example.items()}
        paired[dataset] = {a: {m: paired_cluster_interval(
            [per_case[r['key']]['Valen_score_max'][m] - per_case[r['key']][a][m] for r in rows],
            [r['source_video'] for r in rows]) for m in example['Valen_score_max']}
            for a in ['QA5', 'TG_single', 'TG5_max']}
    costs = []
    for shard in range(4):
        p = root / f'shard_{shard}/requests.jsonl'
        events, torn = ledger_rows(p) if p.exists() else ([], [])
        starts = [e for e in events if e['status'] == 'started']
        costs.append({'shard': shard, 'attempts': len(starts), 'tokens': sum(e['input_tokens'] for e in starts),
            'score_readouts_attempted': sum(e['readouts'] for e in starts),
            'completed': sum(e['status'] == 'complete' for e in events),
            'failed': sum(e['status'] == 'failed' for e in events), 'torn': torn,
            'sha256': file_digest(p) if p.exists() else None})
    limits = read(root / 'freeze.json')
    if (sum(c['attempts'] for c in costs) > limits['max_attempts'] or
            sum(c['tokens'] for c in costs) > limits['max_input_tokens']):
        raise ValueError('Independent Valen scope exceeded')
    if not missing and (sum(c['completed'] for c in costs) != limits['max_attempts'] or
            sum(c['score_readouts_attempted'] for c in costs) != limits['max_score_readouts'] or
            sum(c['tokens'] for c in costs) != limits['max_input_tokens']):
        raise ValueError('Complete predictions and charged calls do not agree')
    result = {'status': 'complete' if not missing else 'partial', 'completed': len(predictions),
        'denominators': {'qv': 20, 'mrhisum': 20}, 'missing': missing, 'summary': summaries,
        'per_case': per_case, 'paired_max_minus': paired, 'score_shapes': shapes, 'costs': costs,
        'worker_lifecycle': exits, 'comparison_limits': spec['comparison_limits'],
        'completed_old_predictions_rerun': 0}
    write_json(root / 'results.json', result)
    lines = ['# Valen-Decision-1.5-4B 五维 score：QV20 / Mr.HiSum20', '',
        f"完成 {len(predictions)}/40；所有指标均保留原20/20分母。失败清单及成本见 results.json。", '',
        '| 数据集/指标 | Valen max | Valen mean | VideoJev QA5 | 单query TG | 五维TG max |',
        '|---|---:|---:|---:|---:|---:|']
    for ds, summary in summaries.items():
        for m in summary['Valen_score_max']:
            values = [summary[a][m] for a in ['Valen_score_max', 'Valen_score_mean', 'QA5', 'TG_single', 'TG5_max']]
            lines.append(f"| {ds}/{m} | " + ' | '.join(f'{v:.4f}' for v in values) + ' |')
    lines += ['', '范围为已查看过的固定开发子集；不是全量或未见测试。',
        '沿用旧抽帧时间点、3秒窗口及五维等级，Valen原生score六档期望；主max、次mean均在评价前冻结。',
        '本轮更换checkpoint、输出头、tokenizer/模板、问题共享上下文、空间分辨率，且无U；不能把差异单独归因于score头。',
        '原模型预测只复用；模型不读取GT、旧评分或旧排名，没有记忆、回看、候选筛选及训练。',
        f"新增forward尝试 {sum(c['attempts'] for c in costs)}；逻辑输入token {sum(c['tokens'] for c in costs)}；生成token 0；重试0。",
        f"GPU生命周期 {sum(e['worker_lifecycle_seconds'] for e in exits['exits'].values()):.3f} 秒。",
        '', '来源：[Valen 原生接口](https://valen-team.github.io/docs/valen/quickstart/)；模型修订 '+MODEL_REVISION+'。']
    (root / 'REPORT.md').write_text('\n'.join(lines) + '\n')
    target = RESEARCH / 'docs/highlightjev_valen_score_qv20_mr20_results_2026-11-17.md'
    shutil.copy2(root / 'REPORT.md', target)
    write_json(root / 'complete.json', {'status': result['status'], 'results_sha256': file_digest(root / 'results.json'),
        'finished_at': time.time(), 'old_predictions_unchanged': True})


def main():
    parser = argparse.ArgumentParser(__doc__)
    parser.add_argument('action', choices=['prepare', 'freeze', 'worker', 'supervise', 'evaluate', 'metric_preflight'])
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--shard', type=int)
    args = parser.parse_args()
    if args.action == 'worker':
        worker(args.root, args.shard)
    else:
        globals()[args.action](args.root)


if __name__ == '__main__':
    main()
