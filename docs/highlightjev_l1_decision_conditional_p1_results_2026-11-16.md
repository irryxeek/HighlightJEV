# HighlightJEV L1 条件 QA：六窗口功能小测

版本：`L1_DECISION_CONDITIONAL_P1_20261116_V1`。

固定 QV / Mr.HiSum 各一视频、三个窗口；复用原像素、PTS、模型和官方 Cached。范围不支持完整 mAP/F1。

技术完成：False；完整诊断窗口 6/6。
存在性状态：{'unresolved': 15, 'no': 2, 'yes': 13}。跳过维度 2/30。
被跳过维度中，补充诊断评分未知 1，原始期望≥3 为 0。
上述统计衡量模型判断间的一致性，尚无独立人工标签，不能当作漏检率或准确率。

| 数据集 / 窗口 | 存在性明确否 | 条件融合 | 完整 score 平均 | query 状态 |
|---|---:|---:|---:|---|
| qv_5926 [30.0, 32.0] | 0 | 未知 | 0.7661 | unresolved |
| qv_5926 [74.0, 76.0] | 0 | 未知 | 0.4750 | unresolved |
| qv_5926 [120.0, 122.0] | 2 | 未知 | 0.4435 | unresolved |
| mrhisum_video_6643 [42.0, 44.0] | 0 | 2.0232 | 2.0232 | not_applicable |
| mrhisum_video_6643 [108.0, 110.0] | 0 | 2.2533 | 2.2533 | not_applicable |
| mrhisum_video_6643 [174.0, 176.0] | 0 | 2.5670 | 2.5670 | not_applicable |

## 调用与批处理

总尝试 165/216，成功 165；阶段分账：`{'conditional_initial': 48, 'conditional_followup': 56, 'shadow_audit': 4, 'batch_validation': 57}`。
逻辑输入 token 2,787,621；GPU 生命周期 48.068 秒；一次 worker，零重试。
实际测试成本包含条件调用、影子审计和批处理复核；不得把计划中跳过的题数报成整个测试已节省的成本。

- qv_5926：batch 通过=False，概率最大差=0.01986641，分数最大差=0.01966497，状态翻转=0。

## 保留的失败

ValueError('Batch equivalence gate failed; preserve all prior outputs, no retry')

## 产物与复核

原运行目录：`$HIGHLIGHTJEV_ROOT/runs/l1_decision_conditional_p1_20261116_v1`。
保留冻结提示、原始概率、逐题账本、条件分支输出、全部影子题、串行与 batch 差异、源码快照及 CPU 审查。未运行 L2/L3、TG 或多模态补证。
