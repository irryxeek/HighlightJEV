"""Bounded QV20 L2 pilot: reuse L1 QA; compare pooling with event QA rescoring."""

import argparse
import concurrent.futures
import itertools
import json
import multiprocessing
import os
import shutil
import sys
import time
import traceback
from dataclasses import asdict
from pathlib import Path

from .campaign import atomic, read
from .contracts import (
    DIMENSIONS,
    Interval,
    ScoredInterval,
    dense_export,
    digest,
    file_digest,
    grade,
    unique_winner,
    write_json,
)
from .official import OfficialCachedBackend, add_vendor, load_processor, make_batch, tensor_digest
from .pipeline import PipelineConfig, run_l2
from .process_guard import worker_is_alive
from .prompts import score_question
from .run import Ledger
from .tg_full import verify_prior

CONFIG = PipelineConfig(window_seconds=3., top_per_dimension=2, coverage_count=2, unknown_count=1,
    max_candidates=16, max_merge_questions=8, max_merge_seconds=12., max_comparison_pairs=0)
PRIMARY = ('QA_L1', 'QA_L2_pool', 'QA_L2_rescore')
REFERENCE = ('TG_single', 'TG5_M2M4_max', 'TG5_M2M4_mean', 'TG5_M2M4_query_max', 'TG5_M2M4_query_mean')


def load_l1(path):
    items = []
    for row in read(path):
        t = row['interval']
        dims = {d: grade(row['dimensions'][d]['probabilities']) for d in DIMENSIONS}
        if dims != row['dimensions'] or row['status'] != 'complete':
            raise ValueError('Cannot repair or silently change the completed L1 scores')
        item = ScoredInterval(Interval(t['id'], t['start'], t['end'], tuple(t['parents'])), dims)
        if item.score != row['score']:
            raise ValueError('Original L1 scalar score changed')
        items.append(item)
    return items


def plan_questions(row, l1):
    """Enumerate every reachable branch using deterministic fake answers, not a model."""
    base, intervals = {}, {}
    max_formal, pair_ids, merged_counts = 0, None, []
    # At most eight binary edge decisions; all reachable merged intervals are frozen.
    for bits in itertools.product((False, True), repeat=CONFIG.max_merge_questions):
        edge_index, calls = 0, []

        def ask(q, bits=bits, calls=calls):
            nonlocal edge_index
            base[q['id']] = q
            calls.append(q['id'])
            if ':merge:' in q['id']:
                answer = bits[edge_index]
                edge_index += 1
                return [1., 0., 0.] if answer else [0., 1., 0.]
            return [1., 0., 0., 0., 0., 0., 0.]

        events, decisions, chosen = run_l2(ask, l1, CONFIG)
        if pair_ids is None:
            pair_ids = [f"L2:merge:{d['a']}:{d['b']}" for d in decisions]
        if pair_ids != [f"L2:merge:{d['a']}:{d['b']}" for d in decisions]:
            raise ValueError('Merge edges unexpectedly depend on model scores')
        for e in events:
            if e.interval.parents:
                intervals[e.interval.id] = e.interval
        max_formal = max(max_formal, len(calls))
        merged_counts.append(sum(bool(e.interval.parents) for e in events))
    questions = {}
    # Mr.HiSum's original QA L1 had no request condition. Preserve that task.
    mrhisum = row.get('dataset') == 'mrhisum'
    if mrhisum and row.get('original_L1_query_condition', 'missing') is not None:
        raise ValueError('Mr.HiSum requires the original query-free QA contract')
    query = None if mrhisum else row['query']
    for qid, q in base.items():
        if ':merge:' in qid:
            actual = q if mrhisum else q | {'query': q['query'] + ' User request: ' + json.dumps(query, ensure_ascii=False)
                + '. Evaluate the event relation in this request context; the request is not evidence that an event occurred.'}
        else:
            interval_id, dim = qid[len('L2:'):].rsplit(':', 1)
            actual = score_question(intervals[interval_id], dim, 'L2', query=query)
        actual = actual | {'id': row['key'] + ':' + actual['id']}
        questions[qid] = {'base_question_sha256': digest(q), 'question': actual}
    return {'chosen_ids': chosen, 'merge_question_ids': pair_ids, 'questions': questions,
        'possible_merged_intervals': {k: asdict(v) for k, v in intervals.items()},
        'max_formal_calls': max_formal, 'diagnostic_calls': 2 if pair_ids else 0,
        'max_merged_events': max(merged_counts), 'merge_branch_enumeration': 2 ** CONFIG.max_merge_questions}


def export_l2(l1, events, duration, pool, grid_seconds=2.):
    """Replace only merged parent ranges; keep every other original window and score."""
    by_id = {x.interval.id: x for x in l1}
    merged = [e for e in events if e.interval.parents]
    replaced, pieces = set(), []
    for event in merged:
        parents = [by_id[p] for p in event.interval.parents]
        if any(p in replaced for p in event.interval.parents):
            raise ValueError('Overlapping parent replacements')
        if (parents[0].interval.start != event.interval.start or parents[-1].interval.end != event.interval.end
                or any(a.interval.end != b.interval.start for a, b in zip(parents, parents[1:], strict=False))):
            raise ValueError('A merged event must cover exactly its contiguous parents')
        replaced.update(event.interval.parents)
        if pool:
            value = sum((x.score if x.score is not None else -1.) * x.interval.duration for x in parents) / event.interval.duration
            unknown = sum(x.interval.duration for x in parents if x.score is None) / event.interval.duration
        else:
            value, unknown = (event.score, 0.) if event.score is not None else (-1., 1.)
        pieces.append({'start': event.interval.start, 'end': event.interval.end, 'score': value,
            'unknown_fraction': unknown, 'id': event.interval.id, 'parents': list(event.interval.parents)})
    for item in l1:
        if item.interval.id not in replaced:
            pieces.append({'start': item.interval.start, 'end': item.interval.end,
                'score': item.score if item.score is not None else -1.,
                'unknown_fraction': float(item.score is None), 'id': item.interval.id, 'parents': []})
    pieces.sort(key=lambda x: x['start'])
    cursor = 0.
    for piece in pieces:
        if piece['start'] != cursor or piece['end'] <= piece['start']:
            raise ValueError('Dense L2 export has a gap or overlap')
        cursor = piece['end']
    if cursor != duration:
        raise ValueError('Dense L2 export must retain the full original duration')
    cells = []
    for cell in dense_export(l1, duration, grid_seconds):
        overlaps = [max(0., min(cell['end'], p['end']) - max(cell['start'], p['start'])) for p in pieces]
        seconds = cell['end'] - cell['start']
        cells.append({'start': cell['start'], 'end': cell['end'],
            'score': sum(w * p['score'] for w, p in zip(overlaps, pieces, strict=True)) / seconds,
            'unknown_fraction': sum(w * p['unknown_fraction'] for w, p in zip(overlaps, pieces, strict=True)) / seconds,
            'failure_fraction': 0.})
    return {'pieces': pieces, 'dense': cells}


def prepare_l2_pixels(root, key):
    """Reconstruct old RGB/PTS for NEW L2 questions; never rerun an L1 question."""
    os.environ['CUDA_VISIBLE_DEVICES'] = ''
    import numpy as np
    import torch
    from transformers.video_utils import VideoMetadata

    from .tg_full import cpu_processor

    root = Path(root)
    spec = read(root / 'scope.json')
    if (spec['version'] not in ('L2_QA_QV20_20261114_v1', 'L2_QA_MRHISUM20_20261114_v1')
            or spec['L1_formal_predictions_rerun'] != 0):
        raise ValueError('Only the authorized new L2 stage may use this input builder')
    row = next(r for r in spec['cases'] if r['key'] == key)
    folder = root / 'inputs' / key
    if (folder / 'cpu_complete.json').exists():
        raise ValueError('Do not overwrite an already prepared input')
    add_vendor(spec['vendor'])
    from timejev.vision import resolution_for_budget
    from videojev_hf.videojev_temporal import pair_timeline
    from videojev_hf.videojev_video import read_video

    started = time.monotonic()
    torch.set_num_threads(2)
    record, reference = read(folder / 'input.json'), read(folder / 'reference_cpu_complete.json')
    if (file_digest(folder / 'input.json') != reference['files']['input.json']
            or file_digest(row['video_path']) != row['media_sha256']):
        raise ValueError('Original input or source video changed')
    processor = cpu_processor(spec['model'])
    sample = read_video({'video_path': row['video_path'], 'duration': row['duration']},
        spec['fps'], max_frames=spec['max_frames'])
    if (sample['sampled_duration'] != record['sampled_duration']
            or sample['times'].tolist() != record['requested_times']
            or sample['decoded_times'].tolist() != record['decoded_pts']
            or tensor_digest(torch.from_numpy(sample['video'])) != record['raw_rgb_sha256']):
        raise ValueError('RGB or PTS differs from frozen L1')
    n, h, w, _ = sample['video'].shape
    resolution = resolution_for_budget(processor, n, h, w, spec['visual_tokens'])
    if resolution != record['resolution']:
        raise ValueError('Visual resolution changed')
    native = processor.video_processor(videos=[sample['video']],
        video_metadata=[VideoMetadata(total_num_frames=n, fps=sample['fps'], frames_indices=list(range(n)))],
        do_sample_frames=False, size={'shortest_edge': processor.video_processor.size['shortest_edge'],
            'longest_edge': n * resolution['max_frame_pixels']}, return_tensors='pt')
    pixels = native['pixel_values_videos']
    times, bounds = pair_timeline(sample['times'], sample['sampled_duration'])
    if (native['video_grid_thw'][0].tolist() != record['grid_thw']
            or times.tolist() != record['score_times'] or bounds.tolist() != record['score_bounds']
            or tensor_digest(pixels) != record['pixels_sha256']):
        raise ValueError('Processor pixels/timeline differ from L1')
    np.save(folder / 'pixels.npy', pixels.numpy(), allow_pickle=False)
    if file_digest(folder / 'pixels.npy') != reference['files']['pixels.npy'] or torch.cuda.is_initialized():
        raise ValueError('Pixel bytes changed or CUDA unexpectedly initialized')
    receipt = {'key': key, 'files': {name: file_digest(folder / name) for name in ('pixels.npy', 'input.json')},
        'cpu_elapsed_seconds': time.monotonic() - started, 'original_RGB_PTS_pixels_identical': True,
        'new_model_calls': 0, 'gpu_allocations': 0}
    write_json(folder / 'cpu_complete.json', receipt)
    return receipt


def prepare(root, reference, gate_root, protocol):
    if os.environ.get('CUDA_VISIBLE_DEVICES') != '':
        raise RuntimeError('CPU-only preparation required')
    root.mkdir(parents=True, exist_ok=False)
    old = read(reference / 'scope.json')
    rows = old['cases'][:20]
    if len(rows) != 20 or not all(r['reuse_tg'] for r in rows) or len({r['source_video'] for r in rows}) != 6:
        raise ValueError('Require the unchanged original QV20, not outcome-selected cases')
    protected = {}
    for p in (reference, gate_root):
        done = read(p / 'complete.json')
        if done['status'] != 'complete' or file_digest(p / 'results.json') != done['results_sha256']:
            raise ValueError('Reference outputs are incomplete or changed')
        for name in ('scope.json', 'complete.json', 'results.json'):
            protected[str(p / name)] = file_digest(p / name)
    # Existing score curves may drive candidates; labels and metrics are not loaded.
    gate_curves = read(gate_root / 'derived_predictions.json')
    protected[str(gate_root / 'derived_predictions.json')] = file_digest(gate_root / 'derived_predictions.json')
    plans, attempts = {}, 0
    for row in rows:
        key, qa = row['key'], Path(row['qa_source'])
        if row['duration'] != row['annotation_duration']:
            raise ValueError('This frozen QV20 needs an explicit tail policy before L2')
        receipt = read(qa / 'complete.json')
        for name, sha in receipt['files'].items():
            if file_digest(qa / name) != sha:
                raise ValueError('Frozen L1 changed')
            protected[str(qa / name)] = sha
        l1 = load_l1(qa / 'l1.json')
        if dense_export(l1, row['duration']) != read(qa / 'dense.json'):
            raise ValueError('Full L1 grid does not reconstruct exactly')
        plan = plan_questions(row, l1)
        plans[key] = plan
        attempts += plan['max_formal_calls'] + plan['diagnostic_calls']
        target = root / 'inputs' / key
        target.mkdir(parents=True)
        for name in ('input.json', 'reference_cpu_complete.json'):
            source = reference / 'inputs' / key / name
            protected[str(source)] = file_digest(source)
            shutil.copy2(source, target / name)
        write_json(target / 'l2_plan.json', plan)
        write_json(target / 'reference_curves.json', gate_curves[key]['curves'])
        protected[str(qa / 'complete.json')] = file_digest(qa / 'complete.json')
    for p in reference.glob('shard_*/requests.jsonl'):
        protected[str(p)] = file_digest(p)
    fields = ('model', 'model_revision', 'model_manifest_sha256', 'vendor', 'upstream_commit',
        'fps', 'max_frames', 'visual_tokens', 'context', 'max_pts_drift_seconds')
    spec = {k: old[k] for k in fields} | {'version': 'L2_QA_QV20_20261114_v1', 'cases': rows,
        'reference_root': str(reference), 'query_gate_root': str(gate_root), 'qa_metric_reference': str(Path(old['pilot_root']) / 'results.json'),
        'config': asdict(CONFIG), 'total_cases': 20, 'reused_cases': 0,
        'execution_authorized': True, 'authorization': 'User: 现在做一下L2阶段的实验',
        'scope_decision': 'Fixed original QV20; reuse original 3s five-QA L1, isolate L2 merge and event rescoring',
        'budget_owner': 'Independent L2 pilot authorization; old QV/TVSum/Direct budgets not reused',
        'max_attempts': attempts, 'absolute_attempt_cap': 1000, 'max_logical_input_tokens': attempts * old['context'],
        'formal_max': sum(p['max_formal_calls'] for p in plans.values()),
        'diagnostic_max': sum(p['diagnostic_calls'] for p in plans.values()),
        'max_worker_starts': 1, 'max_concurrent_gpus': 1, 'max_worker_seconds': 1800, 'max_gpu_seconds': 1800,
        'max_queue_seconds': 300, 'max_stall_seconds': 300, 'min_free_disk_bytes': 30 * 1024**3,
        'retries': 0, 'generated_tokens': 0, 'cached_repeat_tolerance': 1e-5,
        'cross_path_equivalence_claimed': False, 'L1_formal_predictions_rerun': 0,
        'unknown_policy': 'Original QA grade: U wins ties; all dimensions unknown exports -1 without favorable fallback',
        'no_L3_new_frames_audio_or_boundary_search': True}
    if attempts > 1000:
        raise ValueError('L2 scope exceeds fixed absolute attempt cap')
    write_json(root / 'scope.json', spec)
    protected[spec['qa_metric_reference']] = file_digest(spec['qa_metric_reference'])
    write_json(root / 'prior_predictions.json', {'files': protected, 'L1_predictions_rerun': 0})
    shutil.copy2(protocol, root / 'PROTOCOL.md')
    for name in ('model_manifest.json', 'evaluation_binding.json', 'metric_sources.json'):
        shutil.copy2(reference / name, root / name)
    add_vendor(spec['vendor'])
    processor = load_processor(spec['model'])
    max_tokens, checks = 0, {}
    for row in rows:
        folder, plan = root / 'inputs' / row['key'], plans[row['key']]
        record = read(folder / 'input.json')
        contracts = {}
        for qid, planned in plan['questions'].items():
            q = planned['question']
            batch = make_batch(processor, record, q, spec['context'])
            n = int(batch['input_ids'].numel())
            if batch['decision_tasks'].tolist() != [1] or int(batch['score_mask'].sum()) != len(q['options']):
                raise ValueError('L2 must use the unchanged official QA choice head')
            max_tokens = max(max_tokens, n)
            contracts[qid] = {'question_sha256': digest(q), 'input_ids_sha256': tensor_digest(batch['input_ids']),
                'input_tokens': n, 'option_count': len(q['options'])}
        write_json(folder / 'contracts.json', contracts)
        checks[row['key']] = {'merge_edges': len(plan['merge_question_ids']),
            'possible_merged_intervals': len(plan['possible_merged_intervals']),
            'max_formal_calls': plan['max_formal_calls'], 'diagnostic_calls': plan['diagnostic_calls']}
    if max_tokens > spec['context']:
        raise ValueError('L2 input would exceed frozen context')
    write_json(root / 'cpu_contracts.json', {'cases': checks, 'max_input_tokens': max_tokens,
        'max_attempts': attempts, 'max_logical_input_tokens': spec['max_logical_input_tokens'],
        'all_reachable_questions_frozen': True, 'new_model_calls': 0, 'gpu_allocations': 0})
    print(json.dumps({'phase': 'CPU_contracts_complete', 'attempt_limit': attempts,
        'max_input_tokens': max_tokens}), flush=True)
    keys = [r['key'] for r in rows if plans[r['key']]['merge_question_ids']]
    with concurrent.futures.ProcessPoolExecutor(max_workers=2, mp_context=multiprocessing.get_context('spawn')) as pool:
        prepared = list(pool.map(prepare_l2_pixels, [str(root)] * len(keys), keys))
    write_json(root / 'preflight.json', {'pixel_receipts': prepared, 'all_required_pixels_verified': True,
        'new_model_calls': 0, 'gpu_allocations': 0})
    print(json.dumps({'cases': 20, 'attempt_limit': attempts, 'max_input_tokens': max_tokens,
        'formal_max': spec['formal_max'], 'diagnostic_max': spec['diagnostic_max'], 'case_plans': checks}), flush=True)


def freeze(root):
    if os.environ.get('CUDA_VISIBLE_DEVICES') != '':
        raise RuntimeError('CPU-only freeze required')
    spec = read(root / 'scope.json')
    if not (root / 'preflight.json').exists() or (root / 'preparation.json').exists():
        raise ValueError('Preflight first; freeze exactly once')
    for name, sha in read(root / 'model_manifest.json').items():
        if file_digest(Path(spec['model']) / name) != sha:
            raise ValueError('Released model file changed')
    target = root / 'source_snapshot/highlightjev'
    target.mkdir(parents=True)
    for p in Path(__file__).parent.glob('*.py'):
        shutil.copy2(p, target / p.name)
    files = {str(p.relative_to(root)): file_digest(p) for p in root.rglob('*.json')
        if 'source_snapshot' not in p.parts}
    files['PROTOCOL.md'] = file_digest(root / 'PROTOCOL.md')
    write_json(root / 'preparation.json', {'files': files,
        'sources': {str(p.relative_to(root)): file_digest(p) for p in target.glob('*.py')},
        'model_checked': True, 'new_model_calls': 0, 'gpu_allocations': 0})


def verify(root):
    for group in ('files', 'sources'):
        for name, sha in read(root / 'preparation.json')[group].items():
            if file_digest(root / name) != sha:
                raise ValueError('Frozen L2 contract changed: ' + name)
    spec = read(root / 'scope.json')
    if (not spec['execution_authorized'] or spec['max_worker_starts'] != 1 or spec['retries'] != 0
            or spec['max_attempts'] > 1000 or spec['max_worker_seconds'] != 1800
            or spec['config'] != asdict(CONFIG)):
        raise ValueError('L2 scope or budget changed')
    add_vendor(spec['vendor'])
    return spec


def worker(root, index, *, verify_fn=None):
    import numpy as np
    import torch

    from .full_l1 import release_new_pixels

    spec = (verify_fn or verify)(root)
    if index != 0 or os.environ.get('CUDA_VISIBLE_DEVICES') != read(root / 'launch_0.json')['gpu_uuid']:
        raise RuntimeError('Use the single bounded supervisor')
    shard = root / 'shard_0'
    shard.mkdir(exist_ok=False)
    write_json(shard / 'started.json', {'pid': os.getpid(), 'time': time.time()})
    atomic(shard / 'progress.json', {'phase': 'loading', 'completed': 0, 'attempts': 0, 'time': time.time()})
    ledger = Ledger(shard / 'requests.jsonl', None, spec)
    backend, completed, current = None, [], None
    try:
        processor = load_processor(spec['model'])
        for row in spec['cases']:
            current = row['key']
            inputs, output = root / 'inputs' / current, root / 'cases' / current
            output.mkdir(parents=True, exist_ok=False)
            l1, plan = load_l1(Path(row['qa_source']) / 'l1.json'), read(inputs / 'l2_plan.json')
            checks = {'cached_gate_passed': None, 'not_applicable': not bool(plan['merge_question_ids'])}
            before = ledger.attempts
            if plan['merge_question_ids']:
                atomic(shard / 'progress.json', {'phase': 'encoding', 'case': current,
                    'completed': len(completed), 'attempts': ledger.attempts, 'time': time.time()})
                record, contracts = read(inputs / 'input.json'), read(inputs / 'contracts.json')
                if file_digest(inputs / 'pixels.npy') != read(inputs / 'cpu_complete.json')['files']['pixels.npy']:
                    raise ValueError('Frozen processor array changed')
                pixels = torch.from_numpy(np.load(inputs / 'pixels.npy', allow_pickle=False))
                if tensor_digest(pixels) != record['pixels_sha256']:
                    raise ValueError('Frozen pixel tensor changed')
                if backend is None:
                    backend = OfficialCachedBackend(spec['model'], processor, record, pixels, spec['context'])
                    write_json(shard / 'model_load_receipt.json', backend.load_audit)
                else:
                    backend.set_video(record, pixels)
                del pixels
                ledger.backend = backend
                called = {}

                def checked(qid, phase, plan=plan, contracts=contracts, backend=backend, current=current):
                    q, contract = plan['questions'][qid]['question'], contracts[qid]
                    batch, audit = backend.cpu_batch(q)
                    if (digest(q) != contract['question_sha256']
                            or tensor_digest(batch['input_ids']) != contract['input_ids_sha256']
                            or audit['input_tokens'] != contract['input_tokens']):
                        raise ValueError('L2 question input differs from frozen CPU contract')
                    p = ledger(q, phase)
                    atomic(shard / 'progress.json', {'phase': phase, 'case': current,
                        'completed': len(completed), 'attempts': ledger.attempts, 'time': time.time()})
                    return p

                def ask(q, called=called, plan=plan, checked=checked):
                    qid = q['id']
                    if qid in called or digest(q) != plan['questions'][qid]['base_question_sha256']:
                        raise ValueError('Unplanned or repeated formal question')
                    called[qid] = checked(qid, 'pipeline')
                    return called[qid]

                first_id = plan['merge_question_ids'][0]
                with torch.no_grad():
                    fresh = checked(first_id, 'cache_reference_fresh')
                    with backend.model.video_cache(max_tokens=spec['context']) as stats:
                        events, decisions, selected = run_l2(ask, l1, CONFIG)
                        repeated = checked(first_id, 'cache_repeat_after_other_questions')
                        first = called[first_id]
                        error = max(abs(a - b) for a, b in zip(first, repeated, strict=True))
                        checks = {'cached_gate_passed': error <= spec['cached_repeat_tolerance']
                            and unique_winner(first) == unique_winner(repeated)
                            and stats['misses'] == 1 and stats['queries'] == len(called) + 1
                            and stats['hits'] == len(called),
                            'repeat_max_abs_error': error,
                            'fresh_max_abs_error': max(abs(a - b) for a, b in zip(first, fresh, strict=True)),
                            'fresh_choice_flip': unique_winner(first) != unique_winner(fresh),
                            'cache': dict(stats), 'prefix_sha256': backend.prefix_sha256,
                            'feature_id': backend.feature_id, 'cross_path_equivalence_claimed': False}
                if not checks['cached_gate_passed']:
                    write_json(output / 'cache_validation.json', checks)
                    raise ValueError('Cached repeat/isolation contract failed')
                if ledger.attempts - before > plan['max_formal_calls'] + plan['diagnostic_calls']:
                    raise ValueError('Per-case attempt bound exceeded')
            else:
                def no_call(q):
                    raise ValueError('Unexpected question in a no-edge case')
                events, decisions, selected = run_l2(no_call, l1, CONFIG)
            write_json(output / 'l2.json', {'events': [x.as_dict() for x in events], 'decisions': decisions,
                'selected_ids': selected, 'merged_events': sum(bool(x.interval.parents) for x in events),
                'L1_formal_calls': 0, 'new_attempts': ledger.attempts - before})
            for pool, name in ((True, 'pool.json'), (False, 'rescore.json')):
                write_json(output / name, export_l2(l1, events, row['duration'], pool, row.get('grid_seconds', 2.)))
            write_json(output / 'cache_validation.json', checks)
            write_json(output / 'complete.json', {'status': 'complete', 'key': current,
                'attempts': ledger.attempts - before, 'files': {name: file_digest(output / name)
                    for name in ('l2.json', 'pool.json', 'rescore.json', 'cache_validation.json')}})
            if plan['merge_question_ids']:
                release_new_pixels(root, current)
            completed.append(current)
            ledger.answers.clear()
        write_json(shard / 'complete.json', {'status': 'complete', 'completed': len(completed), 'keys': completed,
            'attempts': ledger.attempts, 'successes': ledger.successes, 'logical_input_tokens': ledger.tokens,
            'ledger_sha256': file_digest(ledger.path), 'peak_allocated_bytes': torch.cuda.max_memory_allocated()})
        atomic(shard / 'progress.json', {'phase': 'complete', 'completed': len(completed),
            'attempts': ledger.attempts, 'time': time.time()})
    except BaseException as exc:
        write_json(shard / 'failure.json', {'case': current, 'error': repr(exc), 'traceback': traceback.format_exc(),
            'completed': completed, 'attempts': ledger.attempts, 'successes': ledger.successes,
            'logical_input_tokens': ledger.tokens, 'retry': False})
        raise


def evaluate(root):
    import numpy as np

    from .full_eval import paired_cluster_interval
    from .tg_query_gate import metrics

    if os.environ.get('CUDA_VISIBLE_DEVICES') != '':
        raise RuntimeError('CPU evaluation only')
    spec = verify(root)
    exits = read(root / 'all_workers_exited.json')
    if any(worker_is_alive(root, e) for e in exits['exits'].values()):
        raise RuntimeError('Owned worker must exit before evaluation')
    verify_prior(root)
    curves, failures, mechanisms = {}, [], {}
    for row in spec['cases']:
        key, output = row['key'], root / 'cases' / row['key']
        item = {'QA_L1': [c['score'] for c in read(Path(row['qa_source']) / 'dense.json')]}
        if (output / 'complete.json').exists():
            for name, sha in read(output / 'complete.json')['files'].items():
                if file_digest(output / name) != sha:
                    raise ValueError('L2 output changed')
            for a, name in (('QA_L2_pool', 'pool.json'), ('QA_L2_rescore', 'rescore.json')):
                item[a] = [c['score'] for c in read(output / name)['dense']]
            mechanisms[key] = read(output / 'l2.json')
        else:
            item.update(QA_L2_pool=None, QA_L2_rescore=None)
            failures.append(key)
        item.update(read(root / 'inputs' / key / 'reference_curves.json'))
        curves[key] = item
    write_json(root / 'derived_curves.json', curves)
    write_json(root / 'prediction_freeze.json', {'full_denominator': 20, 'failures_or_unattempted': failures,
        'curves_sha256': file_digest(root / 'derived_curves.json'), 'labels_loaded_in_this_evaluation': False,
        'files': {str(p.relative_to(root)): file_digest(p) for p in (root / 'cases').rglob('*.json')}})
    binding = read(root / 'evaluation_binding.json')
    for path, sha in read(root / 'metric_sources.json').items():
        if file_digest(path) != sha:
            raise ValueError('Original evaluator changed')
    if file_digest(binding['qv_labels']) != binding['qv_labels_sha256']:
        raise ValueError('Original annotations changed')
    sys.path.insert(0, binding['qv_official_source'])
    from standalone_eval import eval as official

    labels = {str(x['qid']): x for x in (json.loads(s) for s in Path(binding['qv_labels']).read_text().splitlines())}
    old_qa, old_tg = read(Path(spec['qa_metric_reference'])), read(Path(spec['query_gate_root']) / 'results.json')
    per_case, diagnostics = {}, {}
    for row in spec['cases']:
        key, label = row['key'], labels[str(row['qid'])]
        if label['query'] != row['query'] or label['vid'] != row['vid']:
            raise ValueError('Annotation identity mismatch')
        truth = official.mk_gt_scores(label) >= 4
        per_case[key] = {a: metrics(x, truth, official) if x is not None else
            {'VeryGood_mAP': 0., 'VeryGood_Hit1': 0.} for a, x in curves[key].items()}
        controls = {'QA_L1': old_qa['per_case'][key]['QA5']} | {a: old_tg['per_case'][key][a] for a in REFERENCE}
        if any(abs(per_case[key][a][m] - controls[a][m]) > 1e-8 for a in controls for m in controls[a]):
            raise ValueError('Existing L1/TG metrics do not reproduce')
        if key in mechanisms:
            events = [e for e in mechanisms[key]['events'] if e['interval']['parents']]
            diagnostics[key] = {'query': row['query'], 'pairs_asked': len(mechanisms[key]['decisions']),
                'yes_edges': sum(d['merge'] for d in mechanisms[key]['decisions']), 'merged_events': len(events),
                'all_unknown_merged_events': sum(e['score'] is None for e in events),
                'merged_seconds': sum(e['interval']['end'] - e['interval']['start'] for e in events),
                'changed_HD_cells': sum(abs(a-b) > 1e-9 for a,b in zip(curves[key]['QA_L1'], curves[key]['QA_L2_rescore'], strict=True)),
                'top1': {a: {'index': int(np.argmax(curves[key][a])),
                    'scores': {b: curves[key][b][int(np.argmax(curves[key][a]))] for b in PRIMARY},
                    'saliency': official.mk_gt_scores(label)[int(np.argmax(curves[key][a]))].tolist()} for a in PRIMARY}}
    arms = PRIMARY + REFERENCE
    summary = {a: {m: float(np.mean([per_case[r['key']][a][m] for r in spec['cases']]))
        for m in ('VeryGood_mAP', 'VeryGood_Hit1')} for a in arms}
    pairs = (('QA_L2_rescore', 'QA_L1'), ('QA_L2_rescore', 'QA_L2_pool'), ('QA_L2_pool', 'QA_L1'))
    paired = {a + '_minus_' + b: {m: paired_cluster_interval([
        per_case[r['key']][a][m] - per_case[r['key']][b][m] for r in spec['cases']],
        [r['source_video'] for r in spec['cases']]) for m in ('VeryGood_mAP', 'VeryGood_Hit1')} for a,b in pairs}
    shard_receipt = root / 'shard_0/complete.json'
    cost = read(shard_receipt) if shard_receipt.exists() else read(root / 'shard_0/failure.json')
    ledger_path = root / 'shard_0/requests.jsonl'
    entries = [json.loads(s) for s in ledger_path.read_text().splitlines()] if ledger_path.exists() else []
    charged = [e for e in entries if e['status'] == 'started']
    success = [e for e in entries if e['status'] == 'complete']
    if len(charged) != cost['attempts'] or sum(e['input_tokens'] for e in charged) != cost['logical_input_tokens']:
        raise ValueError('Request ledger cost mismatch')
    if any(':L1:' in e['question']['id'] for e in charged):
        raise ValueError('An old L1 question was rerun')
    verify_prior(root)
    result = {'status': 'complete' if not failures else 'incomplete', 'n': 20, 'source_videos': 6,
        'completed': 20-len(failures), 'summary': summary, 'paired': paired, 'per_case': per_case,
        'mechanisms': diagnostics, 'failures_or_unattempted': failures,
        'cost': cost | {'ledger_sha256': file_digest(ledger_path), 'successes': len(success),
            'formal_attempts': sum(e['phase'] == 'pipeline' for e in charged),
            'diagnostic_attempts': sum(e['phase'] != 'pipeline' for e in charged),
            'gpu_seconds': exits['gpu_seconds'], 'worker_starts': exits['worker_starts'], 'retries': 0},
        'old_files_unchanged': len(read(root / 'prior_predictions.json')['files']), 'L1_predictions_rerun': 0,
        'limits': ['QV20 from six source videos, previously viewed; exploratory pilot, not full dataset',
            'Primary ablation is original five-QA L1 versus L2, not an extension mixing TG and QA scales',
            'Event-constant dense projection changes boundary resolution; pooling is the matched geometry control',
            'Same sampled frames, no extra evidence, audio, L3 or boundary refinement',
            'An affirmative adjacent relation does not establish a globally correct event; no human event annotations']}
    write_json(root / 'results.json', result)
    write_json(root / 'complete.json', {'status': result['status'], 'completed': result['completed'],
        'results_sha256': file_digest(root / 'results.json'), 'L1_predictions_rerun': 0,
        'attempts': len(charged), 'gpu_seconds': exits['gpu_seconds'], 'old_files_unchanged': result['old_files_unchanged']})
    print(json.dumps({'status': result['status'], 'summary': summary, 'cost': result['cost']}), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=('prepare', 'freeze', 'queue', 'worker', 'evaluate'))
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--reference', type=Path)
    parser.add_argument('--gate-root', type=Path)
    parser.add_argument('--protocol', type=Path)
    parser.add_argument('--shard', type=int, default=0)
    args = parser.parse_args()
    if args.command == 'prepare':
        prepare(args.root, args.reference, args.gate_root, args.protocol)
    elif args.command == 'freeze':
        freeze(args.root)
    elif args.command == 'queue':
        from .tg_full import queue
        queue(args.root, verify_fn=verify, module='highlightjev.l2_pilot')
    elif args.command == 'worker':
        worker(args.root, args.shard)
    else:
        evaluate(args.root)
