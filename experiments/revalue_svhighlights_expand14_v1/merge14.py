"""Publish matched model comparison after the fourteen-video 27B run completes."""
from pathlib import Path
from util import *

PRIOR=Path('/ssd/linyifei/qvhighlights-zeroshot/revalue_svhighlights_sparse7_8b_v1_1_2026-11-09')


def main():
    check_freeze();scope=read(ROOT/'scope.json');sparse=ROOT/'sparse'
    done=read(sparse/'complete.json');new=read(sparse/'evaluation.json')
    if sha(sparse/'evaluation.json')!=done['evaluation_sha256']:raise ValueError('27B evaluation changed')
    olddone=read(PRIOR/'complete.json');old=read(PRIOR/'evaluation.json')
    if sha(PRIOR/'evaluation.json')!=olddone['evaluation_sha256']:raise ValueError('Original 8B evaluation changed')
    if set(old['video_audit'])!=set(scope['original7']):raise ValueError('Model comparison scope differs')
    for vid in scope['original7']:
        if sha(sparse/'inputs'/vid/'row.json')!=sha(PRIOR/'inputs'/vid/'row.json'):
            raise ValueError('Original-seven frozen input differs')
    base=read(ROOT/'baseline_artifacts/complete.json')
    account=dict(new_REZE8B_initialization=base,new_27B_sparse_methods=new['costs'],
        original7_8B_methods_reused_only=old['costs'],no_budget_transfers=True,
        total_new_gpu_seconds=base['gpu_lifecycle_seconds']+new['costs']['gpu_lifecycle_seconds'],
        total_new_attempts=base['attempts']+new['costs']['attempts'],
        note='Baseline request is one three-second next-token window; sparse request is one structured response.')
    comparison=dict(at=now(),all14={a:m['native'] for a,m in new['metrics'].items()},
        matched_original7=dict(old_8B={a:m['native'] for a,m in old['metrics'].items()},
            new_27B=new['subgroup_metrics']['original7']),
        additional7=new['subgroup_metrics']['additional7'],accounting=account,
        immutable_inputs_verified=True,old_evaluation_sha256=sha(PRIOR/'evaluation.json'),
        new_evaluation_sha256=sha(sparse/'evaluation.json'),scope_sha256=sha(ROOT/'scope.json'))
    write(ROOT/'comparison.json',comparison,new=True)
    lines=['# SVHighlights 十四视频扩测：27B 稀疏记忆与核验','',
        '原七场与新增七场均运行27B。历史8B结果仅用于原七场匹配比较，未拼成十四场27B结果。',
        '每场固定64个全局时刻；20个候选仍由同一8B REZE评分器生成。没有新增密集文字记忆或动态回看。','',
        '## 十四视频主结果','', '|组别|HL-mAP|HL-Hit1|HL-Hitk|HL-IoU|','|---|---:|---:|---:|---:|']
    for arm,m in comparison['all14'].items():lines.append('|'+arm+'|'+ '|'.join(f'{v:.2f}' for v in m.values())+'|')
    lines += ['', '## 原七视频匹配比较','', '|组别|8B mAP|27B mAP|8B Hit1|27B Hit1|','|---|---:|---:|---:|---:|']
    for arm,m in comparison['matched_original7']['old_8B'].items():
        n=comparison['matched_original7']['new_27B'][arm]
        lines.append(f'|{arm}|{m["HL-mAP"]:.2f}|{n["HL-mAP"]:.2f}|{m["HL-Hit1"]:.2f}|{n["HL-Hit1"]:.2f}|')
    lines += ['', '## 新增七视频','', '|组别|HL-mAP|HL-Hit1|HL-Hitk|HL-IoU|','|---|---:|---:|---:|---:|']
    for arm,m in comparison['additional7'].items():lines.append('|'+arm+'|'+ '|'.join(f'{v:.2f}' for v in m.values())+'|')
    lines += ['', '## 质量与成本','',
        f'- 新七场 REZE 初始化：{base["attempts"]:,} 次窗口评分，{base["tokens"]:,} token，{base["gpu_lifecycle_seconds"]:.2f} GPU秒。',
        f'- 全十四场27B：{new["costs"]["attempts"]}/280 次，{new["costs"]["charged_tokens"]:,}记账token，{new["costs"]["gpu_lifecycle_seconds"]:.2f} GPU秒。',
        f'- 27B阶段状态：`{new["costs"]["by_stage"]}`；零重试。四卡运行时间按卡数乘以墙钟时间计费。',
        '- 固定十四场完整分母；选片失败保留REZE，核验失败或不确定保留F。原始失败和未运行依赖槽位均保留。',
        '', '## 解释边界','',
        '这是固定开发样本的迁移诊断，覆盖七种运动、每类两场；没有篮球，不是官方320视频全量。'
        '原七场图像、PTS、候选池、任务正文、schema和输出上限固定。27B使用自己的tokenizer、processor及运行环境，不能排除这些模型配套差异。'
        '所有阶段均换为27B，F选择变化也可能改变后续候选对，因此这不是只替换比较器的单模块消融。',
        '主要评价保留REZE分数多重集；同分可遮蔽意图排序变化。秩编码敏感性与逐视频轨迹见详细报告，不能以它替换主指标。'
        '稀疏事实未覆盖的事件仍可能不可判断；合法引用并不等于独立人工确认的事实。',
        '', '## 可审计文件','',f'- 总目录：`{ROOT}`。',
        f'- 27B逐视频评价、原始输出及引用：`{sparse}`。',
        '- `comparison.json`：分组指标和分开账本；`scope.json`：预先固定清单；`protocol.md`：流程与停止条件。',
        '- 未推送远程；未修改旧七场预测与失败记录。','']
    report='\n'.join(lines)
    with (ROOT/'results.md').open('x') as f:f.write(report)
    for docs in (Path('/home/linyifei/MERIT/docs'),Path('/home/linyifei/MERIT-based-method/docs')):
        with (docs/'revalue_svhighlights_expand14_27b_comparison_2026-11-09.md').open('x') as f:f.write(report)
    write(ROOT/'complete.json',dict(at=now(),comparison_sha256=sha(ROOT/'comparison.json'),
        baseline_complete_sha256=sha(ROOT/'baseline_artifacts/complete.json'),
        sparse_complete_sha256=sha(sparse/'complete.json'),full_video_denominator=14,
        owned_model_processes_remaining=0,accounting=account),new=True)
    write(ROOT/'status.json',dict(at=now(),status='complete',comparison_sha256=sha(ROOT/'comparison.json')))
    print('Fourteen-video 27B comparison complete',flush=True)


if __name__=='__main__':main()
