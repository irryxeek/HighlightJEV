# HighlightJEV 组会进展

2026 年 11 月 17 日至 11 月 26 日。11 月 17 日已在上次组会出现的五维 QA、TG 和事件排序读数用作本期起点。

本期把实验重点收敛到 **Valen 整体高光初评加候选事件独立复评**。在 SVHighlights 已完成的 201 场可评比赛上，HL-mAP 从 16.15 提到 17.39，Hit@1 从 33.33% 提到 38.81%。Mr.HiSum 在 1,888 条原片可用的测试视频上提高 0.184 个百分点。QV 有可复现的查询匹配重排收益，事件复评能否进一步提升仍待验证。组会上可讨论通用高光和查询条件高光是否共用复评规则，以及下一轮怎样拆开赛事上的观察范围和写回范围。

## 1. 建立 Valen 基线，拆解原完整流程

- **11 月 17–18 日。** 建立 Valen-Decision-1.5-4B 的整体高光 Direct 基线，覆盖 QV 验证集 1,550 条查询和 Mr.HiSum 测试集中 1,888 条可用视频。早期基线为 3 秒窗、0–5 档，QV VeryGood mAP 为 42.24，单 query TG 为 45.90。Mr.HiSum 的 mAP50 为 61.68，摘要 F1 为 55.83，同口径单 query TG 为 60.94 和 38.58。后续事件实验改用 2 秒窗、0–4 档，并在各自实验内固定 Direct 对照。两库各 20 条打通候选提名、事件复评、按需补证、边界核验和集锦输出，共有 29 条产生实际集锦。40 条开发样本中，合法候选组合都未达到 30 秒上限。[全量 Direct 基线](archive/reports/2026-11/highlightjev-valen/highlightjev_valen_highlight_full_results_2026-11-17.md) · [流程与集锦](archive/reports/2026-11/highlightjev-valen/highlightjev_valen_flow_results_2026-11-18.md)
- **11 月 18–20 日。** 在 QV 和 Mr.HiSum 各 100 条上拆解两秒流程。QV mAP 从 46.233 经独立复评到 46.854，加入双向比较后到 46.938。Mr.HiSum mAP50 对应为 62.468、62.942 和 63.005。独立复评占 M3 净提升点估计的约 88%，两库的独立复评差值区间在这批样本上均跨 0。M4 补证和 M5 边界核验很少改变检测曲线。固定名额下，QV 强制五维提名的覆盖为 46.80%，允许用 Direct 补位后回升到 57.97%，与 Direct 等名额的 58.26% 接近。五维辅助复核和情绪单维试验没有建立稳定增益，QV 新源情绪对照只增加 0.032 个百分点。[阶段拆解](highlightjev_valen_stage_overview_qv100_mr100_2026-11-19.md) · [五维辅助复核](archive/reports/2026-11/highlightjev-valen/highlightjev_valen_paired_value_review_qv100_mr100_2026-11-20.md) · [情绪新源验证](archive/reports/2026-11/highlightjev-valen/highlightjev_valen_emotion_replication_results_2026-11-20.md)

## 2. QVHighlights 拆开请求匹配、候选召回和高光排序

在 QV200 的测试 100 条上，把 Direct 高光分乘同窗 query 匹配概率，mAP 从 44.56 到 45.46，Hit@1 从 75% 到 72%，M2 高票窗召回保持 63.07%。固定 Direct 首位，其他位置仍按乘积分排序，mAP 到 45.56，Hit@1 保持 75%。另一批不重叠的测试 100 条上，这条规则使 mAP 从 43.585 到 44.671（+1.086 个百分点，95% 区间 [0.393, 1.686]），Hit@1 保持 73%。叠加旧 M3 的离线复算在 QV200 测试侧下降 0.402 个百分点，验证和测试方向不同。[锁首位对照](archive/reports/2026-11/highlightjev-valen/highlightjev_valen_qv_query_match_pin_top1_results_2026-11-22.md) · [独立 100 条复验](artifacts/highlightjev_qv_pin_replication_2026-11-22/report.md) · [M3 叠加诊断](archive/reports/2026-11/highlightjev-valen/highlightjev_valen_qv_m3_and_candidate_diagnosis_2026-11-23.md)

候选池还有提升空间。在独立 QV100 固定候选数的离线对照中，按全片分数提名，高票窗由 409/699 增为 466/699，但 324 个旧事件失去代表，最终 mAP 尚未验证。全时轴双参照重排也会移动原来的高分峰值，三库各 20 源的开发对照主 mAP 均下降。当前 QV 保留锁首位版本，优先区分候选没进入事件池、模型把片段排错、复评写回改变分差三类问题。[候选调查](archive/reports/2026-11/highlightjev-valen/highlightjev_valen_qv_m3_and_candidate_diagnosis_2026-11-23.md) · [三库回退记录](archive/reports/2026-11/highlightjev-valen/highlightjev_valen_baseline_rollback_2026-11-24.md)

## 3. Mr.HiSum 和 SVHighlights 的事件复评

| 数据集和对照 | 当前结果 | 消融支持的判断 |
| --- | --- | --- |
| Mr.HiSum 1,888 条，Direct 等名额提名 | mAP50 61.981 → 62.164（+0.184 个百分点，95% 区间 [0.027, 0.340]）。mAP15 29.480 → 29.772，摘要 F1 56.553 → 56.598，两项区间跨 0。再加双视图后 mAP50 为 62.125。 | 固定 160 条，换回 Direct 整体评分题下降 0.546 个百分点，减帧下降 0.245，两项区间排除 0。拆开事件下降 0.435，区间跨 0。换提示的点估计最大，三种消融的两两差值仍不确定。 |
| SVHighlights 全部可评的 201 场，新增 117 场并复用 84 场 | HL-mAP 16.15 → 17.39（+1.239 个百分点，95% 配对区间 [0.942, 1.552]）。Hit@1 33.33% → 38.81%。仅看新增 117 场，HL-mAP 16.24 → 17.50（+1.263 个百分点）。 | 拆成三个单元逐个复评下降 1.501，把同一事件偏移只写峰值下降 0.939，六帧减三帧下降 0.649，三项区间均排除 0。换回 Direct 评分题下降 0.094，区间跨 0。 |

Mr.HiSum 的全量版本跳过单独的五维提名评分，12 个名额及两秒初分仍固定。SVHighlights 的事件由三个原生时间单元组成，单元通常持续几十秒，最终才投影到官方两秒网格。两库的完整事件消融同时影响可见邻窗、打分范围和写回粒度。仅写峰值的 CPU 对照单独控制了写回范围。[Mr.HiSum 全量](artifacts/highlightjev_valen_m3_exact2_direct_mr1888_2026-11-25/report.md) · [Mr.HiSum 消融](artifacts/highlightjev_valen_m3_independent_ablation_mr160_2026-11-26/report.md) · [SVHighlights 201 场](artifacts/highlightjev_valen_m3_independent_ablation_svh_full201_2026-11-26/report.md) · [早期扩样 49 场](artifacts/highlightjev_valen_m3_independent_ablation_svh_extend14_2026-11-26/report.md)

在同一批 Mr.HiSum 160 条视频上，固定事件分和改分幅度，只把调整写回种子窗。相对写回整个事件，mAP50 为 62.362 → 62.076（−0.286 个百分点，95% 配对区间 [−0.610, +0.037]），mAP15 为 30.242 → 30.250，摘要 F1 为 55.018 → 55.622（+0.604 个百分点，区间 [+0.089, +1.224]）。摘要 F1 有 8 条上升、2 条下降、150 条持平。[消融报告](artifacts/highlightjev_valen_m3_independent_ablation_mr160_2026-11-26/report.md) · [逐视频指标](artifacts/highlightjev_valen_m3_independent_ablation_mr160_2026-11-26/per_case.csv)

早先用三秒格和六个候选事件跑过一版全量。完整事件复评在 QV 的 mAP 下降 0.868 个百分点，Mr.HiSum mAP50 基本持平、摘要 F1 下降 3.015。随后才恢复原两秒流程，并按实际可用媒体完成了表中的 Mr.HiSum 对照。QV 同一两秒版本仍待全量验证。[三秒版全量](artifacts/highlightjev_valen_m3_native3_full_2026-11-24/report.md)

## 4. 语义分段与后续验证

- **SVHighlights 评测范围。** 正式结果分别报告新增 117 场、排除最早 20 场开发样本的 181 场，以及全部可评的 201 场。另有 69 场的标注比当前官方时间网格多一格，50 场缺本地原片。[执行协议](highlightjev_svhighlights_independent_ablation_full201_protocol_2026-11-26.md) · [正式结果](artifacts/highlightjev_valen_m3_independent_ablation_svh_full201_2026-11-26/report.md)
- **Qwen3.5 语义分段。** 七种运动各一场，语义分段接 Valen 复评的 HL-mAP 为 17.46，固定三格为 18.00，差值为 −0.541 个百分点，描述性配对区间 [−1.971, +0.773]。49 个批次接缝中有 44 个被选为切点，分段同时改变候选和复评覆盖。[七场结果](artifacts/highlightjev_svh_qwen35_semantic_partition7_2026-11-26/report.md) · [分界抽查](artifacts/highlightjev_svh_qwen35_semantic_partition7_2026-11-26/boundary_visual_audit.md)
- **后续待验证。** 在 SVHighlights 上固定事件分和候选，继续核对观测范围与写回范围各自的影响。QV 后续以锁首位及原等名额候选为对照，验证扩充全片候选后是否真正转化为 mAP。Mr.HiSum 保留独立复评作为对照，摘要 F1 单列，避免用 mAP 增量推断成片收益。
