# HighlightJEV 三库回退与掉分诊断

2026-11-24。按本轮每库 20 个固定源上的主 mAP 选择默认版本。三库均从以前保存的原生预测复算并重新导出。各库沿用已有评价、时间轴和选片器。

| 数据集 | 当前默认方案 | 全时轴双参照 | 回退后主 mAP | 回退修复的差值 |
| --- | --- | ---: | ---: | ---: |
| QVHighlights | 保留 Valen Direct 第一名，其余按 Direct 分乘 query 匹配概率 | 45.254 | 46.306 | +1.052 pp |
| Mr.HiSum | 原 M3，在原候选上独立事件复评、双向比较并写回 | 60.542 | 64.101 | +3.559 pp |
| SVHighlights | 按运动类别的 Valen Direct，原生分数投影到官方两秒网格 | 12.78 | 14.34 | +1.56 pp |

QV 同源全乘和锁首位的 mAP、Hit@1 相同，沿用已复验的锁首位规则。Mr.HiSum 回退后摘要 F1 从 48.29 恢复到 50.52，mAP15 从 27.16 恢复到 31.71。若单看 mAP15，同源 Direct 的 33.77 更高。Mr 原 M4、M5 与 M3 在这 20 源上的逐窗曲线相同。主指标差值在 QV 和 Mr 上的配对区间跨 0。SV 全轴减 Direct 的区间为 [−2.67, −0.62]。这三个队列都是开发评测。[原全轴结果](highlightjev_valen_global_anchors_three_datasets_2026-11-24.md) · [QV 锁首位复验](highlightjev_valen_qv_pin_replication_protocol_2026-11-22.md) · Mr 旧 M3 同源重放（本地资料 `$MERIT_ROOT/docs/artifacts/highlightjev_valen_mr100_tie_sentence_2026-11-24/historical_replay.json`）

## 为什么全时轴重排掉分

1. **原来的高分峰值被替换，新增召回抵不过前排损失。** QV 的高票窗在前十从 64 增到 70，在前五从 34 降到 31。请求寻找救援人员搬运遗体的 `qv_9964` 中，6–8 秒两票窗从第 4 降到第 7，34–36 秒零票窗从第 2 升到第 1，AP 由 41.67 降到 22.62。Mr.HiSum 按原协议在五秒网格评价，逐视频固定与人工前 15% 正例数相同的名额时，Direct 找回 31 个，全轴版找回 22 个。烹饪视频 `mrhisum_video_1209` 中，向锅里加材料的 45–50 秒从第 1 降到第 36，AP15 从 93.06 降到 9.91。QV 逐窗数据（本地资料 `$MERIT_ROOT/docs/artifacts/highlightjev_global_anchors_2026-11-24/per_window.csv`） · Mr 逐窗数据（本地资料 `$MERIT_ROOT/docs/artifacts/highlightjev_mr_global_anchors_2026-11-24/curves_before_metrics.json`）
2. **比较会受呈现顺序影响。** 两次都给出胜者时，有一部分片段对在交换顺序后改选另一物理片段，占全部片段对的 22.1%（QV）、54.3%（Mr）和 30.7%（SV）。Mr 的 2,249 个顺序冲突中有 2,245 个两次都选先出现的 A。两个方向的概率平均后，冲突对的软胜率距 0.5 的中位差为 0.071，一致对为 0.220。大量近中性的读数仍参与全局重排。[三库比较状态](highlightjev_valen_global_anchors_three_datasets_2026-11-24.md#交换左右顺序后模型的选择是否稳定)
3. **能稳定胜过两个参照，只说明比那两段更受模型偏好。** QV 的 20 个第 85 百分位参照只有 5 个拿到至少两票。SV 有 15 场的两个参照均未覆盖任何人工高光。冰球 `svh_ice_hockey_7` 中，带进球图示和庆祝的区间含 10/12 个标注高光窗，从第 1 降到第 4。新第 1 名含 0/12 个，两段却都在双向判断里赢过两个参照。SV 直接投影相对概率和保留旧分值分布后再投影的 mAP 都为 12.78，损失已经发生在原生单元的排序阶段。参照质量与掉分的关系来自事后诊断。冰球原生分数（本地资料 `$MERIT_ROOT/docs/artifacts/highlightjev_svh_global_anchors_2026-11-24/native/svh_ice_hockey_7.json`） · [SV 逐场结果](../../../../artifacts/highlightjev_svh_global_anchors_2026-11-24/per_game.csv)

## 复算与导出

使用保存的 60 个源结果，输入证据、旧分数、全轴重排和运行账本保存在各自的原目录。预测导出包含 QV 的官方两秒分数、Mr 的逐秒分数与固定 KTS 选片掩码、SV 的官方两秒投影。两次 CPU 复算的导出逐字节相同，23 项相关测试通过，新增模型调用为 0。

```bash
CUDA_VISIBLE_DEVICES='' PYTHONPATH=src:diagnostics \
  $SHARED_DATA_ROOT/longvt-repro/env/inference/bin/python diagnostics/replay_highlightjev_baseline.py
```

回退预测（本地资料 `$HIGHLIGHTJEV_ROOT/active_valen_baseline_20261124_v1/predictions.json`） · 复算入口（本地资料 `$MERIT_ROOT/diagnostics/replay_highlightjev_baseline.py`）
