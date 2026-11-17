"""Freeze/read existing artifacts; produce new CPU-only metric supplements."""
import argparse
import csv
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from datetime import datetime
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
BASE = Path('/ssd/linyifei/qvhighlights-zeroshot')
MEM = BASE/'revalue_tvsum_fact_local_40v_27b_v1_2026-11-07'
VER = BASE/'revalue_tvsum_value15_consistency40_27b_v2_2026-11-09'
GEN = BASE/'revalue_generic_highlight_tvsum_full50_8b27b_v1_2026-11-10'
GEN_REPORT = GEN/'all_models_report_v2'
BINDING = BASE/'revalue_tvsum_dense_memory_10v_27b_v1_2026-11-06/evaluation_binding.json'
OLD_METRICS = Path('/home/linyifei/MERIT/experiments/revalue_generic_highlight_full50_v1/metrics.py')
ZERO = dict(model_requests=0, model_tokens=0, model_workers=0, retries=0,
            gpu_allocations=0, gpu_seconds=0)


def read(path): return json.loads(Path(path).read_text())
def sha(path): return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def now(): return datetime.now(ZoneInfo('Asia/Shanghai')).isoformat()


def write(path, obj):
    with Path(path).open('x') as stream:
        json.dump(obj, stream, indent=2, ensure_ascii=False, allow_nan=False)
        stream.write('\n')


def processes():
    raw = subprocess.check_output(['ps', '-u', str(os.getuid()), '-o', 'pid,ppid,etime,args'], text=True)
    terms = ('vllm', 'EngineCore', 'VllmWorker', 'svhighlights_independent', 'worker.py', 'supervise.py')
    return [line for line in raw.splitlines() if any(t in line for t in terms)]


def assert_hashes(items):
    for path, expected in items.items():
        if sha(path) != expected: raise ValueError('Source changed: '+path)


def freeze():
    if os.environ.get('CUDA_VISIBLE_DEVICES') != '': raise RuntimeError('CPU only')
    path = HERE/'source_manifest.json'
    if path.exists():
        assert_hashes(read(path)['sha256']); print('Existing freeze verified'); return
    binding = read(BINDING)
    if sha(binding['label_path']) != binding['label_sha256']: raise ValueError('Annotation source changed')
    for root, name in [(MEM,'predictions.json'), (VER,'clip_predictions.json')]:
        done = read(root/'complete.json')
        if sha(root/name) != done['output_sha256'][str(root/name)]: raise ValueError('Old prediction freeze mismatch')
        if done['owned_processes_remaining'] != 0: raise ValueError('Old run not closed')
    report = read(GEN_REPORT/'report.json')
    if sha(GEN_REPORT/'merged_predictions.json') != report['merged_predictions_sha256']:
        raise ValueError('Full50 merged freeze mismatch')
    if report['annotation_sha256'] != binding['label_sha256']: raise ValueError('Different annotations')
    files = [BINDING, Path(binding['label_path']), OLD_METRICS,
             OLD_METRICS.parent/'vendor/umt_tvsum.py']
    for root in (MEM, VER):
        files += [root/'complete.json', root/'campaign_plan.json', root/'evaluation.json']
    files += [MEM/'predictions.json', VER/'clip_predictions.json', VER/'clip_prediction_freeze.json',
              GEN_REPORT/'merged_predictions.json', GEN_REPORT/'report.json', GEN_REPORT/'merge_freeze.json']
    ledgers = sorted(set(p for root in (MEM,VER,GEN) for p in root.rglob('ledger.json')))
    files += ledgers + [HERE/n for n in ('PROTOCOL.md','metrics.py','test_metrics.py','supplement.py')]
    mp, vp = read(MEM/'campaign_plan.json'), read(VER/'campaign_plan.json')
    if mp['videos'] != vp['videos'] or mp['videos'] != report['scopes']['new40']['videos']:
        raise ValueError('Different fixed40 lists')
    payload = dict(version=1, created_at=now(), request='也计算一下map15和map50',
        new_experiment_limits=ZERO, new_experiment_execution_authorized=False,
        prediction_sources={'memory':str(MEM/'predictions.json'),
                            'verifier':str(VER/'clip_predictions.json'),
                            'scoring50':str(GEN_REPORT/'merged_predictions.json')},
        label_path=binding['label_path'],
        scopes={'memory':{'fixed40':mp['videos'],'previous10':mp['prior10'],'previous30':mp['prior30']},
                'verifier':{'fixed40':vp['videos'],'previous10':vp['prior10'],'previous30':vp['additional30']},
                'scoring50':{k:v['videos'] for k,v in report['scopes'].items()}},
        primary_label_aggregation='mean_20_annotators',grid_seconds=2,
        percentages=[15,50],positive_count='floor(N*percent/100)',
        gt_tie_break='ascending_clip_index',prediction_ties='sklearn threshold groups; no tie breaking',
        ap_definition='sklearn non-interpolated full-curve AP, macro-average across videos',
        sensitivity=['mean_of_individual_annotator_AP','include_all_consensus_GT_boundary_ties'],
        ledgers=[str(p) for p in ledgers],sha256={str(p):sha(p) for p in files},
        process_evidence=processes(),new_metrics_not_computed=True)
    write(path,payload)
    print('Frozen',len(payload['sha256']),'files;',len(ledgers),'old ledgers')


def load_old_metrics():
    spec = importlib.util.spec_from_file_location('umt_metrics_frozen', OLD_METRICS)
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    return module


def csv_write(path, rows):
    with Path(path).open('x', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader();writer.writerows(rows)


def evaluate():
    if os.environ.get('CUDA_VISIBLE_DEVICES') != '': raise RuntimeError('CPU only')
    if (HERE/'completion_receipt.json').exists():
        receipt=read(HERE/'completion_receipt.json');assert_hashes(receipt['output_sha256'])
        assert_hashes(read(HERE/'source_manifest.json')['sha256']);print('Already completed; verified');return
    begin=time.monotonic();manifest=read(HERE/'source_manifest.json')
    assert_hashes(manifest['sha256'])
    import numpy as np
    import sklearn
    import torch
    from metrics import video_metrics, bootstrap
    torch.set_num_threads(1)
    old=load_old_metrics()
    labels=read(manifest['label_path'])
    memory=read(MEM/'predictions.json');verifier=read(VER/'clip_predictions.json')
    raw=read(GEN_REPORT/'merged_predictions.json')
    scoring={}
    for arm, values in raw.items():
        scoring[arm]={}
        for vid, item in values.items():
            if item['status']!='complete' or not item.get('scores_2s'):
                raise ValueError('No complete frozen curve: '+arm+'/'+vid)
            scoring[arm][vid]=item['scores_2s']
    for vid in manifest['scopes']['memory']['fixed40']:
        if memory['native']['B0'][vid] != scoring['REZE_8B'][vid]: raise ValueError('REZE sources differ')
        if memory['native']['F_local'][vid] != verifier['native_score_swap']['F_local'][vid]:
            raise ValueError('Verifier baseline differs from frozen F-local')
    families={'memory':memory,'verifier':verifier,'scoring50':{'native':scoring}}
    previous={'memory':read(MEM/'evaluation.json')['metrics'],
              'verifier':read(VER/'evaluation.json')['final_selection']['per_video'],
              'scoring50':read(GEN_REPORT/'report.json')['per_video']}
    # Cache duplicated frozen curves. Every unique actual curve still gets two independent AP implementations.
    cache={};details={};top5_checks=[];flat=[];summaries=[];paired=[]
    for family, exports in families.items():
        details[family]={}
        scopes=manifest['scopes'][family]
        complete_ids=scopes['full50' if family=='scoring50' else 'fixed40']
        for export, arms in exports.items():
            details[family][export]={}
            for arm, values in arms.items():
                if set(values)!=set(complete_ids):raise ValueError('Incomplete full denominator')
                dest={};details[family][export][arm]=dest
                for vid in complete_ids:
                    scores=values[vid]
                    key=(vid,hashlib.sha256(np.asarray(scores,dtype=np.float32).tobytes()).hexdigest())
                    if key not in cache:
                        item=video_metrics(scores,labels[vid]['anno'])
                        old_result=old.video_metrics(scores,labels[vid]['anno'])
                        item.update(Top5_AP=old_result['Top5_AP'],annotator_Top5_AP=old_result['annotator_AP'])
                        cache[key]=item
                    item=cache[key];dest[vid]=item
                    expected=(previous[family][export]['per_video'][arm][vid] if family=='memory' else
                              previous[family][export][arm][vid] if family=='verifier' else previous[family][arm][vid])
                    if abs(item['Top5_AP']-expected['Top5_AP'])>1e-10:
                        raise ValueError('Historical Top-5 changed: '+str((family,export,arm,vid)))
                    if not np.allclose(item['annotator_Top5_AP'],expected['annotator_AP'],atol=1e-10,rtol=0):
                        raise ValueError('Historical annotator AP changed')
                    top5_checks.append(dict(family=family,export=export,arm=arm,vid=vid,passed=True))
                    flat.append(dict(family=family,export=export,arm=arm,vid=vid,
                        Top5_mAP=item['Top5_AP'],mAP15=item['primary']['mAP15'],mAP50=item['primary']['mAP50'],
                        annotator_mAP15=item['per_annotator']['mAP15'],annotator_mAP50=item['per_annotator']['mAP50'],
                        inclusive_mAP15=item['inclusive_boundary']['mAP15'],inclusive_mAP50=item['inclusive_boundary']['mAP50'],
                        n_clips=item['n_clips'],gt15_boundary_tie=item['targets']['15']['boundary_tie'],
                        gt50_boundary_tie=item['targets']['50']['boundary_tie'],
                        positive15=item['targets']['15']['positives'],positive50=item['targets']['50']['positives'],
                        inclusive_positive15=item['targets']['15']['inclusive_positives'],
                        inclusive_positive50=item['targets']['50']['inclusive_positives'],
                        unique_prediction_scores=item['unique_prediction_scores']))
                official=old.author_top5_map(values,labels)
                if abs(official-np.mean([i['Top5_AP'] for i in dest.values()]))>.00051:
                    raise ValueError('Official UMT mismatch')
                for scope, vids in scopes.items():
                    result=dict(family=family,export=export,scope=scope,arm=arm,denominator=len(vids),
                        Top5_mAP=float(np.mean([dest[v]['Top5_AP'] for v in vids])))
                    for rule in ('primary','per_annotator','inclusive_boundary'):
                        for metric in ('mAP15','mAP50'):
                            result[rule+'_'+metric]=float(np.mean([dest[v][rule][metric] for v in vids]))
                    summaries.append(result)
            if family=='memory':
                contrasts=[('D_1fps','B0'),('F','D_1fps'),('FV','F'),('FV_read','FV'),('F_local','D_1fps'),
                           ('F_local','F'),('FV_local','F_local'),('FV_local','FV_read')]
            elif family=='verifier':
                contrasts=[('F_Cverify','F_local'),('F_V15old','F_local'),('F_V15verify','F_local'),
                           ('F_V15verify','F_Cverify'),('F_V15verify','F_V15old')]
            else:
                contrasts=[('context_8B','REZE_8B'),('revised_8B','REZE_8B'),('revised_8B','context_8B'),
                           ('context_27B','REZE_8B'),('revised_27B','REZE_8B'),('revised_27B','context_27B')]
            for scope, vids in scopes.items():
                for a,b in contrasts:
                    for metric in ('mAP15','mAP50'):
                        delta=[details[family][export][a][v]['primary'][metric]-details[family][export][b][v]['primary'][metric] for v in vids]
                        stat=bootstrap(delta)
                        paired.append(dict(family=family,export=export,scope=scope,contrast=a+' - '+b,metric=metric,
                            delta_pp=stat['mean'],ci95_low=stat['ci95'][0],ci95_high=stat['ci95'][1],
                            denominator=stat['n'],improved=stat['improved'],worse=stat['worse'],unchanged=stat['unchanged']))
            print(f'{family}/{export} complete: {len(arms)} arms x {len(complete_ids)} videos',flush=True)
    if torch.cuda.is_initialized():raise RuntimeError('Unexpected CUDA initialization')
    assert_hashes(manifest['sha256'])
    result=dict(created_at=now(),protocol_sha256=sha(HERE/'PROTOCOL.md'),
        source_manifest_sha256=sha(HERE/'source_manifest.json'),summary=summaries,paired=paired,
        per_video=details,top5_reproduction_checks=len(top5_checks),
        unique_actual_curve_pairs_checked_with_sklearn_and_independent_AP=len(cache),
        new_experimental_consumption=ZERO,official_hivid_protocol_reproduction=False)
    write(HERE/'results.json',result);csv_write(HERE/'summary.csv',summaries)
    csv_write(HERE/'per_video.csv',flat);csv_write(HERE/'paired.csv',paired)
    write(HERE/'validation.json',dict(status='passed',top5_checks=top5_checks,
        sklearn_independent_AP_all_curves_match=True,full_denominators=True,
        source_hashes_unchanged=True,CUDA_initialized=False,
        unit_tests=read(HERE/'test_receipt.json')))
    report=render(result,manifest)
    (HERE/'REPORT.md').write_text(report)
    outputs=['results.json','summary.csv','per_video.csv','paired.csv','validation.json','REPORT.md',
             'source_manifest.json','test_receipt.json']
    write(HERE/'completion_receipt.json',dict(created_at=now(),status='complete',
        new_experimental_consumption=ZERO,cpu_wall_seconds=time.monotonic()-begin,
        source_manifest_sha256=sha(HERE/'source_manifest.json'),old_sources_and_ledgers_unchanged=True,
        old_ledger_count=len(manifest['ledgers']),owned_experiment_processes=processes(),
        output_sha256={str(HERE/n):sha(HERE/n) for n in outputs}))
    print(report,flush=True)


def render(result,manifest):
    rows=result['summary']
    lines=['# TVSum mAP15 / mAP50 补充评价结果（2026-11-10）','',
        '仅复用已有预测进行 CPU 补算；新增模型调用、token、GPU 秒和模型 worker 均为 0。原预测、失败与实验账本不变。',
        '', '## 指标口径','',
        '主 mAP15/mAP50：原 2 秒网格上，20 人评分取均值，真实评分最高 floor(15%×N) / floor(50%×N) 为正样本；GT 同分按时间索引升序。对完整原分数计算 sklearn AP，再按视频等权平均。预测并列保持；不是只取前 15/50 个预测，也不是 IoU 阈值。',
        'Top-5 mAP 保持原 UMT 口径，20 人分别按中位数二值化并只评价预测前 5 格。两者的 GT 聚合、评价范围和 AP 积分定义都不同，数字不可直接横比。',
        '本轮是明确定义的补充诊断，不是 HiVid 同划分/同实现复现，也不是 Mr.HiSum 5 秒原协议。全部均为已使用开发视频。','']
    tables=[('1. 原固定 40 视频：记忆对照','memory','native','fixed40'),
            ('2. 同 40 视频：核验对照（原 slot-rank）','verifier','slot_rank','fixed40'),
            ('3. 已完成全 50 视频：窗口评分对照','scoring50','native','full50')]
    for title,family,export,scope in tables:
        lines += ['## '+title,'','| 方法 | 视频数 | 原 Top-5 mAP | mAP15 | mAP50 |','|---|---:|---:|---:|---:|']
        for r in rows:
            if (r['family'],r['export'],r['scope'])==(family,export,scope):
                lines.append(f'| {r["arm"]} | {r["denominator"]} | {r["Top5_mAP"]:.4f} | {r["primary_mAP15"]:.4f} | {r["primary_mAP50"]:.4f} |')
        lines += ['']
        if family=='verifier':
            lines += ['该组主导出用严格排名编码，已消除原预测并列。只能与本表同导出的 F-local 比较；不能将其完整 AP 与上一表 native F-local 的差直接归因于核验。native-score-swap 敏感性见 summary.csv。无效或弃判保留原 F-local，不删除样本。','']
        if family=='scoring50':
            lines += ['此组是另外已完成的背景/价值规则窗口评分实验，单独补算；不与上述记忆/核验混称一个消融。REZE 为 8B，尚无该轮同条件 27B REZE 对照。dev10/new40/full50 分列在 summary.csv。','']
    lines += ['## 主配对差值（百分点）','','| 组别 | 比较 | 指标 | 差值 | 视频级 95% 区间 | 升/降/平 |','|---|---|---|---:|---|---|']
    keep={'F_local - D_1fps','FV_local - F_local','F_Cverify - F_local','F_V15verify - F_local',
          'F_V15verify - F_Cverify','revised_27B - REZE_8B','revised_27B - context_27B'}
    for p in result['paired']:
        if (p['contrast'] in keep and p['scope'] in ('fixed40','full50')
                and (p['family'],p['export']) in [('memory','native'),('verifier','slot_rank'),('scoring50','native')]):
            lines.append(f'| {p["family"]} | {p["contrast"]} | {p["metric"]} | {p["delta_pp"]:+.4f} | [{p["ci95_low"]:+.4f}, {p["ci95_high"]:+.4f}] | {p["improved"]}/{p["worse"]}/{p["unchanged"]} |')
    lines += ['', '视频配对 bootstrap 10,000 次、seed=42；后补多指标开发诊断，未作多重比较校正，不据此宣称独立泛化显著性。',
              '', '## 标注与并列敏感性','','所有方法同时提供两套辅助结果，不按高低择优：',
              '- `per_annotator_mAP15/50`：20 人各自选 GT 最高比例，分别 AP 后平均。',
              '- `inclusive_boundary_mAP15/50`：共识 GT 边界所有同分均为正，实际比例可能超过 15%/50%。',
              '- `per_video.csv` 记录 GT 边界并列、严格/含边界正例数、预测唯一分数数目。', '']
    base=result['per_video']['scoring50']['native']['REZE_8B']
    for pct in (15,50):
        ties=sum(v['targets'][str(pct)]['boundary_tie'] for v in base.values())
        ratio=sum(v['targets'][str(pct)]['inclusive_positives']/v['n_clips'] for v in base.values())/len(base)*100
        lines.append(f'- 全50视频：{pct}% GT 边界同分 {ties}/50；包含全部边界同分时平均正例占比 {ratio:.2f}%。')
    lines += ['', '## 验证与交付','',
        f'- {result["top5_reproduction_checks"]} 条逐视频/导出/方法记录完整复现旧 Top-5 及其 20 人 AP，所有方法汇总与冻结 UMT 作者函数一致。',
        f'- {result["unique_actual_curve_pairs_checked_with_sklearn_and_independent_AP"]} 个唯一视频/分数输入的新增 AP 均经过 sklearn 与独立阈值分组实现交叉核对。',
        '- 单元测试涵盖 floor-K、GT 并列、预测并列、常数/完美/反序预测、20 人聚合及非法输入。',
        f'- {len(manifest["ledgers"])} 份既有账本及所有声明输入 SHA256 前后不变；无权重加载、实验 worker 或 GPU 分配。',
        '- 完整清单/哈希：source_manifest.json；逐视频结果：per_video.csv；分组汇总与敏感性：summary.csv；配对区间：paired.csv；验证：validation.json；收据：completion_receipt.json。',
        '', '计算目录：`'+str(HERE)+'`。协议与可复算脚本保存在同目录。',
        '', '## 依据','',
        '- [UMT 官方评价](https://github.com/TencentARC/UMT/blob/main/datasets/tvsum.py)：原 Top-5 mAP。',
        '- [Mr.HiSum §4.3](https://proceedings.neurips.cc/paper_files/paper/2023/file/7f880e3a325b06e3601af1384a653038-Paper-Datasets_and_Benchmarks.pdf)：GT 最高 15%/50% 定义正例的思路。',
        '- [HiVid §4](https://arxiv.org/html/2602.14214v1#S4)：TVSum 报告 mAP15/mAP50 的先例；本次未宣称同协议复现。','']
    return '\n'.join(lines)


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('action',choices=['freeze','evaluate'])
    args=parser.parse_args()
    {'freeze':freeze,'evaluate':evaluate}[args.action]()
