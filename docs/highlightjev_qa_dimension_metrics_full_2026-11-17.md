# 原五维 QA：全量逐维指标

2026-11-17。仅使用已保存预测做 CPU 评价；新增模型/API 调用、实验 token、GPU 分配和 GPU 时间均为 0。

## 范围与方法

- **QVHighlights：完整验证集 1,550 条查询**，包括已完成尾部修复的 26 条；不是官方隐藏 test。
- **Mr.HiSum：全部可用测试视频 1,888 条**，官方 2,000 条中尚缺 112 条；不宣称完整官方 2,000 条成绩。
- 原五维 QA 是 VideoJev-4B 官方 Cached、3 秒窗口、0–5 加 U 版本，未加入上下文权重。与新 0–4 条件式 QA 的 noul/充分性门控不同。
- 每维单独使用其原始分数构造完整时间轴，再进行原评价。这里测的是该维作为高光评分依据的效果，不是该价值类别的分类准确率。所有维度保留全部样本与未知输出。

## 指标（%）

| 维度／方法 | QV VeryGood mAP | QV Hit@1 | Mr mAP50 | Mr mAP15 | Mr 摘要 F1 |
|---|---:|---:|---:|---:|---:|
| 结果 / outcome | 40.5127 | 58.0000 | 60.1003 | 28.1386 | 55.0045 |
| 信息 / information | 41.7878 | 66.9032 | 60.2652 | 27.2690 | 55.2121 |
| 情绪 / affect | 40.4475 | 59.7419 | 58.9090 | 27.6205 | 53.8637 |
| 动作 / kinetic | 43.3386 | 69.3548 | 60.6241 | 28.8624 | 53.5432 |
| 感官 / sensory | 38.6709 | 52.0645 | 59.6073 | 28.5047 | 54.7077 |
| 原五维 QA max | 43.3941 | 69.0968 | 60.1635 | 28.8576 | 55.5586 |
| 单 query TG（对照） | 45.9020 | 75.9355 | 60.9408 | 28.7267 | 38.5816 |

## 主要观察

1. **QV 的最佳单维仍是动作**：mAP 43.3386，原 max 为 43.3941，融合仅高 0.0556 个百分点；动作的 Hit@1 则略高。两者都低于单 query TG 的 mAP 45.9020。
2. **Mr.HiSum 的最佳单维 HD 指标变为动作**：mAP50 60.6241，高于 max 0.4606 个百分点，但低于单 query TG 0.3167 个百分点。动作与 max 的 mAP15 仅差 0.0048 个百分点，保留两位小数时都显示 28.86。
3. **小样本结论不能直接推广**：此前 Mr.HiSum20 的结果维度 mAP50 为 69.9316、三个指标均单维最优；在全部 1,888 条中，结果维度 mAP50 降至 60.1003，已不是单维最优。此处完整保留原 20 条，没有更换子集。
4. **摘要 F1 与 HD 分开解释**：Mr 的 max 融合 F1 为 55.5586，高于各单维；单维中信息的 F1 最高。摘要还受 KTS 和 15% 预算选片器影响，不能将 QA 对 TG 的 F1 优势全部解释为价值理解更好。此前同集常数评分对照 F1 为 56.6126；参见[既有 TG/QA 汇总及选片器诊断](highlightjev_tg_qa_experiment_summary_2026-11-13.md)。

以上为完整既有结果的描述性对照，未计算新显著性检验，不能把事后最优维度视为已验证的泛化策略，也未据此修改提示词或融合规则。

## 单维未知情况

未知率按原 3 秒窗口的实际持续时间加权。U/None 保持未知，导出沿用原 -1 哨兵，未剔除未知窗口或全未知样本。

| 维度 | QV 未知窗口／总窗口 | QV 未知时间% | Mr 未知窗口／总窗口 | Mr 未知时间% |
|---|---:|---:|---:|---:|
| 结果 / outcome | 6,526/77,309 | 8.44 | 633/128,324 | 0.49 |
| 信息 / information | 25,671/77,309 | 33.21 | 409/128,324 | 0.28 |
| 情绪 / affect | 17,470/77,309 | 22.60 | 2,097/128,324 | 1.60 |
| 动作 / kinetic | 38,246/77,309 | 49.47 | 7,765/128,324 | 5.78 |
| 感官 / sensory | 35,419/77,309 | 45.81 | 1,771/128,324 | 1.20 |

## 评价与一致性核验

- QV 沿用原 2 秒网格、VeryGood 正例定义及三标注者评价；Mr 沿用 1 秒导出、官方 5 秒 HD 聚合，以及原 KTS/15% 背包摘要选择。
- 26 条 QV 修复样本依照原实际视频支持范围导出，只恢复标注网格的末格边界；未编造不存在的帧或改变末格分数。
- 原七选项概率重新解析后与保存分数一致；3,438 条原 max 曲线均逐点精确复现，26 条修复后的标注网格曲线也完全一致。
- 所有单维曲线及完整清单先冻结，再读取标签值；没有根据 GT 或已有分数选维度、样本或调整阈值。
- 3,438 条原 QA max 与单 query TG 的逐例指标均与既有全量结果一致，误差小于 1e-8；此前 QV20/Mr.HiSum20 的全部单维指标也精确复现。
- 17,247 个受保护源文件的前后 SHA256 一致；CPU 耗时约 187.7 秒，CUDA 未初始化，无新增推理或 GPU 消耗。

## 产物与复现

- [完整结果、未知率与逐样本指标](artifacts/highlightjev_qa_dimension_metrics_full_2026-11-17/v1/results.json)
- [逐样本指标 CSV](artifacts/highlightjev_qa_dimension_metrics_full_2026-11-17/v1/per_case_metrics.csv)
- [固定范围与协议](artifacts/highlightjev_qa_dimension_metrics_full_2026-11-17/v1/protocol.json)
- [CPU 评价脚本](artifacts/highlightjev_qa_dimension_metrics_full_2026-11-17/v1/evaluate.py)
- [一致性与零新增调用收据](artifacts/highlightjev_qa_dimension_metrics_full_2026-11-17/v1/verification_receipt.json)
- [源文件哈希](artifacts/highlightjev_qa_dimension_metrics_full_2026-11-17/v1/source_hashes_before.json)
- [已有 QV20/Mr.HiSum20 单维报告](highlightjev_qa_dimension_metrics_qv20_mr20_2026-11-17.md)

脚本只读既有实验产物并向独立输出目录写入评价结果。保护已完成结果，原目录中不直接重复执行；复核时使用新的输出目录。

```bash
CUDA_VISIBLE_DEVICES='' PYTHONPATH=src OMP_NUM_THREADS=2 OPENBLAS_NUM_THREADS=2 \
  $SHARED_DATA_ROOT/longvt-repro/env/inference/bin/python \
  docs/artifacts/highlightjev_qa_dimension_metrics_full_2026-11-17/v1/evaluate.py
```
