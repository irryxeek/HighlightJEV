# HighlightJEV 免训练跨信号融合

2026-12-01

QV 上，保留 Valen Direct 作为主分，在全片两秒网格叠加冻结 CLIP 的 query 相似度，VeryGood mAP 从 42.238 升到 42.979。排除试跑和此前试点的源视频后，896 条查询上仍提升 0.621 个百分点。Mr.HiSum 上，原生声学和视觉突变在 mAP15 上有正向点估计，200 条的区间仍跨 0。

## 设计和输入

- 使用上一轮封存的 QV200 和 Mr.HiSum200，每库 200 个不同源视频。先封存融合方法和预测曲线，再运行评估。新增 Valen 前向、训练样本、拟合参数和 GPU 用时均为零。
- QV 沿用归档的三秒 Valen 初分和固定三格事件分，在官方两秒网格上计算。微观线索来自原视频每两秒一张中心帧，复用冻结 CLIP ViT-B/32 的帧向量和原始 query 向量。新增一个通用提示的 CPU 文本向量，提示为 `a clear and visually striking scene from a video`。相减系数固定为 1，两项均为同一编码器的余弦相似度。若要解释为严格 PMI，需要另行定义和校准对数概率。 [OpenAI CLIP 官方代码](https://github.com/openai/CLIP)
- 全片融合公式为 `clip(Direct + 0.25 × std(Direct) × z(线索), 0, 1)`。Direct 归一化到 0–1。线索在每条视频内标准化并截到 ±3 个标准差。0.25 是评估前固定的系数。
- 事件内对照固定 QV 旧 M3 事件、证据门槛和事件分。只调整完全落在事件内的两秒窗。换分组保留原有分数集合。残差组按 CLIP 排名给出有符号偏移，并通过有界投影保持事件内平均分。偏移幅度取旧 M3 与 Direct 的平均绝对差。高斯组以 Direct 峰值为中心，标准差两秒。切镜组在旧 M3 写回上做屏蔽，并用相同的六秒范围上限做对照。
- Mr.HiSum 保留已有两秒 Direct 和独立复评曲线。声学分支在原音频上提取 RMS 起音和谱通量。视觉分支在缓存画面上以约 1 fps 计算相邻帧 HSV 特征差和对全片平均特征的偏离。两个分支各自标准化，融合组等权平均。数据集 mAP 使用既有五秒聚合和官方评估实现。 [Mr.HiSum 论文](https://proceedings.neurips.cc/paper_files/paper/2023/file/7f880e3a325b06e3601af1384a653038-Paper-Datasets_and_Benchmarks.pdf)

## QV200

| 方法 | VeryGood mAP | Hit@1 | 事件内配对正确率 |
|---|---:|---:|---:|
| Direct | 42.329 | 63.00 | 64.60% |
| 旧 M3 | 41.237 | 64.00 | 64.60% |
| 单独 CLIP | 38.183 | 60.00 | 63.60% |
| 单独 CLIP 通用提示差分 | 39.304 | 63.00 | 64.48% |
| 旧 M3，事件内按 CLIP 换分 | 40.727 | 63.50 | 63.60% |
| 旧 M3，事件内加 CLIP 残差 | 38.708 | 67.50 | 65.46% |
| 旧 M3，事件内加 CLIP 差分残差 | 38.734 | 71.00 | 65.66% |
| 旧 M3，事件内加高斯残差 | 39.619 | 63.00 | 62.48% |
| 旧 M3，只保留峰值附近六秒内的写回 | 40.061 | 64.00 | 61.77% |
| 旧 M3，六秒上限加切镜屏蔽 | 40.047 | 66.00 | 63.13% |
| **全片 Direct + CLIP** | **43.477** | **68.00** | — |
| **全片 Direct + CLIP 通用提示差分** | **43.582** | **68.50** | — |

事件内正确率在 957 个原门槛通过的事件中计算。187 个源视频提供了 1,695 对人工 VeryGood 票数不同的窗。平分记作半对。CLIP 差分残差让这部分排序改善 1.06 个百分点，整体 mAP 比旧 M3 低 2.503。保留事件平均分仍会改变窗在全片中的相对位置。

切镜屏蔽额外撤回了 383 个事件中共 507 个窗的旧偏移。相比只有六秒上限，mAP 差为 −0.014 pp，95% 配对区间为 [−0.489, +0.452]。Hit@1 提高 2.00 pp。这一组保留原事件画面，只检验写回范围。

全片融合把 query 线索加到所有两秒窗。锯竹子样本 `qv_228` 的首位从 120–122 秒的 0 票变成 100–102 秒的 1 票。两种全片融合都改对了首位。SUV 后座对话 `qv_9820` 的首位则从 130–132 秒的 1 票移到 126–128 秒的 0 票。

## QV 全验证集和源视频留出

QV200 后原样冻结两个全片融合公式，同时回放官方验证集全部 1,550 条。额外报告 896 条源视频留出查询。该组排除了 QV200 的 200 个源视频及两个原开发源视频，剩余 272 个源视频。区间按源视频配对自助抽样，10,000 次。

| 评估范围 | 方法 | VeryGood mAP | 相对 Direct 的 mAP 增量与 95% 区间 | Hit@1 |
|---|---|---:|---:|---:|
| 全部 1,550 | Direct | 42.238 | — | 65.871 |
| 全部 1,550 | **Direct + CLIP** | **42.979** | **+0.742 [+0.569, +0.915]** | **68.194** |
| 全部 1,550 | Direct + CLIP 差分 | 42.961 | +0.723 [+0.547, +0.900] | 67.871 |
| 留出 896 | Direct | 42.305 | — | 65.513 |
| 留出 896 | **Direct + CLIP** | **42.926** | **+0.621 [+0.398, +0.857]** | **67.969** |
| 留出 896 | Direct + CLIP 差分 | 42.876 | +0.571 [+0.345, +0.806] | 67.411 |

通用提示相减提高了 CLIP 单独使用时的 mAP。全量从 36.501 升到 37.148。与 Direct 融合后，相减相对原始 CLIP 融合的 mAP 增量为 −0.019 pp，区间 [−0.125, +0.089]。因此以原始相似度做最简的全片融合对照。

## Mr.HiSum200

| 方法 | mAP50 | mAP15 | 摘要 F1 |
|---|---:|---:|---:|
| Direct | 61.631 | 29.403 | 56.911 |
| 旧独立复评 | 61.656 | 29.556 | 56.649 |
| Direct + 声学突变 | 61.798 | **30.005** | 56.689 |
| Direct + 视觉突变 | 61.614 | 29.817 | 57.207 |
| Direct + 视听突变 | 61.774 | 29.906 | **57.275** |
| 旧独立复评 + 视听突变 | 61.707 | 29.797 | 56.926 |

声学突变的 mAP15 增量是 +0.602 pp，95% 区间 [−0.168, +1.388]。视听合用的 mAP15 增量是 +0.503 pp，区间 [−0.069, +1.104]。有有效声学特征的 196 条中，声学组 mAP15 增量为 +0.614 pp，区间 [−0.152, +1.395]。视听增量暂按探索性结果处理。

199 条有视觉特征，其中 4 条末尾复用同一两秒窗中的最后一张真实帧。1 条末尾录像帧无法对齐，特征组沿用旧分，仍纳入 200 条分母。另有 3 条没有可用声学信号，声学组沿用 Direct。QV 的 CLIP 缓存有 3 个试跑尾窗按原流程使用末帧。

## 本轮验证范围

本轮结果支持将原 query 相似度作为 QV 的全片辅助分。固定旧事件后再锐化分数，仍需更可靠的事件内线索。切镜实验检验的是旧分的写回范围。切镜后重新选事件及复评分属于后续实验。

Mr.HiSum 的首轮信号是纯声学和视觉突变。冻结 CLAP、原子查询、SigLIP2 和白盒注意力曲线暂无结果。Valen 当前档位分来自独立决策头，已有共享状态一次编码多个问题。本地全注意力路径返回注意力输出向量，权重项为空。如果验证注意力定位，需要在一次前向中按时间戳聚合可见视觉 token，并与现有决策头和独立标签做配对。

## 复跑与结果

```bash
cd $MERIT_ROOT
export CUDA_VISIBLE_DEVICES=
export PYTHONPATH=$MERIT_ROOT/src
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
HIGHLIGHTJEV_CPU_PYTHON=$DATA_PARENT/longvt-repro/env/inference/bin/python
"$HIGHLIGHTJEV_CPU_PYTHON" diagnostics/trainingfree_micro_features.py --workers 5 \
  --reuse-media $HIGHLIGHTJEV_ROOT/trainingfree_micro_qv200_mr200_20261201_v1
"$HIGHLIGHTJEV_CPU_PYTHON" diagnostics/trainingfree_micro_replay.py freeze
"$HIGHLIGHTJEV_CPU_PYTHON" diagnostics/trainingfree_micro_replay.py evaluate
"$HIGHLIGHTJEV_CPU_PYTHON" diagnostics/trainingfree_qv_transfer.py freeze
"$HIGHLIGHTJEV_CPU_PYTHON" diagnostics/trainingfree_qv_transfer.py evaluate
```

各组逐视频分数和配对统计见 两库试跑指标（研究存档 `$MERIT_ROOT/docs/artifacts/highlightjev_trainingfree_micro_2026-12-01/results.json`）、QV 全量和留出集指标（研究存档 `$MERIT_ROOT/docs/artifacts/highlightjev_trainingfree_micro_2026-12-01/qv_transfer_results.json`）。
