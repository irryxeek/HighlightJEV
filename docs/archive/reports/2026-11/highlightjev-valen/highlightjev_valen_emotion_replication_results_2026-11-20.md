# 情绪辅助复核能否在新源视频上复现收益？

**QVHighlights 的点估计再次为正，但没有确立稳定增益。** 在官方 test 中抽取的 100 个新源视频上，额外显示情绪分使 VeryGood mAP 提高 0.0321 个百分点。增量全部来自两条视频。Mr.HiSum 已冻结官方 val 的 100 个新源视频，目前没有配套原片，尚无新 mAP50。[实验协议](highlightjev_valen_emotion_replication_protocol_2026-11-20.md) · 冻结名单（本地资料 `$MERIT_ROOT/docs/artifacts/highlightjev_valen_emotion_independent_2026-11-20/cohorts.json`）

## QVHighlights 三组结果

每个源视频只取一条 query。三组共用 Valen 原始两秒窗、初分、候选、事件边界、局部帧及写回规则。普通复核和情绪辅助复核都交换 A/B 顺序判断两次，后一组额外看到候选窗已有的 0–4 情绪分。全部 100 条进入主指标，其中 93 条有符合复核规则的候选。

| 方法 | VeryGood mAP（%） | Hit@1（%） | 实际互换的候选对 |
| --- | ---: | ---: | ---: |
| 原独立复评 | 42.6876 | 64.00 | — |
| 普通复核 | 42.6876 | 64.00 | 0 / 272 |
| 情绪辅助复核 | **42.7198** | 64.00 | 7 / 272 |

普通复核在 272 对上都保留原顺序，因此它和原独立复评的分数曲线逐条相同。情绪组在 6 条视频上换了 7 对。相对两个对照均为 2 条 AP 上升、0 条下降、98 条持平。按源视频配对重采样 10,000 次，差值的 95% 区间均为 **[0.0000, +0.0889] 个百分点**。旧 QV 开发队列相对普通组为 +0.0540、相对原独立复评为 +0.0318 个百分点。新结果方向相同，样本支持的结论仍限于少数候选能从情绪分中受益。新队列逐视频分数（本地资料 `$MERIT_ROOT/docs/artifacts/highlightjev_valen_emotion_independent_2026-11-20/qv_per_video.csv`） · 配对统计（本地资料 `$MERIT_ROOT/docs/artifacts/highlightjev_valen_emotion_independent_2026-11-20/qv_results.json`） · [旧队列结果](highlightjev_valen_single_dimension_review_qv100_mr100_2026-11-20.md)

### 提升来自哪两条视频

- **qv_2944，两人练篮球。** 情绪辅助复核把 72–74 秒从第 6 提到第 3，和 68–70 秒互换。两个窗口的情绪分分别为 1.779 和 0.490，人工三人评分分别为 [3, 3, 4] 和 [3, 3, 3]。同一视频另一次交换的两个窗均无 VeryGood 命中。该视频 AP 提高 **2.2222** 个百分点。
- **qv_6149，蓝衣男子站在大画框旁。** 94–96 秒从第 8 提到第 7，和 86–88 秒互换。被提到前面的窗口情绪分为 1.470，人工评分为 [3, 2, 4]。另一个窗情绪分为 0.510，人工评分为 [2, 2, 0]。该视频 AP 提高 **0.9921** 个百分点。

两个例子中，升位的窗口各有一位标注者打了 4 分。它们解释了 VeryGood AP 的变化。标注记录的是高光质量，无法据此判断标注者是否因情绪而打高分。两条视频的第 1 名都没有变化。换位与标注核对（本地资料 `$MERIT_ROOT/docs/artifacts/highlightjev_valen_emotion_independent_2026-11-20/qv_swaps.csv`）

## 源视频独立性与 Mr.HiSum 状态

抽样前按 YouTube ID 整体排除旧 QV train、QV val 和 Mr.HiSum test 的 4,688 个源视频，核对 1,444 份历史清单、预测与结果文件。QV 官方 test 提供 1,542 条 query、476 个源。Mr.HiSum 官方 val 有 2,000 个源。两库各取 100 个不同源，彼此无重叠。旧 VideoARM 为 QV test 做过媒体与时轴检查。其 test 阶段一直待运行，28 份真实运行数据库中进入样本表或请求表的 test query 均为 0。本文的独立性指本项目旧实验的训练、开发、推理与评价样本。历史核对（本地资料 `$MERIT_ROOT/docs/artifacts/highlightjev_valen_emotion_independent_2026-11-20/historical_sources.json`） · VideoARM 执行记录核对（本地资料 `$MERIT_ROOT/docs/artifacts/highlightjev_valen_emotion_independent_2026-11-20/videoarm_actual_exposure.json`） · [QV 官方发布 test 标注说明](https://github.com/jayleicn/moment_detr/blob/main/standalone_eval/README.md)

Mr.HiSum 的 100 条均已核对官方标注条目及原生时间轴长度。本地现存 1,891 个原片全部属于旧 test。已查项目与用户数据目录，冻结 val 名单的原片命中 0 条。用项目原下载方式抽查的 3 个源都收到登录验证，直连抽查超时，其余 97 个公开链接未逐一测试。官方发布物提供标注，查到的多模态衍生版提供特征。Valen 的本次对照需要原始 RGB 帧。该库本轮 **0/100 完成、0 次推理、mAP50 未测**。名单与 QV 的冻结协议保留，取得原片后可按原名单续测。所需原片 ID（本地资料 `$MERIT_ROOT/docs/artifacts/highlightjev_valen_emotion_independent_2026-11-20/mrhisum_required_media.csv`） · 访问与本地库存核查（本地资料 `$MERIT_ROOT/docs/artifacts/highlightjev_valen_emotion_independent_2026-11-20/mrhisum_availability.json`） · [官方数据说明](https://github.com/MRHiSum/MR.HiSum)

## 执行核验

正式运行前在 CPU 上重建旧 200 条的全部 644 个候选，QV 249 对、Mr.HiSum 395 个事件，逐项对齐归档。QV 新队列共完成 10,340 次原生前向，其中复核 1,088 次（272 对 × 两组 × 两个方向）。首次运行因保存帧数时整数类型无法序列化而中断。修正只涉及整数的保存。中断前 739 份完整回答的 SHA-256 全部保持一致，最终没有重复提交、遗漏源视频或失败的模型回答。全部预测先封存，再评测官方 test 标注。预测封存（本地资料 `$MERIT_ROOT/docs/artifacts/highlightjev_valen_emotion_independent_2026-11-20/qv_prediction_seal.json`） · 最终核验（本地资料 `$MERIT_ROOT/docs/artifacts/highlightjev_valen_emotion_independent_2026-11-20/completion.json`）
