# Valen 直接高光评分：QVHighlights / Mr.HiSum 全量结果

状态：complete；完成 3438/3438，包括复用已有完成结果 780 条（包含最初40条）。

## 范围与方法

QVHighlights val 1550 条 query；Mr.HiSum 为官方 test2000 中现有 1888 条可用视频，缺失112条单列，不能称2000条完整结果。固定清单，不按预测或标签选样。QV26条尾部沿用已审计真实时长与原评价网格。

Valen-Decision-1.5-4B 原生 shared_state/type=score：全片2fps、最多512帧、视觉8192/context16384，每3秒窗口直接打整体高光0–5分，三窗口一组，六档概率期望，无U、无五维融合、无生成理由。QV绑定原query；Mr不构造内容query。不是校准的二分类高光概率。

## 全量可用集指标（%）

| 方法 | QV mAP | QV Hit@1 | Mr mAP50 | Mr mAP15 | Mr F1 |
|---|---:|---:|---:|---:|---:|
| Valen_highlight | 42.2376 | 65.8710 | 61.6784 | 29.9336 | 55.8319 |
| QA5_max | 43.3941 | 69.0968 | 60.1635 | 28.8576 | 55.5586 |
| QA5_mean | 41.2627 | 59.6129 | 60.6958 | 28.7540 | 55.4341 |
| QA5_context_weighted | 41.2609 | 59.8710 | 60.9555 | 28.9524 | 55.5312 |
| TG_single | 45.9020 | 75.9355 | 60.9408 | 28.7267 | 38.5816 |

## 配对差异与外推边界

Valen − 旧对照；按源视频聚类 bootstrap10000次，seed42，报告95%区间。
- qv / QA5_max / VeryGood_mAP: -1.1566 pp，[-1.6989, -0.6108]。
- qv / QA5_max / VeryGood_Hit1: -3.2258 pp，[-5.6508, -0.8296]。
- qv / TG_single / VeryGood_mAP: -3.6644 pp，[-4.3054, -3.0196]。
- qv / TG_single / VeryGood_Hit1: -10.0645 pp，[-12.6788, -7.4712]。
- mrhisum / QA5_max / mAP50: +1.5149 pp，[+0.9464, +2.0848]。
- mrhisum / QA5_max / mAP15: +1.0760 pp，[+0.3114, +1.8503]。
- mrhisum / QA5_max / F1: +0.2733 pp，[-0.2739, +0.8264]。
- mrhisum / TG_single / mAP50: +0.7377 pp，[-0.0242, +1.5095]。
- mrhisum / TG_single / mAP15: +1.2069 pp，[+0.2722, +2.1625]。
- mrhisum / TG_single / F1: +17.2502 pp，[+16.1719, +18.2844]。

## 旧20与新增部分分开报告

| 数据集/部分 | Valen指标 |
|---|---|
| qv/old20 | VeryGood_mAP=44.2900；VeryGood_Hit1=75.0000 |
| qv/new | VeryGood_mAP=42.2107；VeryGood_Hit1=65.7516 |
| mrhisum/old20 | mAP50=67.1647；mAP15=26.3589；F1=61.2200 |
| mrhisum/new | mAP50=61.6197；mAP15=29.9719；F1=55.7742 |

## 调度续跑与批次对照

续跑前已完成 12577 次全量forward；本段与此前合计 68896 次，累计 96641.385 GPU秒。批次诊断独立记账，不计入全量样本或偷偷重置原全量预算。具体采用的批次与一致性结论见continuation.json。

## 成本与核验

新增 56319 次 forward，56319 成功；166329 个 score readout；逻辑输入 578,182,734 token；生成token0、重试0。
GPU生命周期累计 79964.123 秒（22.212 GPUh），worker 4 个。旧780次forward成本单列，没有重跑或转移旧预算。

原始六档响应全部保存，CPU重放验证导出；模型worker退出后冻结预测再读GT。旧结果与账本哈希不变。技术失败和未执行样本保留在1550/1888完整分母，指标记零信用，不能冒充模型预测。新运行的临时base.pt仅在结果校验后释放；原视频、帧/PTS、输入与源码哈希、编译契约均保留。

## 解释限制

旧20已参与开发；新增部分也已有其他模型实验，不能称独立未见测试。Valen与VideoJev的权重、原生头、空间分辨率、U支持和问题执行方式不同；跨模型差异不是单一机制消融。当前没有Valen五维全量结果。Mr摘要F1还受分值分布与固定KTS/15%背包选片器影响。

运行根目录：`$HIGHLIGHTJEV_LEGACY_ROOT/runs/valen_highlight_full_qv1550_mr1888_20261117_batchcheck_v2`。完整逐样本数据、配对区间与失败清单见 `results.json` / `case_metrics.csv`。
