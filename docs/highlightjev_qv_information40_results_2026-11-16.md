# QV20：单信息维优化与措辞对照

完成20/20条。只新增两个TG条件，每条条件一条独立曲线；无融合、无上下文权重。

| 条件 | VeryGood mAP | Hit@1 |
|---|---:|---:|
| 原单query TG | 51.9767 | 90.00 |
| 原M2/M4信息维 | 49.7676 | 80.00 |
| 旧五维等权（参考） | 50.9264 | 85.00 |
| 旧五维max（参考） | 48.6540 | 75.00 |
| 仅重述请求 | 50.7525 | 80.00 |
| 请求相关的关键事实／信息价值 | 51.4024 | 80.00 |

## 配对差值

| 对比 | mAP差值pp | 95%源视频聚类区间 | 升/降/平 |
|---|---:|---|---|
| information_keyfacts_minus_TG_single | -0.5743 | [-4.2056, +2.3248] | 9/8/3 |
| information_keyfacts_minus_query_control | +0.6499 | [-0.4434, +1.5240] | 9/5/6 |
| information_keyfacts_minus_information | +1.6348 | [-1.0181, +3.8395] | 12/6/2 |
| query_control_minus_TG_single | -1.2242 | [-3.8876, +0.9445] | 8/8/4 |

## 判定与边界

预设门槛：`{"point_estimate_above_original_single": false, "point_estimate_above_wording_control": true, "both_paired_CIs_above_zero": false, "independent_holdout_validated": false}`。
仅超过原query但未超过措辞对照，不能把收益归因于信息价值。两个点估计均超过也只算开发pilot信号，需独立未见源视频验证。
完整QV20来自6条源视频，已经反复查看过结果。按原三标注者VeryGood AP评价，20条分母不变；技术失败整条新条件记0，U不适用于TG。
信息维改为围绕请求揭示关键事实、解释、示范步骤或结果，并限制仅有人说话或出现文字不足以成立；这不同于原M2/M4通用独立观看收益定义。
措辞对照保留相同原query和视觉约束，移除该信息价值句；提示长度差异是不可避免的共同变化。没有增加逐视频定制query、采样或多模态。
旧模型概率投影、评分范围、评价器均沿用；没有按GT挑成功样本、挑最好维度或搜索融合系数。

## Mr.HiSum已有结果直接复用

原结果维mAP50=66.7594、mAP15=26.4492、F1=37.8031；单query分别为64.6667、25.8622、36.9142。这里没有新跑Mr.HiSum，也不把已观察开发集正向点估计称为独立验证。

## 成本与产物

新增TG 40/40次，成功40；逻辑输入token 714,950，生成token0；GPU生命周期121.651657秒，2个worker，零重试。
运行目录：`$HIGHLIGHTJEV_ROOT/runs/tg_qv_information40_20261116_v1`。原始概率、输入、prompt、源码、账本、失败记录及旧结果全部保留。未推送。
