"""M2/M4 TG prompt-only transfer on the exact completed QV20 and Mr.HiSum20 scope."""

import argparse
import json
import os
import shutil
import zipfile
from collections import Counter
from pathlib import Path

from . import tg_full
from . import tg_value_pilot as base
from .campaign import read
from .contracts import DIMENSIONS, digest, file_digest, write_json
from .official import add_vendor, load_processor, make_batch, tensor_digest
from .process_guard import worker_is_alive
from .tg_pilot import project_curve

VERSION = 'm2_m4_TG_QV20_Mr20_20261114_v1'
ZIP_SHA256 = '2da43b7b83e3a4c0b3701cc2446a0df6b3ab6b68e7a5d2412f7cf5bc9e000bfc'
RULES = {
    'outcome': 'a consequential result, reveal, or state change provides an independently watchable '
        'benefit. A preview, promise, introduction, or preparation alone is not a completed result; '
        'an unsuccessful outcome can still be consequential',
    'information': 'the viewer can learn reusable knowledge, a concrete explanation, demonstration, '
        'instruction, or conclusion, decision-relevant facts, or substantive testimony from visible '
        'evidence. Merely naming a place, schedule, itinerary, activity start, or routine status is '
        'insufficient. Talking without information gain is not automatically informational value; '
        'visible talking alone does not establish the meaning of speech',
    'affect': 'a clearly triggered and observable emotional response provides an independently '
        'watchable benefit. The event or stimulus and its connection to the reaction must be supported. '
        'The presence of a reacting person or a routine social expression alone is insufficient',
    'kinetic': 'a skilled, difficult, risky, fast, physically impactful, or meaningfully completed '
        'action provides an independently watchable benefit. Motion alone, generic walking, routine '
        'preparation, or a functional transition is insufficient. An embedded dance, performance, or '
        'demonstration can have its own action value',
    'sensory': 'a sustained, self-contained, distinctive visual or aesthetic experience provides '
        'an independently watchable benefit, such as scenery, architecture, food, craft, artwork, '
        'performance, or atmosphere. It can qualify without speech or a plot result. A brief clear '
        'view, attractive scenery without a sustained experience, generic walking, or a functional '
        'transition alone is insufficient',
}
COMMON = (
    'Apply the removal test to this value: omitting the corresponding episode would lose a '
    'non-trivial independently watchable benefit of the specified type. Locate moments contributing '
    'this benefit within the coherent episode; an individual time cell need not contain the entire '
    'episode. Setup, transition, or aftermath without independent viewing benefit is context only. '
    'Do not dismiss content solely because it is routine, conversational, quiet, low-motion, a vlog, '
    'or lacks narration. Embedded or quoted content can have its own viewing value. '
    'Only sampled visual observations, including actually readable text, are available. '
    'Do not invent activity between sampled frames or infer absent modalities. Missing observation '
    'does not prove an event is false. '
)
OLD_SUFFIX = ('Assess contribution in the context of the main event, not mere presence or topic relevance. '
              'Use visible evidence; do not infer unheard speech or audio.')


def prompt_spec():
    return {'version': VERSION, 'rules': RULES.copy(), 'common': COMMON, 'unchanged_suffix': OLD_SUFFIX,
        'mapping': dict(zip(DIMENSIONS, ('outcome', 'informational', 'affective', 'kinetic', 'sensory'), strict=True)),
        'source_sections': {'M2_高光发现.md': 'Original Prompt: removal test, recall-first check, five values and modality rules',
            'M4_联合纠错.md': 'Original Prompt: independently watchable benefit and value eligibility'},
        'adaptations': ['Pure visual evidence including readable text; no new audio, ASR or OCR input',
            'TG time cells may contribute to a complete episode; no segmentation/boundary change',
            'Native grounding output has no explicit U and cannot implement the full uncertainty contract'],
        'not_implemented': ['Evidence/reason text', 'M4 correction calls', 'M3/M5/M6', 'top-two-value restriction',
            'ordinal grades', 'new score calibration or fusion', 'agent or rewatch']}


def value_questions(row):
    old = base.value_questions(row)
    prefix = (f'Within moments satisfying the user request {json.dumps(row["query"], ensure_ascii=False)}, '
              if row['dataset'] == 'qv' else 'Within this video, ')
    return [q | {'query': prefix + 'locate highlight moments where ' + RULES[d] + '. ' + COMMON + OLD_SUFFIX}
        for d, q in zip(DIMENSIONS, old, strict=True)]


def check_plan(spec):
    base.check_plan(spec, descriptions=RULES)
    if (spec['version'] != VERSION or spec['prompt_spec'] != prompt_spec()
            or spec['prompt_sha256'] != digest(prompt_spec()) or spec['reference_value_arm'] != 'TG5_original_max'):
        raise ValueError('Frozen M2/M4 prompt treatment changed')


def visual_prefix(ids, vision_end_id, video_token_id):
    """Use the official Cached split, not query_indices (the final decide token)."""
    ends = [i for i in range(1, len(ids)) if ids[i] == vision_end_id and ids[i - 1] == video_token_id]
    if not ends:
        raise ValueError('No official visual prefix boundary')
    return ids[:ends[-1] + 1]


def prepare(root, reference, package):
    if os.environ.get('CUDA_VISIBLE_DEVICES') != '':
        raise RuntimeError('CPU-only prompt preparation')
    source = base.verify(reference)
    tg_full.verify_prior(reference)
    receipt = read(reference / 'complete.json')
    if receipt['status'] != 'complete' or receipt['results_sha256'] != file_digest(reference / 'results.json'):
        raise ValueError('The existing forty-case TG reference must be complete')
    if file_digest(package / 'original.zip') != ZIP_SHA256:
        raise ValueError('Original attachment archive changed')
    with zipfile.ZipFile(package / 'original.zip') as archive:
        for name in archive.namelist():
            if archive.read(name) != (package / Path(name).name).read_bytes():
                raise ValueError('Extracted rule file differs from the original attachment')
    root.mkdir(parents=True, exist_ok=False)
    protected = dict(read(reference / 'prior_predictions.json')['files'])
    for p in reference.rglob('*'):
        if p.is_file() and '__pycache__' not in p.parts and p.suffix in ('.json', '.jsonl', '.py', '.md', '.log'):
            tg_full.protect(p, protected)
    for p in package.iterdir():
        if p.is_file():
            tg_full.protect(p, protected)
    rows = []
    for row in source['cases']:
        key = row['key']
        rows.append(row | {'value_tg_source': str(reference / 'cases' / key)})
        target = root / 'inputs' / key
        target.mkdir(parents=True)
        for name in ('input.json', 'reference_cpu_complete.json'):
            shutil.copy2(reference / 'inputs' / key / name, target / name)
    spec = source | {'version': VERSION, 'cases': rows, 'value_descriptions': RULES,
        'prompt_spec': prompt_spec(), 'prompt_sha256': digest(prompt_spec()),
        'reference_value_root': str(reference), 'reference_value_arm': 'TG5_original_max',
        'authorization': 'User: 按压缩包M2/M4规则改写五维TG，在同样QV20和Mr.HiSum20再测，输入和选片器不变，比较三个旧对照',
        'budget_owner': 'Independent user-authorized M2/M4 TG prompt transfer; no old allowances transferred',
        'prompt_length_confound': 'Different rule wording and longer text are joint changes, not a clause-level causal test',
        'selection': 'Exact40 in the original five-value TG scope, same order; all inputs and three baselines reused'}
    check_plan(spec)
    write_json(root / 'scope.json', spec)
    write_json(root / 'prior_predictions.json', {'files': protected, 'completed_predictions_rerun': 0})
    for name in ('model_manifest.json', 'evaluation_binding.json', 'metric_sources.json'):
        shutil.copy2(reference / name, root / name)
    write_json(root / 'package_prompt_manifest.json', {'prompt': prompt_spec(),
        'files': {str(p): file_digest(p) for p in package.iterdir() if p.is_file()},
        'original_archive_sha256': ZIP_SHA256})
    add_vendor(spec['vendor'])
    processor = load_processor(spec['model'])
    markers = [processor.tokenizer.convert_tokens_to_ids(s) for s in ('<|vision_end|>', '<|video_pad|>')]
    tokens, maximum, deltas, examples = 0, 0, [], {}
    for row in rows:
        key = row['key']
        record = read(root / 'inputs' / key / 'input.json')
        old_contracts = read(reference / 'inputs' / key / 'tg5_contracts.json')
        contracts = []
        for d, q, old in zip(DIMENSIONS, value_questions(row), old_contracts, strict=True):
            batch = make_batch(processor, record, q, spec['context'])
            old_batch = make_batch(processor, record, old['question'], spec['context'])
            if (q['id'] != old['question']['id'] or q['task'] != old['question']['task']
                    or batch['decision_tasks'].tolist() != [0]
                    or batch['score_mask'].sum().item() != record['grid_thw'][0]
                    or tensor_digest(old_batch['input_ids']) != old['input_ids_sha256']
                    or tensor_digest(batch['score_mask']) != old['score_mask_sha256']):
                raise ValueError('Non-text question/output contract changed')
            prefix = visual_prefix(batch['input_ids'][0].tolist(), *markers)
            if prefix != visual_prefix(old_batch['input_ids'][0].tolist(), *markers):
                raise ValueError('Question rewrite changed the visual/time prefix')
            prefix_sha = tensor_digest(batch['input_ids'][0, :len(prefix)])
            if prefix_sha != read(reference / 'cases' / key / 'cache_validation.json')['prefix_sha256']:
                raise ValueError('Visual prefix differs from the completed reference execution')
            count = batch['input_ids'].numel()
            contracts.append({'question': q, 'input_tokens': count, 'input_ids_sha256': tensor_digest(batch['input_ids']),
                'score_mask_sha256': tensor_digest(batch['score_mask']), 'old_input_tokens': old['input_tokens'],
                'unchanged_visual_prefix_tokens': len(prefix), 'visual_prefix_sha256': prefix_sha})
            tokens += 3 * count
            maximum = max(maximum, count)
            deltas.append(count - old['input_tokens'])
            examples.setdefault(row['dataset'], {})[d] = q['query']
        write_json(root / 'inputs' / key / 'tg5_contracts.json', contracts)
    if tokens > spec['max_logical_input_tokens'] or maximum > spec['context']:
        raise ValueError('Absolute token/context budget exceeded')
    write_json(root / 'cpu_contracts.json', {'videos': 40, 'formal_queries': 200, 'total_attempts': 600,
        'exact_logical_tokens_if_complete': tokens, 'max_input_tokens': maximum,
        'extra_tokens_per_query_range': [min(deltas), max(deltas)], 'visual_time_prefix_and_output_masks_unchanged': True,
        'new_model_calls': 0, 'gpu_allocations': 0})
    write_json(root / 'prompt_examples.json', examples)
    print(json.dumps({'cases': 40, 'tokens': tokens, 'max_input_tokens': maximum,
        'extra_tokens_per_query': [min(deltas), max(deltas)]}), flush=True)


def verify(root):
    preparation = read(root / 'preparation.json')
    for group in ('files', 'sources'):
        for name, sha in preparation[group].items():
            if file_digest(root / name) != sha:
                raise ValueError('Frozen source/input changed: ' + name)
    spec = read(root / 'scope.json')
    check_plan(spec)
    old_rows = read(Path(spec['reference_value_root']) / 'scope.json')['cases']
    if [{k: v for k, v in row.items() if k != 'value_tg_source'} for row in spec['cases']] != old_rows:
        raise ValueError('Old fixed scope changed')
    add_vendor(spec['vendor'])
    return spec


def freeze(root):
    return base.freeze(root, check_fn=check_plan,
        extra_names=('package_prompt_manifest.json', 'prompt_examples.json'))


def worker(root, index):
    return base.worker(root, index, verify_fn=verify, questions_fn=value_questions)


def queue(root):
    return tg_full.queue(root, verify_fn=verify, module='highlightjev.tg_m2m4_pilot')


def evaluate(root):
    import numpy as np

    from .evaluate_l1 import validate_dense
    from .full_eval import paired_cluster_interval
    from .tg_mr_full import load_qa_scores, native_metrics

    if os.environ.get('CUDA_VISIBLE_DEVICES') != '':
        raise RuntimeError('CPU-only post-exit evaluation')
    spec, exits = verify(root), read(root / 'all_workers_exited.json')
    if any(worker_is_alive(root, x) for x in exits['exits'].values()):
        raise ValueError('Model worker still active')
    tg_full.verify_prior(root)
    reference = read(Path(spec['reference_value_root']) / 'results.json')
    primary = 'TG5_M2M4_max'
    arms = (primary, 'TG5_original_max', 'TG_single', 'QA5') + DIMENSIONS
    predictions, frozen, missing = {}, {}, []
    for row in spec['cases']:
        key, directory = row['key'], root / 'cases' / row['key']
        if (directory / 'complete.json').exists():
            for name, sha in read(directory / 'complete.json')['files'].items():
                if file_digest(directory / name) != sha:
                    raise ValueError('New prediction changed')
                frozen[str(directory / name)] = sha
            pred = read(directory / 'prediction.json')
            if pred['questions'] != value_questions(row) or pred['probabilities'] != base.fuse_max(pred['dimension_probabilities']):
                raise ValueError('Prompt or max fusion changed')
            dense = read(directory / 'dense.json')
            if dense != project_curve(pred['probabilities'], pred['bounds'], row['annotation_duration'], row['grid_seconds']):
                raise ValueError('Original export contract changed')
            curves = {primary: validate_dense(dense, row['annotation_duration'], row['grid_seconds']),
                **{d: [v['score'] for v in project_curve(pred['dimension_probabilities'][d], pred['bounds'],
                    row['annotation_duration'], row['grid_seconds'])] for d in DIMENSIONS}}
        else:
            missing.append(key)
            curves = dict.fromkeys((primary,) + DIMENSIONS)
        curves['TG5_original_max'] = validate_dense(read(Path(row['value_tg_source']) / 'dense.json'),
            row['annotation_duration'], row['grid_seconds'])
        curves['TG_single'] = validate_dense(read(Path(row['single_tg_source']) / 'dense.json'),
            row['annotation_duration'], row['grid_seconds'])
        curves['QA5'] = tg_full.load_qa_scores(row) if row['dataset'] == 'qv' else load_qa_scores(row)
        predictions[key] = curves
    write_json(root / 'prediction_freeze.json', {'files': frozen, 'missing_or_failed': missing,
        'full_denominators': {'qv': 20, 'mrhisum': 20}, 'new_predictions_frozen_before_label_loading': True})
    for path, sha in read(root / 'metric_sources.json').items():
        if file_digest(path) != sha:
            raise ValueError('Original metric source changed')
    binding, qv, helpers, h5py, _ = base.metric_runtime(root)
    for ds in ('qv', 'mr'):
        if file_digest(binding[ds + '_labels']) != binding[ds + '_labels_sha256']:
            raise ValueError('Original annotation changed')
    qv_labels = {str(x['qid']): x for x in (json.loads(line) for line in Path(binding['qv_labels']).read_text().splitlines())}
    per_case, shapes = {}, {}
    with h5py.File(binding['mr_labels'], 'r') as labels:
        for row in spec['cases']:
            key, curves = row['key'], predictions[row['key']]
            metrics = {}
            if row['dataset'] == 'qv':
                label = qv_labels[str(row['qid'])]
                if label['vid'] != row['vid'] or label['query'] != row['query'] or label['duration'] != row['annotation_duration']:
                    raise ValueError('QV identity changed')
                truth = qv.mk_gt_scores(label) >= 4
                for arm, v in curves.items():
                    metrics[arm] = {'VeryGood_mAP': 0., 'VeryGood_Hit1': 0.} if v is None else {
                        'VeryGood_mAP': 100 * float(np.mean([qv.compute_ap_from_tuple((0, j, truth[:, j], np.asarray(v)))[2]
                            for j in range(3)])), 'VeryGood_Hit1': 100 * float(truth[int(np.argmax(v))].max())}
            else:
                group = labels[row['vid']]
                gt, cps, summary = (np.asarray(group[k][:]) for k in ('gtscore', 'change_points', 'gt_summary'))
                if gt.shape != (row['duration'],):
                    raise ValueError('Original Mr.HiSum timeline changed')
                metrics = {arm: native_metrics(v, gt, cps, summary, helpers) for arm, v in curves.items()}
            for arm, old_arm in (('TG5_original_max', 'TG5_max'), ('TG_single', 'TG_single'), ('QA5', 'QA5')):
                if any(abs(v - reference['per_case'][key][old_arm][m]) > 1e-8 for m, v in metrics[arm].items()):
                    raise ValueError('Frozen reference metric reconstruction differs')
            per_case[key] = metrics
            shapes[key] = {a: {'mean': float(np.mean(v)), 'std': float(np.std(v)), 'unique': len(set(v)),
                'min': float(min(v)), 'max': float(max(v))} for a, v in curves.items() if v is not None}
    aggregate, paired = {}, {}
    for ds in ('qv', 'mrhisum'):
        rows = [r for r in spec['cases'] if r['dataset'] == ds]
        names = list(per_case[rows[0]['key']][primary])
        aggregate[ds] = {a: {m: float(np.mean([per_case[r['key']][a][m] for r in rows])) for m in names} for a in arms}
        paired[ds] = {a: {m: paired_cluster_interval([per_case[r['key']][primary][m] - per_case[r['key']][a][m]
            for r in rows], [r['source_video'] for r in rows]) for m in names}
            for a in ('TG5_original_max', 'TG_single', 'QA5')}
    costs, phases = [], {}
    for i in range(2):
        path = root / f'shard_{i}/requests.jsonl'
        records = [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []
        counts = Counter(r['status'] for r in records)
        tokens = sum(r['input_tokens'] for r in records if r['status'] == 'started')
        if counts['started'] > 300 or tokens > 300 * spec['context']:
            raise ValueError('New independent budget exceeded')
        for event in records:
            if event['status'] == 'complete':
                item = phases.setdefault(event['phase'], {'count': 0, 'seconds': 0.})
                item['count'] += 1
                item['seconds'] += event['seconds']
        costs.append({'shard': i, 'counts': dict(counts), 'logical_input_tokens': tokens,
            'ledger_sha256': file_digest(path) if path.exists() else None})
    if not missing and (sum(x['counts'].get('complete', 0) for x in costs) != 600
            or sum(x['logical_input_tokens'] for x in costs) != read(root / 'cpu_contracts.json')['exact_logical_tokens_if_complete']):
        raise ValueError('Complete run accounting differs')
    result = {'completed': 40 - len(missing), 'denominators': {'qv': 20, 'mrhisum': 20},
        'summary': aggregate, 'paired_M2M4_minus': paired, 'per_case': per_case, 'score_shapes': shapes,
        'failures_or_unattempted': missing, 'new_costs': costs, 'phases': phases, 'worker_lifecycle': exits,
        'old_predictions_rerun': 0, 'fusion': spec['fusion'], 'prompt_sha256': spec['prompt_sha256'],
        'limits': ['Exploratory same40 comparison; not unseen/full-set conclusions',
            'M2/M4 rules and text length change jointly; no per-clause causal claim',
            'Native TG probabilities have no ordinal scale or explicit unknown',
            'Unchanged max, grid, labels and summary selector; no new mean/tuned fusion']}
    write_json(root / 'results.json', result)
    report = ['# M2/M4五维TG：固定QV20与Mr.HiSum20', '',
        '| 数据集／指标 | M2/M4 TG max | 原五维TG max | 单query TG | 五维QA |', '|---|---:|---:|---:|---:|']
    for ds, values in aggregate.items():
        for metric in values[primary]:
            report.append(f'| {ds}/{metric} | ' + ' | '.join(f'{values[a][metric]:.4f}'
                for a in (primary, 'TG5_original_max', 'TG_single', 'QA5')) + ' |')
    (root / 'REPORT.md').write_text('\n'.join(report) + '\n')
    tg_full.verify_prior(root)
    write_json(root / 'complete.json', {'status': 'complete' if not missing else 'partial', 'completed': result['completed'],
        'results_sha256': file_digest(root / 'results.json'), 'report_sha256': file_digest(root / 'REPORT.md'),
        'old_predictions_rerun': 0})
    print(json.dumps({'completed': result['completed'], 'summary': aggregate}, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('prepare', 'preflight', 'metric_preflight', 'freeze', 'worker', 'queue', 'evaluate'))
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--reference', type=Path)
    parser.add_argument('--package', type=Path)
    parser.add_argument('--shard', type=int)
    args = parser.parse_args()
    if args.action == 'prepare':
        prepare(args.root, args.reference, args.package)
    elif args.action == 'worker':
        worker(args.root, args.shard)
    elif args.action in ('preflight', 'metric_preflight'):
        getattr(base, args.action)(args.root)
    else:
        globals()[args.action](args.root)
