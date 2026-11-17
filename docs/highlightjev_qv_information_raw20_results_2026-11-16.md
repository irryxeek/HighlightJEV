# QV20：保留原query的单信息维补充试验

补齐任务表达×信息价值的四格对照，完成20/20条；本轮仅新增20次TG，其他条件直接复用。

| 条件 | VeryGood mAP | Hit@1 |
|---|---:|---:|
| 原query（无价值句） | 51.9767 | 90.00 |
| 原M2/M4信息维（旧参考） | 49.7676 | 80.00 |
| 任务重述（无价值句） | 50.7525 | 80.00 |
| 任务重述＋信息价值句 | 51.4024 | 80.00 |
| 原query＋同一信息价值句 | 49.1262 | 80.00 |

## 配对结果

| 对比 | mAP差值pp | 95%源视频聚类区间 | 升/降/平 |
|---|---:|---|---|
| information_rawquery_minus_TG_single | -2.8505 | [-6.4982, +1.4886] | 7/12/1 |
| information_rawquery_minus_formatted_information | -2.2762 | [-4.5739, +0.8855] | 5/13/2 |
| information_rawquery_minus_information | -0.6414 | [-2.7670, +0.9831] | 8/10/2 |
| formatted_information_minus_formatted_control | +0.6499 | [-0.4434, +1.5240] | 9/5/6 |

## 门槛与边界

`{"point_estimate_above_original_single": false, "point_estimate_above_formatted_information": false, "both_paired_CIs_above_zero": false, "independent_holdout_validated": false}`。
本轮是在已看到前40次结果后提出的补充开发试验；同一信息句逐字固定，没有根据个例修改规则。
原query对照直接复用；新条件仅将同一信息价值句接在原文后，不加任务重述前缀或额外视觉限制后缀。
任务表达因子包含重述前缀、引用格式和视觉限制句，不能进一步将其拆成纯长度或某个词的因果作用。
旧20条来自6条源视频，完整分母不变，bootstrap按源视频聚类；点估计超过基线仍需独立未见源视频验证。
信息价值定义不同于原M2/M4；本轮仍仅视觉TG，不混入QA、融合、上下文权重、音频或新采样。
前40次结果、失败历史和成本完整保留，本轮20次独立记账，没有将旧额度重置或重跑旧预测。

## 成本

新增TG 20/20次，成功20；逻辑输入token 357,536，生成token0；GPU生命周期101.622968秒，2个worker，零重试。
运行：`$HIGHLIGHTJEV_ROOT/runs/tg_qv_information_raw20_20261116_v1`。Mr.HiSum已有结果维66.7594相对单query64.6667的mAP50直接复用，本轮新增Mr.HiSum调用0。未推送。
