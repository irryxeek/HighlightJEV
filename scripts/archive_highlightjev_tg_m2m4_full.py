"""Publish the completed/partial CPU report and lossless small run records locally."""

import argparse
import json
import shutil
import tarfile
from pathlib import Path

from highlightjev.campaign import read
from highlightjev.contracts import file_digest, write_json


def archive(root, project):
    receipt, results = read(root / 'complete.json'), read(root / 'results.json')
    if receipt['results_sha256'] != file_digest(root / 'results.json'):
        raise ValueError('Final evaluation receipt mismatch')
    exits = read(root / 'all_workers_exited.json')
    if any(Path(f"/proc/{x['worker_pid']}").exists() for x in exits['exits'].values()):
        raise ValueError('Cannot archive active model workers')
    artifacts = project / 'docs/artifacts/highlightjev_tg_m2m4_full_qv_2026-11-14'
    artifacts.mkdir(parents=True, exist_ok=False)
    names = ('scope.json', 'cpu_contracts.json', 'cpu_review.json', 'preflight.json', 'preparation.json',
        'prediction_freeze.json', 'results.json', 'per_case.csv', 'complete.json', 'status.json',
        'all_workers_exited.json', 'PROTOCOL.md', 'REPORT.md')
    for name in names:
        shutil.copy2(root / name, artifacts / name)
    members = {str(p.relative_to(root)): file_digest(p) for p in sorted(root.rglob('*'))
        if p.is_file() and '__pycache__' not in p.parts and p.suffix != '.npy'}
    archive_path = artifacts / 'complete_run_records.tar.gz'
    with tarfile.open(archive_path, 'w:gz') as tar:
        for name in members:
            tar.add(root / name, arcname=name, recursive=False)
    import hashlib

    with tarfile.open(archive_path, 'r:gz') as tar:
        if set(tar.getnames()) != set(members):
            raise ValueError('Archive member list differs')
        for member in tar.getmembers():
            if hashlib.sha256(tar.extractfile(member).read()).hexdigest() != members[member.name]:
                raise ValueError('Archive content differs from frozen source')
    write_json(artifacts / 'manifest.json', {'run': str(root), 'members': members,
        'archive_sha256': file_digest(archive_path), 'archive_bytes': archive_path.stat().st_size,
        'all_members_verified': True, 'new_inference_during_archival': 0,
        'excluded': ['Model weights', 'Source videos', 'Temporary derived pixel tensors', 'Python bytecode']})
    labels = {'TG_single': '单query TG（不加五维）', 'TG5_M2M4_max': 'M2/M4五维TG max',
        'TG5_M2M4_mean': 'M2/M4五维TG 平均融合'}
    lines = ['# M2/M4 五维 TG：QVHighlights 全量结果', '',
        f"完成 **{results['completed']}/1550**，复用旧20条，新增完成{results['new_completed']}/1530。"
        '已完成预测重跑0；max和mean使用同一份五维输出，融合与评价均在CPU执行。', '']
    for section, title in [('summary', '全量1550'), ('old20', '原20条'), ('new1530', '新增1530条')]:
        lines += [f'## {title}', '', '| 方法 | HD VeryGood mAP (%) | Hit@1 (%) |', '|---|---:|---:|']
        for arm, m in results[section]['metrics'].items():
            lines.append(f"| {labels[arm]} | {m['VeryGood_mAP']:.4f} | {m['VeryGood_Hit1']:.4f} |")
        lines.append('')
    lines += ['## 配对差异', '', '完整1,550分母；源视频聚类bootstrap，10,000次，seed42。', '',
        '| 比较 | 指标 | 差值（pp） | 95%区间（pp） | 改善／下降／持平 |', '|---|---|---:|---|---|']
    for name, comparisons in results['summary']['paired'].items():
        for metric, p in comparisons.items():
            lower, upper = p['bootstrap_95ci_pp']
            lines.append(f"| {name} | {metric} | {p['mean_pp']:+.4f} | [{lower:+.4f}, {upper:+.4f}] | "
                f"{p['improved']}/{p['worse']}/{p['unchanged']} |")
    attempts = sum(c['counts'].get('started', 0) for c in results['new_costs'])
    successes = sum(c['counts'].get('complete', 0) for c in results['new_costs'])
    tokens = sum(c['logical_input_tokens'] for c in results['new_costs'])
    lines += ['', '## 固定条件与解释范围', '',
        '完全复用已完成M2/M4提示词、VideoJev-4B BF16官方Cached、2fps/最多512帧、像素和真实PTS。'
        '26条已审计尾段继续使用原输入与名义2秒标注网格；每个新增样本重新核对原像素哈希。', '',
        'max与等权算术平均均发生于原生时间单元，再用原2秒投影；没有重采样、校准、拟合权重、'
        '新阈值或新选片器。没有证据文本生成、音频、回看、L2/L3。这里比较HD，不报告新的区间MR成绩。', '',
        '单query全量与旧20条max/mean逐例指标均须精确复现，失败/未尝试样本单列并在完整分母中记零指标信用。'
        '旧20来自6个源视频；新增1530与旧20可共享源视频，不能视为独立holdout。', '',
        '这是已查看过的QV验证集。五维相对单query改变了问题内容、问题数和融合过程，'
        '不能把差异单独归因于价值概念。TG匹配概率不等于校准后的价值强度；不根据本次结果改规则或选取最优子集。', '',
        '## 技术与成本', '',
        f'- 新增尝试{attempts}/7690，成功{successes}，失败{attempts-successes}；零重试。',
        f'- 逻辑输入token {tokens:,}/188,989,440；自回归输出token 0。',
        f"- worker启动{exits['worker_starts']}/4，累计GPU生命周期{exits['gpu_seconds']:.6f}秒/28,800秒。",
        '- 每worker首个新增样本做fresh5和Cached复问5；其他新增样本只做正式五维查询并核对缓存结构。'
        '未数值复问的样本不记为复问通过，fresh/Cached不声称数值等价。',
        f"- 全部旧文件哈希核验：{receipt['old_files_unchanged']:,}份保持不变。",
        '- 旧M2/M4 QV20成本单列：300次、5,416,035 token、291.842421 GPU秒；不转移旧额度。', '',
        '## 产物', '',
        f'- 运行目录：`{root}`。',
        '- [完整结果与逐例指标](artifacts/highlightjev_tg_m2m4_full_qv_2026-11-14/results.json)',
        '- [逐例CSV](artifacts/highlightjev_tg_m2m4_full_qv_2026-11-14/per_case.csv)',
        '- [全部运行记录归档](artifacts/highlightjev_tg_m2m4_full_qv_2026-11-14/complete_run_records.tar.gz)',
        '- [冻结执行协议](highlightjev_tg_m2m4_full_qv_protocol_2026-11-14.md)', '',
        f"结果SHA256：`{receipt['results_sha256']}`。", '',
        '本轮未推送，未补跑Mr.HiSum或其他数据集。']
    report = project / 'docs/highlightjev_tg_m2m4_full_qv_results_2026-11-14.md'
    if report.exists():
        raise FileExistsError('Refuse to overwrite a previously published report')
    report.write_text('\n'.join(lines) + '\n')
    (artifacts / 'README.md').write_text('# QV全量M2/M4 TG运行记录\n\n'
        'max与平均融合共用一份五维输出；完整归档保留输入契约、原始概率、请求账本、缓存检查、源码和评价。\n\n'
        f'运行目录：`{root}`。归档共{len(members):,}份文件，逐项哈希核验通过。未包含视频、权重或像素临时数组。\n')
    print(json.dumps({'report': str(report), 'artifacts': str(artifacts), 'members': len(members),
        'archive_bytes': archive_path.stat().st_size}, ensure_ascii=False))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--project', type=Path, required=True)
    args = parser.parse_args()
    archive(args.root, args.project)
