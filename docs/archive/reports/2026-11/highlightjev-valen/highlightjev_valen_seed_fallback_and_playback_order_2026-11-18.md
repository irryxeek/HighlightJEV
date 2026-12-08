# Valen 候选补位与集锦终审顺序的两组配对验证

固定 QVHighlights 的 20 条请求（6 个源视频）和 Mr.HiSum 的 20 条视频。两组各自与同一原版比较。A 检验候选变化能否传到最终检测分数，B 检验终审按实际播放顺序看相同画面会怎样改变 30 秒集锦。冻结协议（本地资料 `$MERIT_ROOT/docs/artifacts/highlightjev_valen_paired_checks_2026-11-18/protocol.json`）

## A 组 · 五维否定后按 Direct 补位

原流程为五个价值维度各留一个候选名额。新流程先取该维得分最高的未选窗口，读取它已有的对应维度肯定概率。概率大于 0.5 时保留，小于或等于 0.5 时选整体高光初分（Direct）最高的未选窗口。补位保留该名额原有的队列位置。每条仍取 12 个窗口，两库的初选平均时长分别保持 24.0 和 23.8 秒。沿用原始画面、分数和下游规则，对变化的输入实际执行事件合并、复评、回看和边界处理，取 M5 最终检测曲线。候选实现（本地资料 `$MERIT_ROOT/src/highlightjev/valen_flow_events.py`） · 推理入口（本地资料 `$MERIT_ROOT/src/highlightjev/valen_seed_fallback.py`）

| 指标 | 原五维固定名额 | 否定后 Direct 补位 | 配对差值及 95% 区间（百分点） |
|---|---:|---:|---:|
| QV 初选候选覆盖率 | 44.75% | 55.87% | +11.12 [3.38, 21.26] |
| QV 合并后候选覆盖率 | 64.24% | 69.19% | +4.95 [−0.51, 11.81] |
| QV 最终 VeryGood mAP | 43.22 | 43.99 | +0.77 [−0.46, 1.58] |
| QV Hit@1 | 60.00 | 60.00 | 0.00 [0.00, 0.00] |
| Mr.HiSum 初选候选覆盖率 | 14.60% | 14.52% | −0.07 [−1.28, 1.02] |
| Mr.HiSum 合并后候选覆盖率 | 25.16% | 25.02% | −0.14 [−2.02, 1.55] |
| Mr.HiSum 最终 mAP50 | 63.37 | 64.31 | +0.94 [−0.63, 2.73] |
| Mr.HiSum mAP15 | 21.38 | 22.50 | +1.12 [−2.01, 4.48] |
| Mr.HiSum 固定摘要选片器 F1 | 55.96 | 55.99 | +0.03 [0.00, 0.08] |

覆盖率取候选时间并集里的人工重要性总量占全片的比例。最终 mAP 评价全片分数排序。QV 初选覆盖在 17 条上提高、1 条下降、2 条持平。最终 mAP 则有 10 条提高、6 条下降、4 条持平。例如 QV 4625 的初选覆盖从 43.75% 升到 62.50%，最终 mAP 从 44.60 降到 40.51。这条视频有更多重要内容进入候选，全片排序却变差了。A 组逐条结果（本地资料 `$MERIT_ROOT/docs/artifacts/highlightjev_valen_paired_checks_2026-11-18/A_cases.csv`）

原始 Direct 的 QV mAP 为 43.77，Mr.HiSum mAP50 为 64.10。补位后最终曲线分别高 0.22 和 0.21 个百分点，95% 配对区间分别为 [−1.21, 1.20] 和 [−1.53, 1.78]。目前证据支持在 QV 用补位改善候选覆盖，两个数据集都还缺少相对 Direct 的稳定检测增益。所有区间按源视频配对重采样 10,000 次，随机种子为 42。A 组完整指标（本地资料 `$MERIT_ROOT/docs/artifacts/highlightjev_valen_paired_checks_2026-11-18/A_results.json`）

## B 组 · 终审按实际播放时间查看候选

从原版 30 秒选片记录中定位到 QV 5 条、Mr.HiSum 7 条，均有多段入选且挑选顺序与播放顺序不同。只重新提交这 12 个终审请求。题干中的区间顺序和局部帧顺序都改为从早到晚。逐帧像素、PTS、全片背景、候选 ID、每段问题的读出位置和通过门槛均已核对。其余 28 条直接沿用旧终审或空选结果。下表的删除数以终审前提交的片段为分母，覆盖率和实际成片时长按视频或请求平均，计入空集锦。终审实现（本地资料 `$MERIT_ROOT/src/highlightjev/valen_flow_selection.py`） · 逐案复核输入（本地资料 `$MERIT_ROOT/src/highlightjev/valen_flow_order_validation.py`）

| 样本范围 | 删除片段数／送审片段数（旧 → 新） | 高光覆盖率（旧 → 新） | 平均集锦时长（旧 → 新） |
|---|---:|---:|---:|
| QV 受影响的 5 条 | 3/12 → 1/12 | 50.30% → 53.83% | 10.80 → 12.40 秒 |
| Mr.HiSum 受影响的 7 条 | 2/18 → 3/18 | 11.04% → 10.98% | 12.57 → 11.14 秒 |
| QV 全部 20 条 | 7/33 → 5/33 | 31.04% → 31.92% | 8.80 → 9.20 秒 |
| Mr.HiSum 全部 20 条 | 3/28 → 4/28 | 5.23% → 5.21% | 7.00 → 6.50 秒 |

30 个待判片段中有 5 个改变判定，3 个恢复、2 个新增删除。QV 的收益全部来自 QV 2343，时间顺序核验保留了 0–6 秒和 42–44 秒，空集锦变成 8 秒，覆盖率从 0 升到 17.65%。Mr.HiSum 3286 恢复 108–112 秒，覆盖率从 17.52% 升到 24.03%。Mr.HiSum 22751 删掉仅存的 238–244 秒，覆盖率从 2.24% 降到 0。Mr.HiSum 13919 删掉 188–196 秒，覆盖率从 6.40% 降到 1.67%。修正顺序能让终审核验与观众看到的集锦一致，判断变化有增有减。完整队列的覆盖率差值区间分别为 [0.00, 2.94] 和 [−0.82, 0.87] 个百分点。B 组逐条结果（本地资料 `$MERIT_ROOT/docs/artifacts/highlightjev_valen_paired_checks_2026-11-18/B_cases.csv`） · B 组完整指标（本地资料 `$MERIT_ROOT/docs/artifacts/highlightjev_valen_paired_checks_2026-11-18/B_results.json`）

## 实际计算与复用

A 组复用原先的 3,477 次初评和 696 次下游判断，新增 723 次 Valen 前向。40 条新旧检测结果均通过逐案 CPU 重放。B 组新增 12 次前向、30 个原生判断，逐条核对了新旧模型输入的帧集合、顺序与 token 数。两组共新增 735 次前向，均已退出。新旧分组分别封存后再读取评价标签。运行收据与结果哈希（本地资料 `$MERIT_ROOT/docs/artifacts/highlightjev_valen_paired_checks_2026-11-18/run_receipt.json`） · CPU 配对评价实现（本地资料 `$MERIT_ROOT/src/highlightjev/valen_flow_paired_eval.py`）

## Material Passport

| Origin Skill | Origin Mode | Origin Date | Verification Status | Version Label |
|---|---|---|---|---|
| experiment-agent | run | 2026-11-18 | ANALYZED | valen_seed_fallback_and_playback_order_v1 |
