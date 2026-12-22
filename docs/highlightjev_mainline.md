# HighlightJEV 检测基线与实验记录

> 本页保留 12 月 12 日的十事件检测配置，便于复现旧结果。后续工作见[全场选段与两秒定位](highlightjev_weekly_progress_2026-12-08_to_2026-12-15.md)和[按要求剪辑的实验](../experiments/jev_frontiercut/README.md)。

## 2026 年 12 月 12 日的检测设置

项目用冻结的 Valen-Decision-1.5-4B 做主要判断，优先评估高光检测。自 2026 年 12 月 12 日起，体育比赛默认在十个提名事件中选一个，在同一次复评中判断整段和五个两秒窗。短视频沿用各自已验证的全时间轴融合方法。下表按已知任务选择配置，跨任务自动选择仍待验证。

| 任务 | 默认配置 | 主要评价 |
| --- | --- | --- |
| SVHighlights 体育赛事 | M1 每次合问 32 个窗。M3 复评十个五格事件，其中九个用原六帧，一个单包补帧。保留整段事件分，只重排所选事件的五个指定两秒窗 | 官方 HL-mAP、全场 Hit@1、所选事件内首位命中和复评耗时 |
| QVHighlights 查询高光 | Valen 按用户原查询给 3 秒窗打分。映射到官方两秒网格后，融合每格中心帧与原查询的 CLIP ViT-B/32 相似度 | 1,550 条验证查询，VeryGood mAP 42.979，Hit@1 为 68.194% |
| Mr.HiSum 通用高光 | Valen 给两秒窗打摘要重要性分，融合相邻帧的 HSV 颜色直方图变化，再汇入官方五秒网格 | 1,888 条可评视频，mAP50 为 62.267，mAP15 为 30.003，摘要 F1 为 56.755 |

两条短视频路线均用全片辅助信号修正 Direct 初分。消融时保留同一条 Direct 曲线作对照。[QVHighlights 融合公式与留出结果](artifacts/highlightjev_trainingfree_micro_2026-12-01/report.md) · [Mr.HiSum 全量与留出结果](artifacts/highlightjev_trainingfree_upgrade_2026-12-01/report.md)

## 体育比赛的输入、判断与输出

![M1–M3 总图。十个候选事件中，九个常规复评，一个从前三席中选出并补看十帧。](artifacts/highlightjev_svh_single_packet_diagrams_2026-12-12/m1-m3-flow.png)

篮球第 21 场的前三席中，各事件最高两窗的提名分差依次为 0.057、0.068、0.027。第三席的分差最小，获得本场唯一的补帧名额。 [可编辑 SVG](artifacts/highlightjev_svh_single_packet_diagrams_2026-12-12/m1-m3-flow.svg) · [PDF](artifacts/highlightjev_svh_single_packet_diagrams_2026-12-12/m1-m3-flow.pdf) · [案例数值](artifacts/highlightjev_svh_single_packet_diagrams_2026-12-12/basketball_21.json)

1. **M1 全场初评。** 沿全场采 512 帧，每两帧对应一个原生时间窗，共 256 窗。一批合问连续 32 窗，每窗有一道高光保留价值题。每场 8 批，共得到 256 个 Direct 初分。原生窗的实际起止时间取自比赛时间轴，官方两秒网格用于后续融合和评价。
2. **M2 提名 10 个不同事件。** 把 Direct 投影到官方两秒网格，与全场相对响度和响度突增线索融合。按格内融合均分从高到低取峰，跳过三格范围重叠的峰。以峰为中心取连续五格，靠近比赛首尾时向场内平移以保留五格。保留前六席，再按同一规则补足第 7 至 10 席。保留事件边界和各事件可写回的格，重叠格只归一个事件。[提名与预算协议](highlightjev_svh_budget10_protocol_2026-12-03.md)
3. **选一个事件补帧。** 在 M2 的前三席中，对每个事件的五个成员格，各取格内融合分最高的完整两秒窗。比较每个事件内最高和次高两窗的分差，选分差最小的事件，同分取顺位靠前者。五个指定窗各补两张真实帧，分别取自窗内约 0.5 秒和 1.5 秒处。[选窗与补帧协议](artifacts/highlightjev_svh_joint_review318_2026-12-10/protocol.md)
4. **M3 复评整段事件。** 十个事件各用一次前向，共享全场概览。每席读取区间解说，以及从五格的十张 M1 帧中均匀选出的六帧。补帧席在同一请求内再看十张补帧。模型判断整段的集锦价值和证据充分性。证据概率大于 0.5 时，事件分减去成员格时长加权的 Direct 均分，差值限于 ±0.25，加回各归属格。其余事件保留 Direct。[技术文档](highlightjev_technical_report_2026-12-06.md)
5. **输出两秒排序。** 先将各格得分投影到官方两秒网格，再融合响度。若补帧席证据充分，就按单包返回的两秒窗价值，在指定窗之间重新分配它们已有的分值。遇到事件重叠，只处理归当前事件的窗。分值集合保持不变，成员格评分不参与写回。证据不足时跳过局部重排。[写回范围与消融](artifacts/highlightjev_svh_local_writeback318_2026-12-11/report.md)

### M1 一次请求如何提问

![M1 32 窗合问框图，展示全场概览、逐窗提问、五档概率和全场初分](artifacts/highlightjev_svh_m1_32window_diagram_2026-12-08/m1-32window.png)

[M1 细图的可编辑 SVG](artifacts/highlightjev_svh_m1_32window_diagram_2026-12-08/m1-32window.svg)

每批共享一份 512 帧全场概览，以及连续 32 个目标窗的 64 张带时间戳局部图。程序为每个窗写入独立的问题编号、起止秒数和同一套评分标准。32 道题都能使用这份视觉上下文，每道题只评价自己点名的区间。M1 使用画面，M2 才引入响度，M3 才加入候选内解说。单题模板（研究存档 `$MERIT_ROOT/diagnostics/svh_global_anchor_run.py`） · 合问实现（研究存档 `$MERIT_ROOT/diagnostics/svh_m1_window_batch.py`）

以篮球比赛 `basketball_21` 第一批的 `win_000` 为例，实际送入 Valen 的评分题如下。第二题 `win_001` 沿用同一句式，将目标时间换成 `[16.121, 37.616)` 秒。

> Video highlight request: Highlight of this basketball video.
>
> Judge the target [0.000, 16.121) seconds using its corresponding two sampled source frames in the full-video context. Do not infer unheard sounds or speech. How strongly should this interval be kept as a highlight?

这道题问的是“结合整场比赛和这个窗对应的两帧，这几秒有多值得剪进篮球集锦？”。五档含义依次为：0 对观看目标没有贡献，1 观看价值弱，2 值得保留，3 是重要高光，4 是本场不可或缺的核心高光。模型为每个窗分别给出五档概率。程序按题号读取答案，计算 $D_i=\sum_{k=0}^{4} kP_i(k)/4$。这场比赛的前两个窗，档位期望分别为 1.8123 和 2.1993，对应初分 0.4531 和 0.5498。真实请求与逐窗回答（研究存档 `$MERIT_ARTIFACT_ROOT/svh_m1_windows16_32_318_20261207_v1/cases/svh_basketball_21/responses/Grouped32Tiled_000.json`）

### M3 事件复评与写回

![M3 单包详图。证据充分时先用整段分修正各归属格，再在融合响度后的曲线上重排目标两秒窗。](artifacts/highlightjev_svh_single_packet_diagrams_2026-12-12/m3-event-review.png)

篮球第 21 场中，五个目标窗的最高分始终为 0.951。重排后，取得这个分数的窗从 5392–5394 秒换到 5374–5376 秒。 [可编辑 SVG](artifacts/highlightjev_svh_single_packet_diagrams_2026-12-12/m3-event-review.svg) · [PDF](artifacts/highlightjev_svh_single_packet_diagrams_2026-12-12/m3-event-review.pdf) · [重排前后逐窗分数](artifacts/highlightjev_svh_single_packet_diagrams_2026-12-12/basketball_21.json)

补帧席的一次请求同时读出整段价值、证据概率、五个成员格评分和五个两秒窗评分。局部重排采用两秒窗评分，整段写回沿用同包的事件分。

## 默认配置与实测成绩

32 窗是后续实验的工作设置。保持六事件预算比较，64 窗的 HL-mAP 点估计比 32 窗高 0.154 个百分点，95% 配对区间为 [−0.091, +0.405]。32 窗的首位多命中 3 场，每场 M1 平均前向耗时 73.0 秒，64 窗为 94.3 秒。选择十次复评的依据来自逐窗初评，在相同 318 场上从六事件扩至十事件，HL-mAP 提高 0.618 个百分点，95% 配对区间为 [+0.385, +0.868]。[32 窗与 64 窗全量比较](artifacts/highlightjev_svh_m1_windows64_318_2026-12-07/report.md) · [六事件与十事件全量比较](highlightjev_svh_budget10_results_2026-12-03.md)

| Valen 配置 | 318 场 HL-mAP | Hit@1 | 用途 |
| --- | ---: | ---: | --- |
| 逐窗初评，6 个事件 | 19.233 | 159/318 | 衡量扩大复评预算前的表现 |
| 逐窗初评，10 个事件 | 19.851 | 159/318 | 已验证的十事件对照 |
| 32 窗合问，6 个事件 | 20.237 | 170/318 | 后续十事件实验的直接对照 |
| 64 窗合问，6 个事件 | 20.391 | 167/318 | 窗数对照 |
| 32 窗合问，十席均按原 M3 复评 | 20.785 | 173/318 | 原 M3 对照 |
| **32 窗合问，九席原 M3，一席单包补帧并重排两秒窗** | **20.841** | **193/318** | **当前默认配置** |

两版在同一席上评估事件内首位。单包从原 M3 的 113/318 提高到 162/318，全场首位多命中 20 场。HL-mAP 的差值为 +0.056 个百分点，95% 配对区间为 [−0.001, +0.116]。两版每场各做十次复评前向。按已记录的模型前向时间，原 M3 平均每场 15.72 秒，单包 16.42 秒，增加 0.70 秒。此处只计复评，排除 M1/M2、解码和排队。[逐场指标](artifacts/highlightjev_svh_local_writeback318_2026-12-11/per_game.csv) · [复评耗时](artifacts/highlightjev_svh_joint_review318_2026-12-10/cost.json) · [单包与双包对照](artifacts/highlightjev_svh_fine_single_split318_2026-12-12/report.md)

全量范围为官方 320 场中的 318 场，共 317 个视频源。HL-mAP 按比赛等权，配对区间按视频源分组。改变 M1 会改变 M2 提名，六席与十席的配对比较须使用同一组 M1 分数。体育报告保留纯响度、Direct、Direct 加响度、前六事件、全部十事件这几行，以便读出每一步的增量。[全量评测范围与响度基线](highlightjev_svh_strong_baselines_2026-12-03.md)

在原 M3 对照中固定 32 窗初分，从六席扩到十席，HL-mAP 提高 0.548 个百分点，95% 配对区间为 [+0.344, +0.754]。首位净增 3 场，差值区间跨零。相对同一条 Direct 加响度曲线，十事件的 HL-mAP 提高 1.563 个百分点。[318 场原 M3 全量结果](artifacts/highlightjev_svh_valen32_broad10_318_2026-12-08/report.md)

## 模型替换与成片实验

Gemini Decision 1 用于检验同一流程换模型后的表现，沿用 32 窗和十事件协议。现有 20 场试跑中，Gemini 的“Direct 加响度”为 25.334 / 12 场命中，六事件为 22.554 / 11 场，十事件为 23.511 / 11 场。跨模型端到端对比使用同一比赛名单、窗数、提名规则和复评次数。要单独比较 M3 的判断能力，还要固定实际入选的事件、画面和解说。[20 场试跑与同场 Valen 对照](artifacts/highlightjev_svh_gemini_decision32x10_20_2026-12-08/report.md)

单独触发 M4 补证、额外动作或五维价值问题、语义划界和双包复评保留为消融。需要输出集锦时再接 M5 边界核验和 M6 预算选片，默认以 30 秒为上限。成片单独比较等长条件下的高光覆盖、截断和观看偏好，检测曲线在成片前封存。[M4 补证对照](artifacts/highlightjev_svh_m4_three_per_cell_318_2026-12-03/report.md) · [体育成片对照](artifacts/highlightjev_svh_montage32_2026-12-02/report.md)

12 月 8 日完成 318 场的 32 窗、十事件全量评测。3,180 个目标事件中，前六席的 1,908 次复评全部复用，第 7 至 10 席复用 615 次，新增推理 657 次。Gemini 的 20 场已包含在这 318 场中，同预算结果见全量报告。后续改模型、问题或辅助线索时，单列与默认设置的差异。[全量运行协议](artifacts/highlightjev_svh_valen32_broad10_318_2026-12-08/protocol.md)
