# L1 Decision 条件式 QA：QV20 / Mr.HiSum20 完整时间轴结果

2026-11-16。固定旧 QV20（20 个数据集视频，6 个原始视频源）与 Mr.HiSum20；完整 2 秒网格，保持原像素/PTS。
采用官方串行 Cached；维度 No 时跳过后续充分性与评分。评分为真实 0–4 + U；无新增影子审核、批量等价测试、TG、回看或 L2/L3。

## 指标

| 方法 | QV VeryGood mAP | QV Hit@1 | Mr mAP50 | Mr mAP15 | Mr F1 |
|---|---:|---:|---:|---:|---:|
| TG_single | 51.9767 | 90.00 | 64.6667 | 25.8622 | 36.9142 |
| QA5_original | 44.8192 | 70.00 | 67.2897 | 28.3132 | 56.0103 |
| C_conditional_L1 | 37.3166 | 50.00 | 63.4860 | 27.9598 | 52.0235 |

## 覆盖与成本

- qv：20/20 完成；413/1488 窗口有数值，1075 个未知；跳过 674 次后续问题，整片未知 1 条。
- mrhisum：20/20 完成；1929/1971 窗口有数值，42 个未知；跳过 1756 次后续问题，整片未知 0 条。
- 新增 59245 次尝试、59245 次成功、零重试；复用 P1 的 104 个已完成判断。
- 逻辑输入 token：1,022,023,575（每题包含缓存前缀的逻辑长度，非生成 token）；GPU 生命周期合计 10000.143 秒。

## 解释边界

未知保留为 null，评价导出使用 -1 哨兵；整片未知导致的并列排序成绩不代表有效识别。技术失败按零分保留在完整 20+20 分母。
这是旧开发子集上的方案比较，多个判断/门控同时变化，不是单变量价值收益实验。QV 的配对区间按 6 个原始视频源聚类；统计能力有限。
Mr.HiSum 保留原 KTS/15% 预算选片器及各方法原始分值尺度。旧 QA/TG 的逐条指标必须精确复现。本轮不评价 grounding 或 L2/L3。

## 产物

- 运行目录：`$HIGHLIGHTJEV_ROOT/runs/l1_decision_qv20_mr20_20261116_v1`
- 精确指标、配对区间、逐视频诊断：`$HIGHLIGHTJEV_ROOT/runs/l1_decision_qv20_mr20_20261116_v1/results.json`
- 输入、问题和契约：`$HIGHLIGHTJEV_ROOT/runs/l1_decision_qv20_mr20_20261116_v1/inputs/`；原始调用：`$HIGHLIGHTJEV_ROOT/runs/l1_decision_qv20_mr20_20261116_v1/shard_*/requests.jsonl`；完整输出：`$HIGHLIGHTJEV_ROOT/runs/l1_decision_qv20_mr20_20261116_v1/cases/`。
