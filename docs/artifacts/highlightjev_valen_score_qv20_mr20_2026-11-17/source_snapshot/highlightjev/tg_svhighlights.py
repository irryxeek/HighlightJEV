"""Label-blind SVHighlights35 transfer of the frozen single-query and M2/M4 TG scorers."""

import argparse
import concurrent.futures
import hashlib
import importlib.util
import json
import math
import multiprocessing
import os
import shutil
import time
import traceback
from collections import Counter
from pathlib import Path

from .campaign import atomic, read
from .contracts import DIMENSIONS, digest, file_digest, write_json
from .official import add_vendor, load_processor, make_batch, tensor_digest
from .process_guard import worker_is_alive
from .tg_fusion_analysis import mean_fusion
from .tg_m2m4_pilot import COMMON, OLD_SUFFIX, RULES, prompt_spec, visual_prefix
from .tg_pilot import TGBackend, grounding_question, independent_probabilities, project_curve
from .tg_value_pilot import fuse_max

VERSION = 'L1_TG_SVH35_20261115_v1'
SPORT_CONDITIONED_PROMPT_VERSION = 'L1_TG_SVH35_sport_conditioned_20261115_v2'
RESEARCH = Path('/home/linyifei/MERIT')
MEDIA_ROOT = Path('/data/linyifei/videoarm-repro/svhighlights/videoarm/full_available_v4_20261009')
REFERENCE = Path('/ssd/linyifei/highlightjev/runs/tg_m2m4_full_qv1550_20261114_v1')
OLD14 = Path('/ssd/linyifei/qvhighlights-zeroshot/revalue_svhighlights_expand14_v1_2026-11-09')
OFFICIAL = Path('/home/linyifei/QVHighlights-ZeroShot/experiments/reze_svhighlights/vendor/svhighlights_eval.py')
ARMS = ('TG_single', 'TG5_M2M4_max', 'TG5_M2M4_mean')
METRICS = ('HL-mAP', 'HL-Hit1', 'HL-Hitk', 'HL-IoU')
REPORT = RESEARCH / 'docs/highlightjev_l1_tg_svhighlights35_results_2026-11-15.md'
PROTOCOL = RESEARCH / 'docs/highlightjev_l1_tg_svhighlights35_protocol_2026-11-15.md'
ARCHIVE = RESEARCH / 'docs/artifacts/highlightjev_l1_tg_svhighlights35_2026-11-15'


def select_ids(inventory, paired_ids):
    """Two existing comparison identities plus three hash-selected matches per sport."""
    if len(paired_ids) != 14 or len(set(paired_ids)) != 14:
        raise ValueError('Require the unchanged fourteen comparison identities')
    eligible = [r for r in inventory if r['status'] == 'matched']
    sports = sorted({r['vid'].rsplit('_', 1)[0] for r in eligible})
    if len(sports) != 7 or 'basketball' in sports:
        raise ValueError('Expected the seven available sports; no substitute basketball data')
    selected = []
    for sport in sports:
        pool = [r['vid'] for r in eligible if r['vid'].rsplit('_', 1)[0] == sport]
        old = sorted(v for v in pool if v in paired_ids)
        if len(old) != 2 or len(set(pool)) != len(pool) or len(pool) < 5:
            raise ValueError('Every sport needs two historical and three additional eligible matches')
        # A digest of an identifier is not a score, label, duration or model prediction.
        extra = sorted((v for v in pool if v not in paired_ids),
                       key=lambda v: hashlib.sha256(('42:' + v).encode()).hexdigest())[:3]
        selected.extend(old + extra)
    return selected


def questions(row):
    """Frozen v1: generic M2/M4 wording, with sport named only in the control.

    Retained for the completed run. New sport-conditioned preparation must use
    sport_conditioned_questions; do not silently reinterpret old predictions.
    """
    if row['dataset'] != 'svhighlights' or row['query_condition'] != f"Highlight of this {row['sport']} video.":
        raise ValueError('Unexpected SVHighlights task')
    return [grounding_question(row)] + [
        {'id': f"{row['key']}:TG5:{d}", 'task': 'grounding',
         'query': 'Within this video, locate highlight moments where ' + RULES[d] + '. ' + COMMON + OLD_SUFFIX}
        for d in DIMENSIONS]


def sport_conditioned_questions(row):
    """Bind every value question to the identical sport request used by the control.

    Only the task prefix changes. This v2 prompt builder does not authorize or
    launch a new experiment through the frozen v1 runner below.
    """
    old = questions(row)
    prefix = (f'Within moments satisfying the user request '
              f'{json.dumps(row["query_condition"], ensure_ascii=False)}, ')
    generic_prefix = 'Within this video, '
    return [old[0]] + [q | {'query': prefix + q['query'].removeprefix(generic_prefix)} for q in old[1:]]


def project_svh(values, bounds, duration, expected_count):
    """Use the registered floor-second SVH grid, retaining the final one-second cell."""
    end = int(duration)
    if end < 1 or math.ceil(end / 2) != expected_count:
        raise ValueError('Registered media and annotation grid disagree')
    independent_probabilities(values, len(bounds))
    # Validate the COMPLETE native grid before clipping the fractional media tail.
    cursor = 0.
    for a, b in bounds:
        if a != cursor or not math.isfinite(b) or b <= a:
            raise ValueError('Native probability cells have a gap or overlap')
        cursor = b
    if abs(cursor - duration) > .25:
        raise ValueError('Native cells do not cover the accepted media timeline')
    clipped = [(p, [a, min(b, end)]) for p, (a, b) in zip(values, bounds, strict=True) if a < end]
    result = project_curve([p for p, _ in clipped], [b for _, b in clipped], end, 2.)
    if len(result) != expected_count:
        raise ValueError('No label padding, truncation or invented final cell is permitted')
    return result


def coverage(record, row):
    pts = record['decoded_pts']
    gaps = [b - a for a, b in zip(pts, pts[1:], strict=False)]
    widths = [b - a for a, b in record['score_bounds']]
    bins = {int(t // 2) for t in pts if 0 <= t < int(row['duration'])}
    return {'sampled_frames': len(pts), 'native_probability_cells': len(widths),
        'mean_frame_gap_seconds': sum(gaps) / len(gaps), 'max_frame_gap_seconds': max(gaps),
        'mean_native_cell_seconds': sum(widths) / len(widths), 'max_native_cell_seconds': max(widths),
        'native_grid_seconds': 2, 'native_evaluation_cells': row['n_clips'],
        'cells_with_direct_sampled_frame': len(bins), 'direct_frame_cell_fraction': len(bins) / row['n_clips'],
        'projection_creates_new_visual_evidence': False}


def prepare(root):
    if os.environ.get('CUDA_VISIBLE_DEVICES') != '':
        raise RuntimeError('Explicit CPU-only preparation required')
    root.mkdir(parents=True, exist_ok=False)
    old = read(REFERENCE / 'scope.json')
    old14 = read(OLD14 / 'scope.json')['all14']
    inventory = [read(p) for p in sorted((MEDIA_ROOT / 'counts').glob('*.json'))]
    ids = select_ids(inventory, old14)
    # Freeze selected identities before opening predictions or any GT values.
    write_json(root / 'selection.json', {'ids': ids, 'paired14': old14,
        'rule': 'Keep historical two/sport, then smallest sha256(42:vid) among remaining matched media, three/sport',
        'count_receipt_status': dict(Counter(r['status'] for r in inventory)),
        'label_values_read': False, 'predicted_score_values_read': False, 'official_all320_result': False})
    counts = {r['vid']: r for r in inventory}
    rows, protected = [], {}
    for vid in ids:
        count, receipt = counts[vid], read(MEDIA_ROOT / 'media/receipts' / (vid + '.json'))
        media = MEDIA_ROOT / 'media' / (vid + '.mp4')
        if (receipt['status'] != 'complete' or count['media_sha256'] != receipt['media_sha256']
                or count['label_clip_count'] != math.ceil(int(receipt['duration_seconds']) / 2)):
            raise ValueError('Rejected media or count receipt: ' + vid)
        sport, stat = vid.rsplit('_', 1)[0], media.stat()
        rows.append({'key': 'svh_' + vid, 'dataset': 'svhighlights', 'vid': vid, 'sport': sport,
            'query_condition': f'Highlight of this {sport} video.', 'duration': receipt['duration_seconds'],
            'annotation_duration': int(receipt['duration_seconds']), 'grid_seconds': 2,
            'n_clips': count['label_clip_count'], 'video_path': str(media), 'media_sha256': receipt['media_sha256'],
            'media_size': stat.st_size, 'media_mtime_ns': stat.st_mtime_ns,
            'source_video_id': receipt['source_video_id'], 'paired14': vid in old14,
            'formal_questions': 6, 'new_attempts': 18})
        for p in (MEDIA_ROOT / 'counts' / (vid + '.json'), MEDIA_ROOT / 'media/receipts' / (vid + '.json')):
            protected[str(p)] = file_digest(p)
    loads = [0.] * 4
    for row in sorted(rows, key=lambda r: (-r['duration'], r['vid'])):
        shard = min(range(4), key=loads.__getitem__)
        row['shard'] = shard
        loads[shard] += row['duration']
    fields = ('model', 'model_revision', 'model_manifest_sha256', 'vendor', 'upstream_commit',
              'fps', 'max_frames', 'visual_tokens', 'context', 'max_pts_drift_seconds')
    spec = {k: old[k] for k in fields} | {
        'version': VERSION, 'run_root': str(root), 'cases': rows, 'total_cases': 35, 'reused_cases': 0,
        'execution_authorized': True, 'authorization': 'User: L1在svhighlight上也做一下测试，多测一些样本；不用qa模式用tg',
        'budget_owner': 'Independent SVHighlights35 native TG transfer, no previous allowance transfers',
        'formal_new_questions': 210, 'diagnostic_new_questions': 420, 'max_attempts': 630,
        'max_attempts_per_shard': [18 * sum(r['shard'] == i for r in rows) for i in range(4)],
        'max_logical_input_tokens': 630 * old['context'], 'generated_tokens': 0, 'retries': 0,
        'max_worker_starts': 4, 'max_concurrent_gpus': 4, 'max_worker_seconds': 1800, 'max_gpu_seconds': 7200,
        'max_queue_seconds': 3600, 'max_stall_seconds': 300, 'min_free_disk_bytes': 30 * 1024**3,
        'max_cpu_workers': 4, 'max_cpu_prepare_seconds': 7200,
        'prompt_spec': prompt_spec(), 'prompt_sha256': digest(prompt_spec()), 'reported_arms': list(ARMS),
        'cache_repeat_tolerance': 1e-5, 'cross_path_equivalence_claimed': False,
        'input_policy': 'Original full-video 2fps/cap512 and 16384 visual tokens; visual only',
        'native_TG_policy': 'Independent sigmoid per temporal pair cell, no QA grades or U option',
        'export_policy': 'Fuse on native TG cells before overlap-weighted 2s projection; floor-second SVH endpoint',
        'failure_policy': 'No retry or replacement; retain full35 denominator with zero metric credit for technical failures',
        'source_content_hours': sum(r['duration'] for r in rows) / 3600,
        'not_official_full_dataset': True, 'missing_sport': 'basketball', 'no_QA_L2_L3_audio_or_rewatch': True}
    write_json(root / 'scope.json', spec)
    write_json(root / 'inventory.json', inventory)
    shutil.copy2(REFERENCE / 'model_manifest.json', root / 'model_manifest.json')
    binding = read(OLD14 / 'all14_baseline/binding.json')
    shutil.copy2(OFFICIAL, root / 'svhighlights_eval.py')
    evaluation = {k: binding[k] for k in ('labels_path_for_separate_evaluation', 'labels_sha256', 'official_evaluator_revision')}
    evaluation.update(reze14_predictions=str(OLD14 / 'all14_baseline/predictions.json'),
                      reze14_sha256=file_digest(OLD14 / 'all14_baseline/predictions.json'),
                      evaluator_sha256=file_digest(root / 'svhighlights_eval.py'))
    write_json(root / 'evaluation_binding.json', evaluation)
    for p in (REFERENCE / 'scope.json', REFERENCE / 'complete.json', OLD14 / 'scope.json',
              OLD14 / 'all14_baseline/predictions.json', OLD14 / 'all14_baseline/complete.json'):
        protected[str(p)] = file_digest(p)
    write_json(root / 'prior_predictions.json', {'files': protected, 'old_model_predictions_rerun': 0})
    protocol = protocol_text(spec)
    (root / 'PROTOCOL.md').write_text(protocol)
    PROTOCOL.write_text(protocol)
    print(json.dumps({'selected': 35, 'hours': spec['source_content_hours'], 'attempts': 630,
                      'per_shard': spec['max_attempts_per_shard'], 'mode': 'TG', 'model_calls_so_far': 0}), flush=True)


def protocol_text(spec):
    return f'''# HighlightJEV L1：SVHighlights35 五维 TG 测试协议

版本：{VERSION}。用户于 2026-11-15 明确改用 TG；不运行 QA。

## 固定范围与对照

35 场、7 类运动各 5 场，共 {spec['source_content_hours']:.3f} 小时。保留已有 REZE 的 14 场；每类从其余 count-matched 本地视频按 sha256("42:" + vid) 最小顺序补 3 场。selection.json 保存完整名单；不按标签、旧指标或预测选片。缺失篮球，不是官方 320 场全量结果，也不是新的独立 test 集。

三个配对条件为单 query TG、M2/M4 五维 TG 的 max 与算术平均融合。单 query 沿用旧 SVH 的 `Highlight of this {{sport}} video.`；五维沿用 Mr.HiSum 的通用高光 M2/M4 规则。每视频六个 grounding 请求：原 query 一次、五维各一次。先在原生时间单元融合，再投影到 2 秒评价格；不做 query gating、GT 校准或参数搜索。

## 输入与输出

VideoJev-4B 官方 Cached，模型与 vendor 版本继承已完成 QV 五维 TG。全片按 2fps、最多 512 帧、16,384 视觉 token 和 24,576 上下文，视觉输入；不增加局部帧、音频或证据生成。官方 read_video、处理器和时间配对不变。CPU 保存原媒体哈希、真实 PTS、像素哈希、全部六题 token 哈希与共享前缀。

TG 输出每个原生时间单元的独立 sigmoid 匹配概率，不是 0–5 价值等级，也没有 U。五维概率未校准为统一价值尺度；同时报告 max/mean，不能凭本集挑一个称为预先确定的最好方案。512 帧通常只有 256 个原生概率单元；长视频的单元可能跨度几十秒，投影为 2 秒分数不增加视觉时间分辨率。报告直接采样覆盖率及原生单元宽度。

SVH 评价遵循旧注册时域 `range(0, int(media_duration), 2)`，保留最后单秒格，明确舍弃不足一秒的容器尾部；禁止通过截标签或补预测对齐。若最后原生单元实际支持略短，沿用实测支持加权并记录覆盖率；缺失完整评价格立即失败。

## 评价与失败处理

全部模型 worker 退出、预测文件冻结后，独立 CPU 进程读取标签。复用固定官方评价源码，报告 HL-mAP、HL-Hit1、HL-Hitk、HL-IoU，分别汇总全 35、旧 14、新 21、7 个运动类别。REZE 只在同一旧 14 场配对比较，且说明其模型/采样预算不同。保存每视频结果、原生概率/logits、max/mean 曲线及配对置信区间。

输入、上下文、非有限输出、缓存隔离或预算失败即停；零重试、零替换。保留所有失败与未尝试身份，以全 35 分母给技术失败零指标贡献，并另列成功子集；不把失败填成全零预测后当作正常预测计算 AP。

## 独立预算与运行约束

最多 630 次尝试：210 正式 + 420 缓存诊断（每视频六题 fresh、六题 Cached 正式、六题 Cached 重复）。故障也计入总上限，故障追加额度 0。绝对逻辑输入 token 上限 {spec['max_logical_input_tokens']:,}，生成 token 0；重复前缀属于逻辑计账，不等于每次重新编码全片。Cached 重复最大概率差 ≤1e-5、每视频 miss=1/query=12/hit=11；fresh 差异单独报告，不声称跨路径等价。

CPU 预处理最多 4 进程、2 小时；全部输入在 GPU 启动前准备。最多 4 个 worker、同时 4 张确认空闲的卡，每 worker 生命周期 ≤1,800 秒，累计 ≤7,200 GPU 秒；排队 ≤3,600 秒；空闲磁盘下限 30 GiB。无自动重启、不占旧额度、不影响其他任务。完成后自动评价、生成报告并归档；本轮不推送。

运行目录：`{spec.get('run_root', 'scope.json 所在目录')}`。源码、CPU 检查与冻结收据见 preparation.json；完整清单见 selection.json。
'''


def prepare_input(root, key):
    """CPU-only original video sampling, with six TG contracts and no QA construction."""
    os.environ['CUDA_VISIBLE_DEVICES'] = ''
    import numpy as np
    import torch
    from transformers.video_utils import VideoMetadata

    root, start = Path(root), time.monotonic()
    spec = read(root / 'scope.json')
    row = next(r for r in spec['cases'] if r['key'] == key)
    target = root / 'inputs' / key
    if target.exists():
        receipt = read(target / 'cpu_complete.json')
        for name, sha in receipt['files'].items():
            if file_digest(target / name) != sha:
                raise ValueError('Prepared input changed: ' + key)
        return receipt
    target.mkdir(parents=True)
    add_vendor(spec['vendor'])
    from timejev.vision import resolution_for_budget
    from videojev_hf.videojev_temporal import pair_timeline
    from videojev_hf.videojev_video import read_video

    torch.set_num_threads(2)
    if file_digest(row['video_path']) != row['media_sha256']:
        raise ValueError('Registered source media changed: ' + key)
    processor = load_processor(spec['model'])
    sample = read_video({'video_path': row['video_path'], 'duration': row['duration']},
                        spec['fps'], max_frames=spec['max_frames'])
    n, h, w, _ = sample['video'].shape
    drift = float(np.max(np.abs(sample['times'] - sample['decoded_times'])))
    if drift > spec['max_pts_drift_seconds'] or abs(sample['sampled_duration'] - row['duration']) > .25:
        raise ValueError('Unsupported media timeline or PTS drift: ' + key)
    resolution = resolution_for_budget(processor, n, h, w, spec['visual_tokens'])
    native = processor.video_processor(videos=[sample['video']],
        video_metadata=[VideoMetadata(total_num_frames=n, fps=sample['fps'], frames_indices=list(range(n)))],
        do_sample_frames=False, size={'shortest_edge': processor.video_processor.size['shortest_edge'],
            'longest_edge': n * resolution['max_frame_pixels']}, return_tensors='pt')
    pixels, grid = native['pixel_values_videos'], native['video_grid_thw'][0].tolist()
    times, bounds = pair_timeline(sample['times'], sample['sampled_duration'])
    record = {'video_path': row['video_path'], 'video_sha256': row['media_sha256'], 'frames': n,
        'fps': sample['fps'], 'requested_fps': spec['fps'], 'sampling_mode': sample['sampling_mode'],
        'grid_thw': grid, 'tokens': int(np.prod(grid)) // 4, 'score_times': times.tolist(),
        'score_bounds': bounds.tolist(), 'sampled_duration': sample['sampled_duration'],
        'media_duration': sample['media_duration'], 'target_duration': row['duration'],
        'requested_times': sample['times'].tolist(), 'decoded_pts': sample['decoded_times'].tolist(),
        'max_pts_drift_seconds': drift, 'prefix_time_policy': 'official nominal sampling pair midpoints',
        'raw_rgb_sha256': tensor_digest(torch.from_numpy(sample['video'])),
        'pixels_sha256': tensor_digest(pixels), 'resolution': resolution,
        'model_manifest_sha256': spec['model_manifest_sha256']}
    project_svh([0.] * len(bounds), bounds.tolist(), row['duration'], row['n_clips'])
    np.save(target / 'pixels.npy', pixels.numpy(), allow_pickle=False)
    write_json(target / 'input.json', record)
    markers = [processor.tokenizer.convert_tokens_to_ids(s) for s in ('<|vision_end|>', '<|video_pad|>')]
    contracts, prefix, mask = [], None, None
    for q in questions(row):
        batch = make_batch(processor, record, q, spec['context'])
        p = visual_prefix(batch['input_ids'][0].tolist(), *markers)
        m = tensor_digest(batch['score_mask'])
        if (batch['decision_tasks'].tolist() != [0] or batch['score_mask'].sum().item() != grid[0]
                or (prefix is not None and p != prefix) or (mask is not None and m != mask)):
            raise ValueError('TG task, shared video prefix or timestamp grid changed')
        prefix, mask = p, m
        contracts.append({'question': q, 'input_tokens': batch['input_ids'].numel(),
            'input_ids_sha256': tensor_digest(batch['input_ids']), 'score_mask_sha256': m,
            'visual_prefix_sha256': tensor_digest(batch['input_ids'][0, :len(p)])})
    write_json(target / 'tg_contracts.json', contracts)
    write_json(target / 'coverage.json', coverage(record, row))
    if torch.cuda.is_initialized():
        raise RuntimeError('CPU preprocessing unexpectedly initialized CUDA')
    receipt = {'key': key, 'cpu_seconds': time.monotonic() - start, 'new_model_calls': 0,
        'cuda_initialized': False, 'frames': n, 'native_cells': grid[0],
        'max_input_tokens': max(c['input_tokens'] for c in contracts),
        'logical_tokens_for_18_calls': 3 * sum(c['input_tokens'] for c in contracts),
        'files': {name: file_digest(target / name) for name in
                  ('pixels.npy', 'input.json', 'tg_contracts.json', 'coverage.json')}}
    write_json(target / 'cpu_complete.json', receipt)
    return receipt


def preprocess(root):
    if os.environ.get('CUDA_VISIBLE_DEVICES') != '':
        raise RuntimeError('CPU preprocessing requires CUDA_VISIBLE_DEVICES empty')
    spec, receipts = read(root / 'scope.json'), []
    with (root / 'preprocessing_started.json').open('x') as stream:
        json.dump({'pid': os.getpid(), 'time': time.time(), 'new_model_calls': 0}, stream)
    with concurrent.futures.ProcessPoolExecutor(max_workers=4, mp_context=multiprocessing.get_context('spawn')) as pool:
        jobs = {pool.submit(prepare_input, str(root), row['key']): row['key'] for row in spec['cases']}
        for job in concurrent.futures.as_completed(jobs, timeout=spec['max_cpu_prepare_seconds']):
            try:
                receipts.append(job.result())
            except BaseException as exc:
                write_json(root / 'preprocessing_failure.json', {'key': jobs[job], 'error': repr(exc),
                    'traceback': traceback.format_exc(), 'new_model_calls': 0, 'retry': False})
                for future in jobs:
                    future.cancel()
                raise
            atomic(root / 'preprocessing_status.json', {'prepared': len(receipts), 'total': 35,
                'latest': jobs[job], 'new_model_calls': 0, 'time': time.time()})
            print(json.dumps({'prepared': len(receipts), 'key': jobs[job],
                              'cpu_seconds': receipts[-1]['cpu_seconds']}), flush=True)
    totals = [sum(r['logical_tokens_for_18_calls'] for r in receipts
                  if next(x for x in spec['cases'] if x['key'] == r['key'])['shard'] == i) for i in range(4)]
    if sum(totals) > spec['max_logical_input_tokens'] or max(r['max_input_tokens'] for r in receipts) > spec['context']:
        raise ValueError('Prepared requests exceed frozen token or context budget')
    write_json(root / 'cpu_contracts.json', {'cases': receipts, 'prepared': 35, 'new_model_calls': 0,
        'exact_logical_tokens_per_shard': totals, 'exact_total_logical_tokens': sum(totals), 'gpu_allocations': 0})


def freeze(root):
    from .tg_full import verify_prior

    if os.environ.get('CUDA_VISIBLE_DEVICES') != '' or read(root / 'cpu_contracts.json')['prepared'] != 35:
        raise RuntimeError('All CPU inputs and tests must finish before GPU source freeze')
    review = read(root / 'cpu_review.json')
    if not review['passed']:
        raise ValueError('CPU review failed')
    for path, sha in review['checked_sources'].items():
        if file_digest(path) != sha:
            raise ValueError('CPU-reviewed source changed: ' + path)
    verify_prior(root)
    spec = read(root / 'scope.json')
    if (spec['version'] != VERSION or spec['prompt_spec'] != prompt_spec()
            or spec['max_attempts'] != 630 or len(spec['cases']) != 35):
        raise ValueError('Frozen plan differs')
    for name in ('official.py', 'tg_pilot.py', 'tg_m2m4_pilot.py', 'tg_fusion_analysis.py', 'run.py'):
        if file_digest(REFERENCE / 'source_snapshot/highlightjev' / name) != file_digest(Path(__file__).parent / name):
            raise ValueError('Previously validated scorer source changed: ' + name)
    target = root / 'source_snapshot/highlightjev'
    target.mkdir(parents=True, exist_ok=False)
    for p in Path(__file__).parent.glob('*.py'):
        shutil.copy2(p, target / p.name)
    names = ('scope.json', 'selection.json', 'inventory.json', 'evaluation_binding.json', 'svhighlights_eval.py',
             'model_manifest.json', 'prior_predictions.json', 'cpu_contracts.json', 'cpu_review.json',
             'PROTOCOL.md', 'run_pipeline.py', 'cpu_tests.log', 'cpu_lint.log')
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
                raise ValueError('Frozen file changed: ' + name)
    spec = read(root / 'scope.json')
    if (spec['version'] != VERSION or not spec['execution_authorized'] or spec['retries'] != 0
            or spec['max_attempts'] != 630 or spec['max_worker_starts'] != 4):
        raise ValueError('Unexpected authorization or execution bounds')
    add_vendor(spec['vendor'])
    return spec


def cache_audit(first, repeated, fresh, stats):
    if len(first) != 6 or len(repeated) != 6 or len(fresh) != 6:
        raise ValueError('Require six complete cache comparison curves')
    errors, cross = [], []
    n = len(first[0])
    for a, b, c in zip(first, repeated, fresh, strict=True):
        for v in (a, b, c):
            independent_probabilities(v, n)
        errors.append(max(abs(x - y) for x, y in zip(a, b, strict=True)))
        cross.append(max(abs(x - y) for x, y in zip(a, c, strict=True)))
    return {'cached_gate_passed': max(errors) <= 1e-5 and stats['misses'] == 1
            and stats['queries'] == 12 and stats['hits'] == 11,
        'repeat_max_abs_error': max(errors), 'fresh_max_abs_error': max(cross),
        'repeat_errors_by_question': errors, 'fresh_errors_by_question': cross,
        'cache': dict(stats), 'cross_path_equivalence_claimed': False}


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
    tokens = read(root / 'cpu_contracts.json')['exact_logical_tokens_per_shard'][index]
    ledger = Ledger(folder / 'requests.jsonl', None, {'max_attempts': count,
        'max_logical_input_tokens': tokens, 'max_worker_seconds': spec['max_worker_seconds']})
    backend, completed, current = None, [], None
    try:
        processor = load_processor(spec['model'])
        for row in [r for r in spec['cases'] if r['shard'] == index]:
            current = row['key']
            atomic(folder / 'progress.json', {'case': current, 'phase': 'loading_input',
                'completed': len(completed), 'attempts': ledger.attempts, 'time': time.time()})
            inputs, output = root / 'inputs' / current, root / 'cases' / current
            output.mkdir(parents=True, exist_ok=False)
            record, contracts = read(inputs / 'input.json'), read(inputs / 'tg_contracts.json')
            if file_digest(inputs / 'pixels.npy') != read(inputs / 'cpu_complete.json')['files']['pixels.npy']:
                raise ValueError('Prepared pixel file changed')
            pixels = torch.from_numpy(np.load(inputs / 'pixels.npy', allow_pickle=False))
            if tensor_digest(pixels) != record['pixels_sha256']:
                raise ValueError('Frozen visual pixels changed')
            if backend is None:
                backend = TGBackend(spec['model'], processor, record, pixels, spec['context'])
                write_json(folder / 'model_load_receipt.json', backend.load_audit)
            else:
                backend.set_video(record, pixels)
            del pixels
            ledger.backend = backend
            qs = questions(row)
            for q, c in zip(qs, contracts, strict=True):
                batch, info = backend.cpu_batch(q)
                if (q != c['question'] or info['input_tokens'] != c['input_tokens']
                        or tensor_digest(batch['input_ids']) != c['input_ids_sha256']
                        or tensor_digest(batch['score_mask']) != c['score_mask_sha256']
                        or backend.prefix_sha256 != c['visual_prefix_sha256']):
                    raise ValueError('Frozen TG question or shared prefix changed')
            atomic(folder / 'progress.json', {'case': current, 'phase': 'tg_inference',
                'completed': len(completed), 'attempts': ledger.attempts, 'time': time.time()})
            with torch.no_grad():
                fresh = [ledger(q, 'cache_reference_fresh') for q in qs]
                formal, logits = [], []
                with backend.model.video_cache(max_tokens=spec['context']) as stats:
                    for j, q in enumerate(qs):
                        formal.append(ledger(q, 'pipeline'))
                        logits.append(list(backend.last_logits))
                        write_json(output / f'formal_{j}.json', {'question': q,
                            'probabilities': formal[-1], 'logits': logits[-1], 'cache_check_pending': True})
                    repeated = [ledger(q, 'cache_repeat_after_other_queries') for q in qs]
                    check = cache_audit(formal, repeated, fresh, stats)
                    check.update(prefix_sha256=backend.prefix_sha256, feature_id=backend.feature_id)
                write_json(output / 'cache_validation.json', check)
                if not check['cached_gate_passed']:
                    raise ValueError('Native Cached repeat/isolation check failed')
            dims = dict(zip(DIMENSIONS, formal[1:], strict=True))
            curves = {'TG_single': formal[0], 'TG5_M2M4_max': fuse_max(dims), 'TG5_M2M4_mean': mean_fusion(dims)}
            write_json(output / 'prediction.json', {'key': current, 'questions': qs, 'single_probabilities': formal[0],
                'dimension_probabilities': dims, 'logits': logits, 'bounds': record['score_bounds'],
                'times': record['score_times'], 'formal_calls': 6, 'diagnostic_calls': 12})
            write_json(output / 'dense.json', {arm: project_svh(p, record['score_bounds'], row['duration'], row['n_clips'])
                                              for arm, p in curves.items()})
            files = ['prediction.json', 'dense.json', 'cache_validation.json'] + [f'formal_{i}.json' for i in range(6)]
            write_json(output / 'complete.json', {'status': 'complete', 'key': current, 'attempts': 18,
                'files': {name: file_digest(output / name) for name in files}})
            release_new_pixels(root, current)
            ledger.answers.clear()
            completed.append(current)
            atomic(folder / 'progress.json', {'phase': 'between_videos', 'completed': len(completed),
                'attempts': ledger.attempts, 'time': time.time()})
        if ledger.attempts != count or ledger.successes != count or ledger.tokens != tokens:
            raise ValueError('Complete shard cost differs from frozen contract')
        write_json(folder / 'complete.json', {'completed': len(completed), 'keys': completed,
            'attempts': ledger.attempts, 'successes': ledger.successes, 'logical_input_tokens': ledger.tokens,
            'ledger_sha256': file_digest(ledger.path), 'peak_allocated_bytes': torch.cuda.max_memory_allocated()})
    except BaseException as exc:
        write_json(folder / 'failure.json', {'case': current, 'error': repr(exc), 'traceback': traceback.format_exc(),
            'completed': len(completed), 'attempts': ledger.attempts, 'logical_input_tokens': ledger.tokens, 'retry': False})
        raise


def official_metrics(module, predictions, labels):
    if not predictions or any(len(p) != len(labels[v]) for v, p in predictions.items()):
        raise ValueError('All official predictions must exactly cover their registered label grid')
    return {'HL-mAP': module.compute_hl_ap(predictions, labels, num_workers=1),
        'HL-Hit1': module.compute_hl_hit1(predictions, labels), 'HL-Hitk': module.compute_hl_hitk(predictions, labels),
        'HL-IoU': module.compute_hl_iou(predictions, labels)}


def evaluate(root):
    from .full_eval import paired_cluster_interval
    from .tg_full import verify_prior

    if os.environ.get('CUDA_VISIBLE_DEVICES') != '':
        raise RuntimeError('Evaluation must be CPU-only')
    spec, exits = verify(root), read(root / 'all_workers_exited.json')
    if any(worker_is_alive(root, e) for e in exits['exits'].values()):
        raise RuntimeError('Every model worker must exit before label access')
    verify_prior(root)
    predictions, frozen, missing, checks = {}, {}, [], {}
    for row in spec['cases']:
        folder, key = root / 'cases' / row['key'], row['key']
        if not (folder / 'complete.json').exists():
            missing.append(key)
            continue
        receipt = read(folder / 'complete.json')
        for name, sha in receipt['files'].items():
            if file_digest(folder / name) != sha:
                raise ValueError('Prediction changed before evaluation')
            frozen[str(folder / name)] = sha
        pred, record = read(folder / 'prediction.json'), read(root / 'inputs' / key / 'input.json')
        if pred['questions'] != questions(row) or pred['bounds'] != record['score_bounds']:
            raise ValueError('Saved question or timeline changed')
        values = {'TG_single': pred['single_probabilities'], 'TG5_M2M4_max': fuse_max(pred['dimension_probabilities']),
                  'TG5_M2M4_mean': mean_fusion(pred['dimension_probabilities'])}
        dense = {arm: project_svh(p, pred['bounds'], row['duration'], row['n_clips']) for arm, p in values.items()}
        if dense != read(folder / 'dense.json'):
            raise ValueError('Frozen projections fail reconstruction')
        checks[key] = read(folder / 'cache_validation.json')
        if not checks[key]['cached_gate_passed']:
            raise ValueError('A completed video failed cache checks')
        predictions[key] = {arm: [x['score'] for x in cells] for arm, cells in dense.items()}
    write_json(root / 'prediction_freeze.json', {'files': frozen, 'missing': missing, 'labels_opened': False})
    binding = read(root / 'evaluation_binding.json')
    if file_digest(binding['labels_path_for_separate_evaluation']) != binding['labels_sha256']:
        raise ValueError('Released labels changed')
    labels = {r['vid']: r['saliency_scores'] for r in read(Path(binding['labels_path_for_separate_evaluation']))}
    for r in spec['cases']:
        if len(labels[r['vid']]) != r['n_clips']:
            raise ValueError('Frozen count receipts do not match released labels')
    definition = importlib.util.spec_from_file_location('svhighlights_pinned_eval', root / 'svhighlights_eval.py')
    official = importlib.util.module_from_spec(definition)
    definition.loader.exec_module(official)
    per_case = {}
    for row in spec['cases']:
        key, vid = row['key'], row['vid']
        per_case[key] = {arm: official_metrics(official, {vid: predictions[key][arm]}, labels)
                         if key in predictions else dict.fromkeys(METRICS, 0.) for arm in ARMS}
    groups = {'all35': spec['cases'], 'old14': [r for r in spec['cases'] if r['paired14']],
              'new21': [r for r in spec['cases'] if not r['paired14']]}
    groups.update({sport: [r for r in spec['cases'] if r['sport'] == sport] for sport in sorted({r['sport'] for r in spec['cases']})})
    summaries = {}
    for group, rows in groups.items():
        completed = [r for r in rows if r['key'] in predictions]
        metrics = {}
        for arm in ARMS:
            values = official_metrics(official, {r['vid']: predictions[r['key']][arm] for r in completed}, labels) if completed else dict.fromkeys(METRICS, 0.)
            metrics[arm] = {m: v * len(completed) / len(rows) for m, v in values.items()}
        summaries[group] = {'n': len(rows), 'completed': len(completed), 'metrics': metrics}
    baseline = {r['vid']: r['pred_saliency_scores'] for r in read(Path(binding['reze14_predictions']))}
    if file_digest(binding['reze14_predictions']) != binding['reze14_sha256'] or set(baseline) != {r['vid'] for r in groups['old14']}:
        raise ValueError('Paired REZE14 control changed')
    summaries['old14']['metrics']['REZE_original_8B'] = official_metrics(official, baseline, labels)
    paired = {a + '_minus_' + b: {m: paired_cluster_interval(
        [per_case[r['key']][a][m] - per_case[r['key']][b][m] for r in spec['cases']],
        [r['source_video_id'] for r in spec['cases']]) for m in METRICS}
        for a, b in ((ARMS[1], ARMS[0]), (ARMS[2], ARMS[0]), (ARMS[2], ARMS[1]))}
    starts, successes, tokens, phases = 0, 0, 0, Counter()
    ledger_hashes = {}
    for p in root.glob('shard_*/requests.jsonl'):
        ledger_hashes[str(p)] = file_digest(p)
        for line in p.read_text().splitlines():
            event = json.loads(line)
            if event['status'] == 'started':
                starts += 1
                tokens += event['input_tokens']
                phases[event['phase']] += 1
            elif event['status'] == 'complete':
                successes += 1
    result = {'status': 'complete' if len(predictions) == 35 and starts == successes == 630 else 'incomplete',
        'completed': len(predictions), 'fixed_denominator': 35, 'missing': missing, 'groups': summaries,
        'per_case': per_case, 'paired': paired, 'coverage': {r['key']: read(root / 'inputs' / r['key'] / 'coverage.json') for r in spec['cases']},
        'cache_checks': checks, 'cost': {'attempts': starts, 'successes': successes, 'logical_input_tokens': tokens,
            'phases': dict(phases), 'gpu_seconds': exits['gpu_seconds'], 'worker_starts': exits['worker_starts'],
            'retries': 0, 'generated_tokens': 0, 'ledger_sha256': ledger_hashes},
        'source_content_hours': spec['source_content_hours'], 'official_all320_result': False,
        'old_predictions_unchanged': True, 'technical_failure_metric_credit': 0}
    write_json(root / 'results.json', result)
    text = report_text(result, root)
    (root / 'REPORT.md').write_text(text)
    REPORT.write_text(text)
    write_json(root / 'complete.json', {'status': result['status'], 'completed': len(predictions),
        'results_sha256': file_digest(root / 'results.json'), 'old_outputs_unchanged': True})
    # Copy lightweight auditable outputs, never video or temporary pixel arrays.
    ARCHIVE.mkdir(parents=True, exist_ok=True)
    for p in root.rglob('*'):
        if p.is_file() and '__pycache__' not in p.parts and p.suffix in ('.json', '.jsonl', '.py', '.md', '.log'):
            target = ARCHIVE / p.relative_to(root)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, target)
    print(json.dumps({'status': result['status'], 'completed': len(predictions), 'all35': summaries['all35']}), flush=True)


def report_text(result, root):
    lines = ['# HighlightJEV L1：SVHighlights35 TG 结果', '',
        f"状态：{result['status']}，完成 {result['completed']}/35；35 场约 {result['source_content_hours']:.2f} 小时。",
        '五维使用 M2/M4 规则，VideoJev-4B 官方 Cached TG；没有运行 QA、L2、L3、音频或回看。', '',
        '## 配对指标（%）', '', '| 范围 | 方法 | HL-mAP | HL-Hit1 | HL-Hitk | HL-IoU |', '|---|---|---:|---:|---:|---:|']
    for group, summary in result['groups'].items():
        for arm, values in summary['metrics'].items():
            lines.append('| ' + group + ' | ' + arm + ' | ' + ' | '.join(f'{values[m]:.2f}' for m in METRICS) + ' |')
    lines += ['', '## 解释边界', '',
        'max 与 mean 均从同一批原生概率离线计算；没有额外推理或按标签调权。五维 TG 概率是匹配分数，不是统一校准的价值等级。',
        '旧 14 场与 REZE 配对；新增 21 场没有补跑 REZE。REZE 的模型及局部密集输入预算与本轮全片稀疏输入不同，不能将差异只归因于评分提示。',
        '仅覆盖本地匹配视频中的 7 类运动，缺失篮球；不是官方全 320 场结果。技术失败计入固定分母、零指标贡献，详见 results.json 的 missing。', '',
        '## 长视频采样与成本', '']
    widths = [v['mean_native_cell_seconds'] for v in result['coverage'].values()]
    direct = [v['direct_frame_cell_fraction'] for v in result['coverage'].values()]
    lines += [f'最多 512 帧形成 256 个原生概率单元；各视频平均单元宽度范围 {min(widths):.2f}–{max(widths):.2f} 秒。',
        f'有直接采样帧的 2 秒格占比范围 {100*min(direct):.2f}%–{100*max(direct):.2f}%；投影不提供额外视觉细节。',
        f"请求 {result['cost']['attempts']}/630，成功 {result['cost']['successes']}，逻辑输入 token {result['cost']['logical_input_tokens']:,}，GPU 生命周期 {result['cost']['gpu_seconds']:.3f} 秒。",
        '每视频含六题正式、六题 fresh 与六题 Cached 重复诊断。Cached 重复差异和跨路径差异单独记录；不声称 fresh/Cached 等价。', '',
        f'原始结果与账本：`{root}`。', f'轻量审计归档：`{ARCHIVE}`。',
        '每视频/每运动指标、配对置信区间、原生 logits、概率、输入契约、PTS 与失败记录均保留。', '']
    return '\n'.join(lines)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=['prepare', 'preprocess', 'freeze', 'queue', 'worker', 'evaluate'])
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--shard', type=int)
    args = parser.parse_args()
    if args.action == 'worker':
        worker(args.root, args.shard)
    elif args.action == 'queue':
        from .tg_full import queue
        queue(args.root, verify_fn=verify, module='highlightjev.tg_svhighlights')
    else:
        globals()[args.action](args.root)


if __name__ == '__main__':
    main()
