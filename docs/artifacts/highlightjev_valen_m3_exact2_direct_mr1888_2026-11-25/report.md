# Mr.HiSum 两秒 Direct 等名额提名与 M3 复评

评测范围为原片可用的 1,888 个 Mr.HiSum 测试视频，另有 112 个缺原片。M2 每条最多提名 12 个两秒窗。前 9 个按整体 Direct 分挑选，保留原不确定性、音频起点和时间覆盖的辅助规则。实际共提名 22656 个窗，有 0 条视频不足 12 窗。合并后的候选沿用同一独立复评、双视图门槛和事件写回规则。下表仅比较该次运行的三条曲线。原开发 20 条随新提名重新评价，历史预测单独用于验证实现。

| 方法 | Mr mAP50 | Mr mAP15 | Mr 摘要 F1 |
| --- | ---: | ---: | ---: |
| Direct | 61.981 | 29.480 | 56.553 |
| Independent | 62.164 | 29.772 | 56.598 |
| EvidenceTargeted | 62.125 | 29.802 | 56.413 |

## 升降分与保留

每个百分比以表中对应的事件或原生两秒窗总数为分母。前后分数直接在写回和截断之后比较。同一事件内有窗上调也有窗下调时，单列为混合。全片窗包括候选事件以外的原窗。

| 数据集 | 分数变化 | 单位 | 总数 | 上调 | 下调 | 不变 | 混合 |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |
| mrhisum | Independent-Direct | events | 11315 | 2746 (24.27%) | 3122 (27.59%) | 5447 (48.14%) | 0 (0.00%) |
| mrhisum | Independent-Direct | candidate_windows | 25504 | 8149 (31.95%) | 7116 (27.90%) | 10239 (40.15%) | — |
| mrhisum | Independent-Direct | windows | 192007 | 8149 (4.24%) | 7116 (3.71%) | 176742 (92.05%) | — |
| mrhisum | EvidenceTargeted-Independent | events | 11315 | 3641 (32.18%) | 621 (5.49%) | 7053 (62.33%) | 0 (0.00%) |
| mrhisum | EvidenceTargeted-Independent | candidate_windows | 25504 | 10115 (39.66%) | 1879 (7.37%) | 13510 (52.97%) | — |
| mrhisum | EvidenceTargeted-Independent | windows | 192007 | 10115 (5.27%) | 1879 (0.98%) | 180013 (93.75%) | — |
| mrhisum | EvidenceTargeted-Direct | events | 11315 | 3241 (28.64%) | 1023 (9.04%) | 7051 (62.32%) | 0 (0.00%) |
| mrhisum | EvidenceTargeted-Direct | candidate_windows | 25504 | 9344 (36.64%) | 1946 (7.63%) | 14214 (55.73%) | — |
| mrhisum | EvidenceTargeted-Direct | windows | 192007 | 9344 (4.87%) | 1946 (1.01%) | 180717 (94.12%) | — |

## 配对结果

按源视频配对重采样 10,000 次，差值与 95% 区间以百分点计。

| 数据集 | 对照 | 指标 | 差值 | 95% 区间 |
| --- | --- | --- | ---: | --- |
| mrhisum | Independent-Direct | mAP50 | +0.184 | [+0.027, +0.340] |
| mrhisum | Independent-Direct | mAP15 | +0.292 | [-0.036, +0.619] |
| mrhisum | Independent-Direct | F1 | +0.046 | [-0.178, +0.266] |
| mrhisum | EvidenceTargeted-Independent | mAP50 | -0.039 | [-0.193, +0.113] |
| mrhisum | EvidenceTargeted-Independent | mAP15 | +0.030 | [-0.274, +0.333] |
| mrhisum | EvidenceTargeted-Independent | F1 | -0.185 | [-0.391, +0.025] |
| mrhisum | EvidenceTargeted-Direct | mAP50 | +0.145 | [+0.023, +0.265] |
| mrhisum | EvidenceTargeted-Direct | mAP15 | +0.321 | [+0.047, +0.610] |
| mrhisum | EvidenceTargeted-Direct | F1 | -0.140 | [-0.347, +0.060] |

## 决策分母与回退

未触发以及缺少不同视图时沿用原独立复评。触发后证据不足或方向不一致时沿用相应事件的 Direct。Mr.HiSum 对通过门槛的事件整体写回。

- mrhisum 共 11315 个事件，4266 个满足触发及双视图输入要求，2662 个通过双视图方向门槛。最终采纳 2662 个，其中上调 2633 个、下调 29 个。占已触发可复评事件的 62.40%，占所有事件的 23.53%。

  事件判定为 accepted_negative 29，accepted_positive 2633，direction_unconfirmed 1561，insufficient_evidence 43，keep_old_independent 7049。

上游技术失败 0 条，保留在指标分母。各阶段的开发子集、剩余样本以及分层升降分数量均保存在结构化结果中。
- mrhisum 去除原 20 条后，仍有 0 条来自原开发样本的 0 个源视频。

[逐案例指标](per_case.csv) · 逐事件判断（本地资料 `$MERIT_ROOT/docs/artifacts/highlightjev_valen_m3_exact2_direct_mr1888_2026-11-25/event_decisions.csv`） · [完整结果](results.json)


[Direct 提名的历史规则核对](direct_nomination_preflight.json)
