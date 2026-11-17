"""CPU finalizer: freeze predictions first, then open official labels once."""
import collections
import math
from pathlib import Path
from util import *
from core import order, intended_order, scores_for_order, integrate
from supervise import members


def metric(pred, gt):
    from vendor import svhighlights_eval as ev
    if set(pred)!=set(gt):raise ValueError('Evaluation IDs differ')
    for vid,scores in pred.items():
        if len(scores)!=len(gt[vid]) or any(not math.isfinite(x) or not 0<=x<=1 for x in scores):
            raise ValueError('Exact grid required; no evaluator padding/truncation')
    return {'HL-mAP':ev.compute_hl_ap(pred,gt,num_workers=1),
            'HL-Hit1':ev.compute_hl_hit1(pred,gt),
            'HL-Hitk':ev.compute_hl_hitk(pred,gt),'HL-IoU':ev.compute_hl_iou(pred,gt)}


def main():
    if (ROOT/'complete.json').exists():raise RuntimeError('Already finalized; no overwrite')
    receipt=read(ROOT/'all_workers_exited.json')
    manifest=check_freeze();vids=manifest['vids']
    predictions={a:{'native':{},'rank_sensitivity':{}} for a in manifest['arms']}
    video_audit={};ledgers={};exit_receipts={};actual_tokens=0;charged_tokens=0;attempts=0;gpu_seconds=0
    statuses=collections.Counter();by_stage={};records_by_vid={}
    for vid in vids:
        row=read(ROOT/'inputs'/vid/'row.json');folder=ROOT/'workers'/vid
        if (folder/'process.json').exists() and members(read(folder/'process.json')['pid']):
            raise RuntimeError('Owned model process remains; no evaluation')
        records={}
        if (folder/'ledger.json').exists():
            ledger=read(folder/'ledger.json');ledgers[str(folder/'ledger.json')]=sha(folder/'ledger.json')
            for a in ledger['attempts']:
                attempts+=1;charged_tokens+=a['charged_tokens'];statuses[a['status']]+=1
                counts=by_stage.setdefault(a['stage'],collections.Counter());counts[a['status']]+=1
                p=folder/'records'/(a['request_id']+'.json')
                if p.exists():
                    if a.get('record_sha256')!=sha(p):raise ValueError('Record/ledger SHA differs')
                    records[a['request_id']]=read(p)
                    r=records[a['request_id']];actual_tokens+=r.get('prompt_tokens',0)+r.get('output_tokens',0)
        records_by_vid[vid]=records
        if (folder/'exit.json').exists():
            ex=read(folder/'exit.json');exit_receipts[vid]=ex;gpu_seconds+=ex['gpu_lifecycle_seconds']
            if ex['remaining_owned_processes']:raise ValueError('GPU cleanup not complete')
        baseline=order(row['scores']);rankings={'B0':baseline};audit={}
        for arm in ('D','F'):
            r=records.get(vid+'__'+arm)
            valid=r is not None and r['status']=='complete'
            rankings[arm]=intended_order(row['scores'],r['parsed']['groups']) if valid else baseline[:]
            audit[arm]=dict(status=r['status'] if r else 'unattempted_dependency_or_worker_failure',
                fallback_to_B0=not valid,changed_intended_top5=rankings[arm][:5]!=baseline[:5],
                picks=r.get('wire_parsed') if r else None)
        pairs=read(folder/'pairs.json') if (folder/'pairs.json').exists() else []
        for stage,arm in (('C_verify','F_C'),('V_verify','F_V15')):
            outputs={p['pair_id']:records.get(p['pair_id']+'__'+stage) for p in pairs}
            if pairs:
                rankings[arm],traces=integrate(rankings['F'],pairs,outputs)
            else:rankings[arm]=rankings['F'][:];traces=[]
            audit[arm]=dict(fixed_pair_count=5,available_pair_count=len(pairs),
                attempted=sum(r is not None for r in outputs.values()),
                valid=sum(r is not None and r['status']=='complete' for r in outputs.values()),
                accepted=sum(t['accepted'] for t in traces),traces=traces)
        for arm in manifest['arms']:
            exported=scores_for_order(row['scores'],rankings[arm])
            for encoding in ('native','rank_sensitivity'):
                predictions[arm][encoding][vid]=exported[encoding]
            audit.setdefault(arm,{})['intended_top5']=exported['intended_top5']
            audit[arm]['native_top5']=order(exported['native'])[:5]
            audit[arm]['native_ties_mask_intended_order']=order(exported['native'])!=rankings[arm]
        if (folder/'fact_memory.json').exists():
            memory=read(folder/'fact_memory.json')
            audit['memory']=dict(total_facts=len(memory['bank']['facts']),
                active_facts=len(memory['fact_ids']),read_tokens=memory['read_audit']['new_F_tokens'],
                facts_local_to_any_candidate=sum(bool(f['local_clip_ids']) for f in memory['bank']['facts']),
                independent_semantic_validation=False)
        video_audit[vid]=audit
    if attempts>LIMITS['attempts'] or charged_tokens>LIMITS['tokens'] or len(exit_receipts)>LIMITS['workers']:
        raise ValueError('Operational count budget violation')
    write(ROOT/'predictions.json',predictions,new=True)
    write(ROOT/'prediction_freeze.json',dict(at=now(),predictions_sha256=sha(ROOT/'predictions.json'),
        ledger_sha256=ledgers,gt_opened=False,all_owned_workers_exited=True),new=True)
    binding=read(OLD/'binding.json');label_path=Path(binding['labels_path_for_separate_evaluation'])
    if sha(label_path)!=binding['labels_sha256']:raise ValueError('Official label hash changed')
    gt_all={r['vid']:r['saliency_scores'] for r in read(label_path)}
    gt={vid:gt_all[vid] for vid in vids}
    metrics={};per_video={}
    for arm in manifest['arms']:
        metrics[arm]={encoding:metric(p,gt) for encoding,p in predictions[arm].items()}
        per_video[arm]={vid:metric({vid:predictions[arm]['native'][vid]},{vid:gt[vid]}) for vid in vids}
    # Post-hoc coverage is descriptive only and is never fed back into selection.
    coverage={}
    for vid in vids:
        row=read(ROOT/'inputs'/vid/'row.json');positive={i for i,g in enumerate(gt[vid]) if g==1}
        globals_={min(row['clip_count']-1,int(row['frames'][p]['pts']//2)) for p in row['global_positions']}
        pool=set(row['candidate_clips'])
        coverage[vid]=dict(gt_positive_clips=len(positive),candidate_clips=len(pool),
            positive_in_candidates=len(positive&pool),global_sampled_clips=len(globals_),
            positive_at_global_samples=len(positive&globals_))
    costs=dict(attempts=attempts,formal_attempt_limit=140,actual_known_tokens=actual_tokens,
        charged_tokens=charged_tokens,token_limit=LIMITS['tokens'],retries=0,
        model_workers=len(exit_receipts),max_parallel_gpus=3,gpu_lifecycle_seconds=gpu_seconds,
        gpu_lifecycle_hours=gpu_seconds/3600,gpu_seconds_limit=LIMITS['gpu_seconds'],
        lifecycle_limit_passed=all(e['within_lifecycle_limit'] for e in exit_receipts.values()),
        previous_budget_transferred=0,statuses=dict(statuses),by_stage=by_stage)
    startup=read(ROOT/'startup_recovery.json')
    costs.update(prior_failed_initializations=3,prior_startup_gpu_seconds=startup['prior_gpu_seconds'],
        cumulative_sv_gpu_seconds=gpu_seconds+startup['prior_gpu_seconds'],
        cumulative_sv_worker_starts=len(exit_receipts)+3,model_generation_retries=0)
    if costs['cumulative_sv_gpu_seconds']>12600:
        raise ValueError('Cumulative SV lifecycle budget including initialization failures exceeded')
    evaluation=dict(at=now(),scope='Fixed 7-video development pilot; not full320',
        metrics=metrics,per_video=per_video,video_audit=video_audit,coverage=coverage,costs=costs,
        labels_sha256=binding['labels_sha256'],predictions_sha256=sha(ROOT/'predictions.json'),
        ledger_sha256=ledgers,manifest_sha256=sha(ROOT/'manifest.json'),limits=LIMITS,
        evaluator_revision=binding['official_evaluator_revision'],gt_after_prediction_freeze=True)
    write(ROOT/'evaluation.json',evaluation,new=True)
    lines=['# SVHighlights 稀疏事实记忆与核验：七视频测试结果','',
        f'完成时间：{now()}。固定七种运动、七场完整视频，约15.84小时；Qwen3-VL-8B-Instruct，最多三卡并行。',
        '', '## 范围与方法', '',
        '每场64个全局时刻，八组各八帧生成事实记忆。D/F共享同一组全局帧与20个固定候选中心帧；'
        'C/V15共享五对候选、固定局部帧和事实读取。无动态回看、训练、音频或边界改写。'
        '复用旧REZE分数构造候选并补齐完整2秒网格；因此D也是依赖REZE候选的无文字记忆对照，并非全视频原生Direct。',
        '', '## 官方指标：原分数多重集保留', '',
        '|组别|HL-mAP|HL-Hit1|HL-Hitk|HL-IoU|','|---|---:|---:|---:|---:|']
    for arm in manifest['arms']:
        m=metrics[arm]['native'];lines.append('|'+arm+'|'+ '|'.join(f'{v:.2f}' for v in m.values())+'|')
    lines += ['', '主表保留原REZE分数多重集；同分可能掩盖部分意图排序变化。以下仅为所有组统一做的CPU秩编码敏感性检查，不是新模型预测。',
        '', '|组别|HL-mAP|HL-Hit1|HL-Hitk|HL-IoU|','|---|---:|---:|---:|---:|']
    for arm in manifest['arms']:
        lines.append('|'+arm+'|'+ '|'.join(f'{v:.2f}' for v in metrics[arm]['rank_sensitivity'].values())+'|')
    lines += ['', '## 每场结果（HL-mAP）','', '|视频|B0|D|F|F+C|F+V15|','|---|---:|---:|---:|---:|---:|']
    for vid in vids:
        lines.append('|'+vid+'|'+ '|'.join(f'{per_video[a][vid]["HL-mAP"]:.2f}' for a in manifest['arms'])+'|')
    lines += ['', '## 运行质量与资源','',
        f'- 实际尝试 {attempts}/140；状态分布：`{dict(statuses)}`；零重试。',
        f'- 已知实际token {actual_tokens:,}；含失败预留记账 {charged_tokens:,}/{LIMITS["tokens"]:,}。',
        f'- {len(exit_receipts)}/7 个worker，GPU生命周期 {gpu_seconds:.2f} 秒（{gpu_seconds/3600:.4f} GPUh）。',
        f'- v1另有3次GPU编号解析启动失败，0模型请求；消耗{startup["prior_gpu_seconds"]:.2f} GPU秒。含该失败的累计成本为{costs["cumulative_sv_gpu_seconds"]:.2f} GPU秒，累计启动{costs["cumulative_sv_worker_starts"]}个worker。',
        '- 所有七条均纳入分母。失败/未运行选片保留B0；无效或不确定核验保留F；账本不与其他实验合并。',
        '- 本轮成本仅统计新增记忆/选片/核验；旧REZE初始化已缓存，不能把新增成本当作从原视频开始的端到端总成本。',
        f'- 阶段状态：`{dict(by_stage)}`。',
        f'- 普通/详细核验接受替换数：{sum(video_audit[v]["F_C"]["accepted"] for v in vids)} / {sum(video_audit[v]["F_V15"]["accepted"] for v in vids)}；各固定35对。',
        '', '## 结论边界与诊断', '',
        '这是七场既有开发视频上的迁移诊断，不能当作SVHighlights全量结果或SOTA。'
        '同场D/F与两种核验控制模型和对应阶段图像，但核验比D/F额外看到固定局部帧；C与V15才是核验提示/结构对照。'
        '与TVSum实验同时改变了数据集、模型和采样密度，不能单独归因于长视频。',
        '', '全局事实来源每约91–177秒才有一个时刻，候选与事实往往不重合。事实引用合法仅表示来源可追踪，不代表语义正确；'
        '后续应结合保存的事实、候选覆盖、无效原因和替换轨迹审查，不能只看平均指标推断机制有效。',
        '', '## 可审计产物', '',
        f'- 数据根目录：`{ROOT}`',
        f'- 冻结协议：`{ROOT}/protocol.md`；源码：`{ROOT}/source_snapshot/`。',
        '- `evaluation.json` 含逐视频结果、覆盖率、回退、核验轨迹及独立成本。',
        '- `workers/<vid>/requests`、`records`、`fact_memory.json`、`pairs.json`、`ledger.json`保留提示、原始响应和证据。',
        '', '## Material Passport', '',
        '来源：旧REZE七视频冻结预测、原视频、官方SVHighlights评价代码；事实与选择来自本轮固定8B。'
        '作者身份：模型生成观察与排序，CPU负责契约校验/冻结/导出，未独立人工验证事实。'
        '所有旧源码、预测、失败与账本保留；本轮没有推送远程。','']
    report='\n'.join(lines)
    (ROOT/'results.md').write_text(report)
    for docs in (Path('/home/linyifei/MERIT/docs'),Path('/home/linyifei/MERIT-based-method/docs')):
        p=docs/'revalue_svhighlights_sparse7_v1_1_results_2026-11-09.md'
        with p.open('x') as f:f.write(report)
    write(ROOT/'complete.json',dict(at=now(),evaluation_sha256=sha(ROOT/'evaluation.json'),
        predictions_sha256=sha(ROOT/'predictions.json'),ledger_sha256=ledgers,costs=costs,
        full_video_denominator=7,owned_model_processes_remaining=0),new=True)
    write(ROOT/'status.json',dict(at=now(),status='complete',attempts=attempts,metrics=metrics))
    print(json.dumps(dict(costs=costs,metrics=metrics),indent=2),flush=True)


if __name__=='__main__':main()
