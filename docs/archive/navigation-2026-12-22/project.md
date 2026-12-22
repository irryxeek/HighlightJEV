> **历史快照 · 项目首页**　以下为 2026 年 12 月 22 日整理前的原文，状态和路径说明以记录日期为准。[当前项目首页](../../../README.md) · [历史归档](../README.md)

# HighlightJEV：视频高光检测与预算选片

**12 月 15 至 22 日组会｜选中了高光，为什么还会剪掉结果？** · [组会讲稿](../../highlightjev_weekly_progress_2026-12-15_to_2026-12-22.md) · [一页摘要 PDF](../../presentations/HighlightJEV_组会摘要_2026-12-15至12-22.pdf) · [实验数据备查](../../meetings/2026-12-22_实验数据备查.md)

同一记罚球，两个版本都长 9.5 秒，只有一个能看到结果。对照检测初剪、按需求选片和局部改剪，区分选错事件、剪掉结果与延长播放的影响。FrontierCutBench 的数字来自本地开发对照，尚无官方成绩。

**从一记进球看懂 JEV 怎样剪片**（12 月 22 日） · [整体设计 HTML](../../HighlightJEV_design_2026-12-20.html) · [三条访谈的对照与复算方法](../../artifacts/highlightjev_frontiercut_2026-12-22/README.md)

下载 HTML 后用浏览器打开。先看系统怎样从一场比赛里剪出 9.5 秒，再看篮球、访谈和电影各问了哪些问题。第六节集中展示各项对照和未解决的问题。实验均为本地检查，尚无官方成绩。

**JEV 直接剪辑验证**（12 月 21 日） · [整体设计与决策流程](../../HighlightJEV_design_2026-12-20.html) · [三道开发题的结论](../../../experiments/jev_frontiercut/decisions_1221.md) · [实验、代码与复核入口](../../../experiments/jev_frontiercut/README.md) · [运行环境](../../frontiercutbench_for_highlightjev.md#运行与复核)

[篮球审片遗漏的进球](../../../experiments/jev_frontiercut/p01_remove_results_1221.md) · [访谈的播放顺序与选项偏差](../../../experiments/jev_frontiercut/story_name_results_1221.md) · [电影摘要的片尾取舍](../../../experiments/jev_frontiercut/story_keep_results_1221.md)。每类使用一条英文开发素材，尚无官方成绩。下载 HTML 后可在浏览器离线阅读。

**从剪辑需求到成片**（12 月 20 日） · [整体设计与 17 个决策问题](../../HighlightJEV_design_2026-12-20.html) · [人工设问与自动设问对照、官方评分方式](../../artifacts/highlightjev_frontiercut_2026-12-20/brief_results.md)

下载 HTML 后用浏览器打开。三道开发题的六支成片均通过本地解码检查，尚无官方分数。

**HighlightJEV 如何把原片剪成短片**（12 月 19 日） · [技术说明](../../highlightjev_frontiercut_editing_2026-12-19.md) · [PDF 阅读版](../../highlightjev_frontiercut_editing_2026-12-19.pdf) · [三道开发题的试剪记录](../../artifacts/highlightjev_frontiercut_2026-12-19/pilot_results.md)

SVHighlights 默认采用 32 窗初评、每场复评 10 个事件。其中一个事件在单次请求中补帧，保留整段事件分，只重排五个指定两秒窗。[实验主线](../../highlightjev_mainline.md)

12 月 12 日更新的技术报告列出了同一批 318 场的对照。相对原 M3，全场首位多命中 20 场，事件内首位多命中 49 场，平均每场复评前向多用 0.70 秒。[新版技术报告与对照表](../../highlightjev_technical_report_2026-12-06.md#默认单包与原-m3-的同场对照) · [文档索引](../../README.md)

**12 月 3 日技术说明**覆盖 M1–M6 的输入、模型判断和写回，以及三库结果和 SVHighlights 318 场配对实验。[技术说明与实验结果](../../highlightjev_technical_report_2026-12-03.md)

**12 月 3 日组会材料（11 月 26 日会后至 12 月 3 日）** · [本周进展](../../highlightjev_weekly_progress_2026-11-26_to_2026-12-03.md) · [19 页可编辑 PPT（含 ICML 投稿讨论）](../../presentations/HighlightJEV_组会汇报_2026-11-26至12-03.pptx) · [PDF 预览](../../presentations/HighlightJEV_组会汇报_2026-11-26至12-03.pdf) · [上次组会提问与后续回应](../../meetings/2026-11-26_师姐提问与后续回应.md)。实验结果截至 12 月 2 日晚。

[六阶段架构详图与成片评价](../../artifacts/highlightjev_stage_flow_2026-12-03/README.md) · [可编辑流程图 PPT](../../artifacts/highlightjev_stage_flow_2026-12-03/HighlightJEV_M1-M6_阶段详解.pptx)

**组会汇报（2026-11-17 至 11-26）** · [16 页可编辑 PPT](../../presentations/HighlightJEV_组会汇报_2026-11-17至11-26_完整流程版.pptx) · [周报与实验依据](../../highlightjev_weekly_progress_2026-11-17_to_2026-11-26.md)。汇报包含 Valen M1–M6 流程、QV 查询重排、Mr.HiSum 全量复评与写回消融，以及 SVHighlights 对照。

Mr.HiSum 两页分别展示 1,888 条全量复评和 160 条写回消融。[全量正式结果](../../artifacts/highlightjev_valen_m3_exact2_direct_mr1888_2026-11-25/report.md) · [写回消融与逐视频结果](../../artifacts/highlightjev_valen_m3_independent_ablation_mr160_2026-11-26/report.md)。

SVHighlights 201 场的完整事件独立复评使 HL-mAP 从 16.15 提高至 17.39。[六组正式结果](../../artifacts/highlightjev_valen_m3_independent_ablation_svh_full201_2026-11-26/report.md) · [早期扩样结果](../../artifacts/highlightjev_valen_m3_independent_ablation_svh_extend14_2026-11-26/report.md) · [执行协议](../../highlightjev_svhighlights_independent_ablation_full201_protocol_2026-11-26.md)。另有七场探索性对照，Qwen3.5 语义分段加 Valen 得 17.46，固定三格得 18.00。[七场结果](../../artifacts/highlightjev_svh_qwen35_semantic_partition7_2026-11-26/report.md) · [分段协议](../2026-12-22/highlightjev/highlightjev_svh_qwen35_semantic_partition7_protocol_2026-11-26.md)。

**上次组会汇报（2026-11-17）：[HighlightJEV PPT，16页](../../presentations/HighlightJEV_组会汇报_2026-11-17.pptx) · [逐页讲稿](../../presentations/HighlightJEV_组会汇报_2026-11-17_讲稿.md) · [制作工程与预览](../../../projects/highlightjev_results_20261117/README.md)。** 包含全量对照、事件流程、原帧案例与下一步讨论；3张原生图表、5张原生表格，16页均有讲稿。

**11 月 17 日历史阶段结果：[完整汇总](../../highlightjev_current_experiment_results_2026-11-17.md)。** QV val1550、Mr.HiSum可用test1888及SVHighlights35已完成；QV单query TG mAP45.90，Mr加权QA mAP50为60.96。当时的全片事件首次评分仅在QV20/Mr20完成，尚未确认精度收益，见[结果与边界](../../highlightjev_full_event_first_qv20_mr20_results_2026-11-17.md)。下方历史启动条目保留当时状态，当前结论以汇总和各轮最终报告为准。

**代码审阅修复（2026-11-17）：[四项修复、CPU 回归与 Git 工作区同步记录](../../project_code_review_fixes_2026-11-17.md)。** 前端证据联动与重播、截断账本处理、PID 复用检查已修复；本轮未重跑实验。

**原生 TG / QV20 已准备（2026-11-13）：[协议与队列入口](../../highlightjev_tg_qv20_protocol_2026-11-13.md)。** 同旧L1像素、原query，20次正式TG＋40次缓存诊断；保留已有QA结果，等空卡执行。

**QV 原 L1 阶段结果（2026-11-13）：[评价报告](../../highlightjev_qv_interim_results_2026-11-13.md)。** 全1550（26条失败暂计零）mAP 42.56 / Hit@1 67.81；共同有效1524 mAP 43.28，对REZE 42.84，未确认提升；26条补齐尚未完成。

**QV 26 条输入失败修复（2026-11-13）：[诊断、修复与补齐入口](../../highlightjev_qv_tail_failure_repair_2026-11-13.md)。** 全部通过完整解码与 CPU 输入验证；保留原成功结果，单独排队补齐，不重跑已完成样本。

**L1 推理优化续跑（2026-11-13）：[验证与运行入口](../../highlightjev_l1_inference_optimization_2026-11-13.md)。** 已保留203条旧完整结果；batch4/8出现概率及未知差异，正式采用优化单题Cached，输入和评分规则不变。

**原 L1 全量已启动（2026-11-13）：[启动记录](../../highlightjev_l1_full_execution_2026-11-13.md) · [冻结协议](../../highlightjev_l1_full_protocol_2026-11-13.md)。** QV val1550＋Mr.HiSum可用test1888；仅原L1，复用10条旧结果，GPU0–3后台运行、逐视频保存并自动评价。此处为启动快照，尚无全量结果。

**M2/M4 价值提示词配对结果（2026-11-12）：[完整报告](../../highlightjev_l1_m2_m4_prompt_results_2026-11-12.md)。** 同模型、同帧 QV20 mAP 41.20 → 38.49，Mr.HiSum10 mAP50 76.48 → 75.03；均未确认改善。30/30 完成，官方 Cached 内比较；跨未缓存路径数值差异与停机续跑账本单列保留。

当前首版采用 VideoJev-4B 官方 Cached，按 **L1 五维窗口评分 → L2 事件合并复评 → L3 有限同类比较 → 预算选片**推进。评分为 0–5 六档＋未知，暂缓 Agent、证据/理由生成、工具回看、多模态适配与边界搜索。新实现位于 [`src/highlightjev`](../../../src/highlightjev)，使用方式与功能验证见[实现记录](../../highlightjev_implementation_2026-11-12.md)；L1 的首轮数据集结果见下文。仓库于 2026-11-12 从 `MERIT-based-method` 更名为 [HighlightJEV](https://github.com/irryxeek/HighlightJEV)，同时保留下述 MERIT / REZE 历史实验。

**L1 两数据集小样本完成（2026-11-12）：[结果报告](../../highlightjev_l1_qv_mrhisum_results_2026-11-12.md) · [协议与运行入口](../../highlightjev_l1_qv_mrhisum_protocol_2026-11-12.md)。** QV20 train 开发样本 VeryGood mAP 41.20（REZE 40.06），区间跨零；Mr.HiSum10 mAP50 76.48（REZE 63.87）。30/30 完整，8,100 次调用零重试；非全量或单变量价值消融，未运行 L2/L3。

本项目从 MERIT 的三键记忆检索、时序邻域过滤和完整时间轴高光评分出发，保存 QVHighlights 适配实验及后续零样本对照。原论文评估视频问答，**MERIT 原适配并非复现论文已有的 QVHighlights 分数**。下方运行命令对应原 MERIT 主实验；REZE 最新结果单独归档。

**发布约定：以后每次推送更新，一并同步新增或修改的实验报告、结果分析、研究方案和文档索引。** 详见[报告同步发布约定](../../report_publication_workflow.md)和[本次同步清单](../../report_publication_manifest.json)。

**资源约定：[后续新运行可使用任意空闲 GPU](../../gpu_resource_policy_2026-10-25.md)。** 可独立拆分的任务优先多卡并行，已有冻结运行保留原配置。

**首版功能已打通（2026-11-12）：[实现与验证记录](../../highlightjev_implementation_2026-11-12.md)。** 官方 10 秒视频完成 L1 五维评分、L2 合并复评、L3 双向比较及 5 秒预算输出；31/31 次 QA 成功，25 项 CPU 测试通过。缓存间隔重问一致；尚未运行 TVSum 精度对照。

**HighlightJEV 精简框架（2026-11-12 v6）：[修订报告](../../highlightjev_l1_l2_l3_revised_report_2026-11-12.md) · [方案概览](../../highlightjev_l1_l2_l3_mvp_2026-11-12.md) · [图稿与说明](../../../projects/videojev_l123_framework_20261112_v6/README.md) · [可编辑 SVG](../../../projects/videojev_l123_framework_20261112_v6/highlightjev_l123_framework_v6.svg) · [矢量 PDF](../../../projects/videojev_l123_framework_20261112_v6/highlightjev_l123_framework_v6.pdf) · [PNG 预览](../../../projects/videojev_l123_framework_20261112_v6/highlightjev_l123_framework_v6.png)。** 三层独立读取同一视觉缓存，合并后重新评分，双向确认同一赢家才改序；预算输出由固定程序完成。保留原稿审查、五维分级规则和逐层验证安排；本次为图文发布，没有新增实验结果。

**后续扩展设计：[完整 Agent 方案](../../highlightjev_agent_framework_plan_2026-11-12.md)与[v5 图稿](../../../projects/videojev_agent_framework_20261112_v5/README.md)。** 证据回溯、按需多模态和边界修正暂不纳入首版。[早期讨论稿](../../highlightjev_design_discussion_2026-11-11.md)、[v4 图稿](../../../projects/videojev_agent_framework_20261112_v4/README.md)和[v2 图稿](../../../projects/videojev_agent_framework_20261112_v2/README.md)继续保留。

**最新组会汇报（截至2026-11-10）：[十页可编辑PPT](../../presentations/ReVALUE_组会汇报_2026-11-10.pptx) · [两段汇报与范围说明](../2026-12-22/revalue/revalue_group_update_2026-11-10.md) · [讲稿及源页面](../../presentations/revalue_weekly_highlight_20261110/README.md)。** 包含记忆／核验对照、TVSum全50条8B／27B评分、失败案例与最新后40条结果；最新关键贡献版尚未完成同版本全50测试。SVHighlights十四场27B结果已收尾，详见[文档索引](../../README.md)。

**会议对照修订版（2026-11-10制作，汇报期11月3–9日）：[修订报告](../../revalue_weekly_progress_2026-11-03_to_2026-11-09_meeting_revision.md) · [16页可编辑PPT](../../presentations/ReVALUE_实验进度汇报_2026-11-03至11-09_会议对照修订版.pptx) · [讲稿、页面源文件与证据](../../presentations/revalue_weekly_meeting_revision_20261110/README.md)。** 重新对照11月3日纪要，区分已修复问题、未确认的价值与记忆收益，以及待验证的补证建议；补入SVHighlights七视频结果，十四视频27B扩测保留11月9日23:37的进行中快照。图表和表格原生可编辑，附16页讲稿。

**同周期初稿（2026-11-03–09）：[本周总结](../../revalue_weekly_progress_2026-11-03_to_2026-11-09.md) · [16页可编辑PPT](../../presentations/ReVALUE_组会汇报_2026-11-03至11-09.pptx) · [讲稿、页面源文件与精选证据](../../presentations/revalue_weekly_20261109/README.md)。** 固定40条TVSum视频上，F-local为57.5828，普通核验为58.4573，旧V15为58.4085，修复V15为57.6496 Top-5 mAP；详细价值核验尚未超过普通核验，也未确认稳定收益。最新200对已完成，原50对诊断发现最终结论与逐题证据之间的联合契约缺口。本次同时补齐82份相关报告和方案，详见[文档索引](../../README.md)；没有新增实验，后续建议不构成启动授权。

**此前汇报（2026-11-03）：[工作总结](../../revalue_progress_and_results_2026-11-03.md) · [15 页可编辑 PPT](../../presentations/ReVALUE_实验进度与结果_2026-11-03_更新版.pptx) · [PDF 预览](../../presentations/ReVALUE_实验进度与结果_2026-11-03_更新版.pdf) · [文献到价值判断单页](../../presentations/ReVALUE_相关工作到价值判断设计_2026-11-03.pdf) · [讲稿与源页面](../../presentations/revalue_progress_20261103/README.md)。** 8B Q/Q+V v2.4 完成固定 100 条 query 的 278 次判断，273 条合法；错误召回率为 7.06% / 9.41%。32B 已完成原清单前 20 条（37 候选、74 次），同样本 Q/Q+V 错误召回率为 4% / 0%，65/74 次为证据不足；尚未证明检错或 grounding 提升。新增文献到价值判断的设计来源、32B 事实生成诊断和 GT / Direct 视频审查说明。

**此前组会后汇报（2026-10-28–30）：[工作总结](../../progress_after_meeting_2026-10-27_to_2026-10-30.md) · [12 页可编辑 PPT](../../presentations/ReVALUE_Grounding实验进展_2026-10-28至10-30.pptx) · [PDF 预览](../../presentations/ReVALUE_Grounding实验进展_2026-10-28至10-30.pdf) · [讲稿与源页面](../../presentations/revalue_grounding_progress_20261030/README.md)。** 主线已转向 query 驱动的时间 grounding：完成 Direct 输出机制诊断、QV20 定位和新增 100 条固定清单的部分执行，并审核扩样中的 52 条反例。新增 100 条尝试 96、合法 94，完整分母 R1@0.5 / R1@0.7 为 42% / 28%；助手初筛 22 条较明确定位错误，尚无独立人工复核或 Agent 修复收益。详细结果及冻结协议见[文档索引](../../README.md)。

**Grounding 反例单页（2026-10-30）：[qid448 可编辑 PPT](../../presentations/Grounding反例_qid448_单页介绍_2026-10-30.pptx) · [讲稿、原帧证据与源页面](../../presentations/qv_grounding_counterexample_qid448_20261030/README.md)。** 展示“鸡在鸡舍里”的标注 92–112 秒与预测 130–145 秒错位，IoU=0；事件条件核验仍为待验证思路，未新增实验。

**上次组会汇报（2026-10-21–27）：[进度周报](../../weekly_experiment_progress_2026-10-21_to_2026-10-27.md) · [更新版 15 页 PPT](../../presentations/ReVALUE_实验进度汇报_2026-10-21至10-27_v2_TaskSpec补充.pptx) · [原 14 页版](../../presentations/ReVALUE_实验进度汇报_2026-10-21至10-27.pptx)。** 更新版第 4 页介绍 TaskSpec；配套逐页讲稿见 [PPT 交付目录](../../presentations/revalue_weekly_2026-10-21_to_2026-10-27/README.md)。下列 10 月 27 日及更早的记录保留各自阶段的结果与边界。

**最新比较器讨论：[四态比较器诊断](../../revalue_four_state_comparator_diagnosis_2026-10-27.md)。** 保留 QV / TVSum 比较状态分布、回看触发及已知结论边界，无新增实验模型调用。

**最新离线推进：[TVSum 来源链与失败诊断](../../revalue_tvsum_offline_diagnosis_v1_2026-10-27.md)。** 本轮零新增模型调用，19 项 CPU 测试通过；仅改变通用对象约束的[单变量协议](../../revalue_tvsum_taskspec_protocol_v1_2026-10-27.md)已准备，400 次正式调用及独立预算仍待授权。[CPU 实现](../../../baselines/zeroshot/experiments/revalue_tvsum_offline/README.md)。

**最新跨数据集结果：[ReVALUE / TVSum val10](../../revalue_tvsum_transfer_results_2026-10-27.md)。** 四组、670 次完成；B0 / P_pair 为 61.32 / 58.38，C_direct4/E_memory 与 B0 的评分完全相同。通用任务约束和比较决策需修订；含同分敏感性、事实抽查及成本。见[冻结协议](../../revalue_tvsum_transfer_protocol_2026-10-27.md)与[实现入口](../../../baselines/zeroshot/experiments/revalue_crossdataset/README.md)。

**阶段总结：[实验成果与问题（2026-10-27）](../../experimental_progress_and_issues_2026-10-27.md)。** REZE 候选复评已在 val1550 提升指标；ReVALUE 记忆与定向观察尚无稳定精度收益，当前优先验证视觉证据可靠性。跨数据集范围及限制一并列出。

**此前定向核查：[ReVALUE 定向物体证据核查](../../revalue_object_presence_results_2026-10-27.md)。** 60/60 次请求完成，150 项 CPU 测试通过；两臂状态完全相同，14 个明确正例全部保留，六个模糊例均未选择无法判断。更长提示未改善判断，内容关未通过；未启动新 HD 评估。见[冻结协议](../../revalue_object_presence_protocol_2026-10-26.md)。

**此前容量与输出结果：[ReVALUE 来源压缩与 37 次观察输出探针](../../revalue_memory_compaction_results_2026-10-26.md)。** 14 视图节省 25.30% token，累计补回 104 个旧事实 ID；135 项 CPU 测试通过。字符限制修复改善句子完整性，但视觉内容仍未通过，A/B/C 和新 100 条未启动。原[下一轮计划](../2026-12-22/revalue/revalue_next_experiment_plan_2026-10-26.md)保留为快照，实际顺序见新协议。

**此前来源修复：[ReVALUE 来源绑定修复与 672 次单帧验证](../../revalue_frame_grounding_repair_results_2026-10-26.md)。** 来源时间、片外引用与空描述入库已修复，86 项测试通过；固定跨场景错误得到纠正，但仍有视觉误判与记忆容量代价，单帧观察未晋级正式评分。见[本轮冻结协议](../reports/2026-10/revalue-r0-r2/revalue_frame_grounding_repair_protocol_2026-10-26.md)、[此前 28 次观察对照](../reports/2026-10/revalue-r0-r2/revalue_r2_observation_probe_results_2026-10-26.md)及[离线诊断](../../revalue_r2_offline_diagnosis_2026-10-26.md)。R3/R4 未启动。

**整体框架与阶段快照：[现阶段方案](../../revalue_current_experiment_plan_2026-10-26.md)。** 父 R2 修复版完成 100/100、零技术回退、7 条配对观察，观察组 mAP / Hit@1 为 44.41 / 71.00，精度未过门槛；后续观察诊断未新增 HD 指标，下一轮细化安排见上方新计划。[总体设计 v3](../../revalue_execution_plan_v3_2026-10-23.md)、[R2 修复协议](../2026-12-22/revalue/revalue_r2_repair_protocol_v3_2026-10-26.md)、[故障诊断](../2026-12-22/revalue/revalue_r2_diagnosis_2026-10-26.md)及[启动快照](../2026-12-22/revalue/revalue_r2_repair_execution_2026-10-26.md)保留。[ReVALUE 代码入口](../../../baselines/zeroshot/experiments/revalue/README.md)。

**QFVS 全量验证已完成：[结果报告](../../reze_qfvs_full_results_2026-10-25.md)。** 两组均 180/180；概念加时间分散 Oracle F1 为 44.86，均匀对照为 46.62，已单列剩余 176 条。原[启动记录](../2026-12-22/reze/reze_qfvs_full_validation_2026-10-23.md)保留冻结配置。

## 实验代码与复现入口（2026-10-22 补齐）

[统一复现索引](../../reproduction_index.md) 对应 MERIT 适配与记忆实验、REZE QVHighlights 复评及跨数据集实现；[代码补齐报告](../../repository_completion_2026-10-22.md)记录部署修改、280 项通过的 CPU 测试及 12 项依赖原媒体或 tokenizer 的跳过。新源码入口位于 `experiments/` 和 `baselines/zeroshot/`，历史结果仍在 `comparisons/`。

- [MERIT 密集初始化与局部复评](../../../experiments/hd_adapter/README.md)、[高光记忆与证据实验](../../../experiments/highlight_evidence/README.md)。
- [CLIP / VTG-GPT / REZE 零样本工作区](../../../baselines/zeroshot/README.md)，包含 QFVS、MR.HiSum、TVSum、SVHighlights。
- [路径配置](../../../configs/paths.example.sh)、[代码来源清单](../../code_publication_manifest.json)、[发布完整性检查](../../../scripts/verify_publication.py)。

10 月 22 日代码补齐本身未运行 GPU 实验；10 月 23 日已完成 SVHighlights 七场基线和 QFVS 四查询优化；QFVS 全量验证已于 10 月 24 日完成，TVHighlights 数据尚不可用。历史父运行缓存的要求见复现索引。

## 最新实验结果（2026-10-22）

[数据集说明](../../datasets_inputs_outputs_metrics_2026-10-22.md) 整理六个数据集的特点、输入输出和评价指标，区分原任务与本项目适配协议，并列出当前实验覆盖。

[实验结果汇总报告](../../experimental_results_report_2026-10-22.md) 汇总 QVHighlights 主实验、MERIT 开发对照及 REZE 跨数据集测试。TVSum 固定 val10 / all50 的 Top-5 mAP 为 **61.32 / 54.89**；MR.HiSum 可用 test 1,888 条的 mAP50 / mAP15 / 摘要 F1 为 **57.00 / 23.90 / 38.27**；QFVS 四查询 Oracle F1 为 **38.63**。不同指标和样本范围分别讨论，含计算开销、适配分析及尚未完成项目。

[会议纪要后的推进计划](../2026-12-22/early/next_steps_after_meeting_2026-10-22.md) 将下一阶段分为补齐 SVHighlights 基线、候选对照、同预算定向补证及长视频粗到细验证，包含 MERIT / LensWalk 分工和推进门槛；最新启动状态见上方执行记录。详细数据集报告与 MERIT 开发实验已补齐，见[文档索引](../../README.md)。

REZE B0、P_abs、P_pair 已完成全部 1,550 条 validation 查询，VeryGood mAP / Hit@1 分别为 **42.99 / 71.68、43.57 / 74.06、43.76 / 76.84**。本轮仅重排前五候选，未加入记忆或回看；此前 A 阶段未通过门槛的结论保留。

- [QVHighlights 全量实验报告](../../reze_fullval_results_2026-10-20.md)：完整指标、配对区间、CLIP / VTG-GPT 对照与成本边界。
- [REZE 完整执行方案](../../reze_execution_plan_2026-10-19.md)、[研究方向](../../reze_research_directions_2026-10-19.md)：比较、记忆、回看和确认阶段的原始设计，附最新执行状态。
- [结果包与 CPU 复算](../../../comparisons/qvhighlights/reze_fullval_2026-10-20/README.md)：预测、逐查询结果、冻结代码和来源校验。
- [文档索引](../../README.md)、[此前结果总汇](../../reproduction_results_summary_2026-10-19.md)：查阅 MERIT、LongVT、VideoARM 历史结果。

## 资料与实现

- 论文：[Keep It Simple: Multi-Key Episodic Memory Retrieval for Ultra-Long Video Understanding](https://arxiv.org/abs/2608.07663v2)。[本地 PDF](../../../papers/MERIT_2608.07663v2.pdf)、[来源记录](../../../papers/MERIT_2608.07663v2.metadata.json)。
- [官方源码](https://github.com/choi-yeeun/MERIT)位于 `third_party/merit/`，提交 `6edea6e1ea55af0f6d2e32c46ac170699e955993`；参考其 LVBench 三键方案，未改上游代码。
- `src/merit_qvh/`：数据检查、视频采样、模型调用、三键检索、评分与评估适配器。
- `configs/main_gpu_v1.json`：当前 GPU 主实验配置；`main_v1.json` 保留之前的 CPU 检索配置，两者仅检索设备不同。
- `tests/test_protocol.py`：时间轴、检索、标签隔离、输出验证、失败处理及恢复测试。
- [执行记录](../../execution_status.md)：已完成检查、当前运行位置和进度。
- [自动执行与恢复](../../automation.md)：每分钟监控、服务恢复、断点续跑和 systemd 管理命令。
- [历史实验对比数据](../../../comparisons/qvhighlights/README.md)：LONGVT 四组完整验证结果、VideoARM 的 28 个历史运行、预测、请求账本及逐查询对齐表。
- [后续实验方向报告](../../research_directions_summary_2026-10-15.md)、[研究方案详版](../../research_directions_2026-10-15.md)：2026-10-16 的计划快照，包含适配差异、初始化审计、MERIT 新评分方案及并行计划；后续状态以结果报告为准。
- [统一结果分析](../../../comparisons/qvhighlights/analysis_2026-10-15/README.md)：MERIT 完整 val、LongVT 对照、VideoARM 同样本子集和时间开销。
- [MERIT 最终预测与报告](../../../comparisons/qvhighlights/merit_main_2026-10-15/README.md)：1,550 条完整 val，VeryGood mAP **21.67**、Hit@1 **31.23**，含 9 条失败回退。

## 原 MERIT 主实验的固定协议

| 项目 | 设置 |
| --- | --- |
| 记忆及评分模型 | `Qwen/Qwen3-VL-8B-Instruct`，BF16、temperature 0 |
| 检索模型 | `Qwen/Qwen3-Embedding-4B`，BF16，无指令前缀，最大序列 512 |
| 记忆 | 每 10 秒一个片段，1 FPS；每秒中点采样，最长边 448 像素 |
| 记忆生成 | 先看图生成英文描述，再仅根据描述提取 event/object/summary 三键 |
| 检索 | 三键余弦相似度取最大；每轮 3 个新锚点，最多 3 轮，邻域 ±1 个记忆片段 |
| 评分 | 全视频描述、检索帧和邻域证据共同评分；每 2 秒一个 0–100 分数，每批 15 个区间 |
| 数据 | 训练集固定 5 个不同视频做工程检查；随后验证集全部 1,550 查询、1,519 视频 |
| 指标 | 官方 VeryGood mAP、Hit@1；同时记录 Fair/Good、失败率、并列分数和调用成本 |

记忆与查询无关，不使用音频、ASR 或对话键。未检索片段仍从描述获得评分。输出长度必须为 `int(duration / 2)`；仅允许一次格式重试。查询失败时保留明确失败状态，整条查询使用零分回退且保留评估分母。零分回退不代表指标一定为零。

推理清单只包含 `qid/vid/query/duration/video_path`；标签保存在独立目录，只由评估函数读取。缓存绑定源码、配置、模型版本和视频哈希；修改代码或配置会建立新运行目录。

## 克隆与数据准备

```bash
git clone --recurse-submodules git@github.com:irryxeek/HighlightJEV.git
cd HighlightJEV
# 已克隆但未获取依赖时：
git submodule update --init --recursive
```

本仓库保留原 MERIT 主实验的 `src/`，并补齐后续实验源码。新增发布入口调整了机器路径和部署参数，历史代码快照保留在 `comparisons/`。自动化配置和 systemd 单元提供模板；`AGENTS.md` 原样保留。

- 视频自行准备到 `data/QVHighlights/videos/<vid>.mp4`。
- 官方标注和评估器由 `third_party/moment_detr` 子模块提供。
- 视觉模型放在 `models/Qwen3-VL-8B-Instruct/`；检索模型放在 `models/Qwen3-Embedding-4B/`。
- 运行产物写入 `artifacts/`。视频、权重和完整运行缓存不上传 Git；精选预测、报告和对比记录保存在 `comparisons/`。

可将上述目录链接到数据盘，或修改配置路径。两份主实验配置的模型与数据路径应保持一致，所有命令从仓库根目录执行。路径变化也会改变协议哈希，新机器不能直接接续历史运行。

## 环境与命令

原实验使用 Python 3.10.12、PyTorch 2.9.0、Transformers 4.57.6 和 vLLM 0.12.0，依赖见 [requirements-runtime.txt](../../../requirements-runtime.txt)。新机器需要兼容的 NVIDIA 驱动，可创建独立环境：

```bash
python3.10 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt "vllm==0.12.0"
python -m pip install --no-deps -e .
hf download Qwen/Qwen3-VL-8B-Instruct \
  --revision 0c351dd01ed87e9c1b53cbc748cba10e6187ff3b \
  --local-dir models/Qwen3-VL-8B-Instruct
```

保留 Hugging Face 下载元数据供模型审计。检索下载脚本读取 `configs/main_v1.json`，使用固定版本并核验权重 SHA-256。准备数据和视觉权重后执行：

```bash
export PYTHONPATH="$PWD/src"
MERIT_PY=python
MERIT_CONFIG=configs/main_gpu_v1.json

$MERIT_PY -m pytest -q
$MERIT_PY -m ruff check src tests scripts
$MERIT_PY -m ruff format --check src tests scripts

$MERIT_PY -m merit_qvh.cli prepare --config "$MERIT_CONFIG"
$MERIT_PY -m merit_qvh.cli frames --config "$MERIT_CONFIG" --split smoke
$MERIT_PY -m merit_qvh.cli frames --config "$MERIT_CONFIG" --split val
$MERIT_PY scripts/fetch_embedding.py
$MERIT_PY -m merit_qvh.cli audit-models --config "$MERIT_CONFIG"
$MERIT_PY -m merit_qvh.cli where --config "$MERIT_CONFIG"
```

`prepare` 校验数据并生成无标签清单；`frames` 解码、检查时长并缓存采样帧；`audit-models` 验证模型版本与权重校验和；`where` 打印当前协议对应的输出目录。权重下载未完成时，可用 `audit-models --model-scope vlm` 单独核验视觉模型。

旧辅助脚本 `scripts/prepare_frames.py --workers 8 --split val` 固定读取 CPU 配置；GPU 主实验请使用上方显式传入配置的 `frames` 命令。已核对全部 1,519 个验证视频：其中 13 个尾段比标注时长短 1–2 秒。记忆按实际可见时长截取，评分保留官方 2 秒网格；差异写入媒体审计报告。缺失达到完整 2 秒区间的视频会报错。

原实验使用物理 GPU 4、5，视觉服务端口 8036。以下 GPU 编号仅为示例，启动前替换为实际分配的设备，并确保检索模型有足够显存：

```bash
MERIT_GPU_IDS=4,5 MERIT_VLM_GPU_MEMORY=0.56 \
  MERIT_VLM_MODEL="$PWD/models/Qwen3-VL-8B-Instruct" \
  bash scripts/serve_vlm.sh
```

视觉服务支持每请求 90 张图、32768 上下文、BF16 和两卡张量并行。显存预算为每卡 56%，为物理 GPU 4 上的检索模型留出空间。在另一个终端执行：

```bash
source .venv/bin/activate
export PYTHONPATH="$PWD/src"
MERIT_PY=python
MERIT_CONFIG=configs/main_gpu_v1.json
MERIT_ENDPOINT=http://127.0.0.1:8036/v1
$MERIT_PY -m merit_qvh.cli memory --config "$MERIT_CONFIG" \
  --split smoke --endpoint "$MERIT_ENDPOINT"
CUDA_VISIBLE_DEVICES=4 $MERIT_PY scripts/run_main.py \
  --config "$MERIT_CONFIG" --endpoint "$MERIT_ENDPOINT"
$MERIT_PY -m merit_qvh.cli evaluate --config "$MERIT_CONFIG" --split val
```

`run_main.py` 依次检查模型共用显存、运行五视频工程检查、执行全量验证并评估；各阶段使用独立进程，确保模型显存完全释放。进度见运行目录的 `execution_status.json` 和 `val_progress.json`。同一协议有进程锁防止重复运行。`cuda:0` 经上述环境变量映射到物理 GPU 4。

`memory` 子命令仅生成描述与键，每次最多 10 张图。所有调用串行进行。完整验证推理要求五视频工程检查先通过；记忆生成、索引或评分失败均记录整条查询的零分回退，连续三条查询失败会停止并保留日志。相同命令可以恢复已完成工作，失败请求不会在恢复时无限重试。首次启动 `run_main.py` 前必须先生成五视频记忆，上方 `memory` 命令完成此步骤。

`scripts/serve_vlm.sh` 不会停止已有服务。`scripts/check_retrieval.py` 保留原 CPU 配置，可独立检查已生成训练集记忆的真实检索，不读取高光标签。

原机器已启用 `merit-qvh-supervisor.service` 自动监控。新机器需填写 `configs/automation_v1.example.json` 和 `scripts/merit-qvh-supervisor.service.example` 中的路径、GPU UUID 及协议标识，按自动执行文档安装；克隆仓库不会自动启动实验或服务。进程异常退出后通过 `scripts/resume_validation.py` 只处理未完成查询；原有成功结果和明确失败结果均保留。使用 `systemctl --user status merit-qvh-supervisor.service` 查看服务状态，详细恢复规则见[自动执行与恢复](../../automation.md)。

## 数据与输出

发布版使用以下示例布局，数据只读使用：

- 视频：`data/QVHighlights/videos/`
- 标注和官方评估器：`third_party/moment_detr/`
- 评估器版本：`b7e553ac3b0c898ee6b85e03ee507c064eab89ca`

模型放在 `models/`，生成的大文件放在 `artifacts/`。每次运行目录包含 `protocol.json`、源码快照 `source_snapshot/`、数据/模型审计、`memories/`、原始请求 `requests/`、逐查询轨迹 `queries/`、`*_predictions.jsonl` 和 `*_report.json`。报告区分模型正常输出与失败回退。官方示例预测已单独核对评估器；其分数不是本项目结果。

历史进度文档仅代表其中注明的时间点。2026-10-15 主实验已完成，公开的[最终报告](../../../comparisons/qvhighlights/merit_main_2026-10-15/val_report.json)与[预测](../../../comparisons/qvhighlights/merit_main_2026-10-15/val_predictions.jsonl)保持原始字节；完整请求、记忆和图片缓存未随本次导出。后续实验结果见上方最新报告与文档索引。

## 开发约定

使用 Python 四空格缩进、`snake_case` 函数/变量和 `test_*.py` 测试命名；Ruff 负责格式与静态检查。增加影响推理或评估的改动时补充相应协议测试。当前目录原有 `AGENTS.md` 按用户要求保留不修改，实际命令与布局以本文为准。

## 历史对比归档

对比数据位于 [comparisons/qvhighlights/](../../../comparisons/qvhighlights/README.md)，约 134 MiB。公开副本替换了机器路径与设备标识，并分别保存原始文件和公开文件的校验和；逐查询预测及指标保持一致。原始本地归档独立保留。

LONGVT 包含 compact v1 和 GroundVTS 启发式 v2b 两套协议，各有 Global/Tool 完整验证预测。VideoARM HD 仅有 419 条成功预测，已明确标为部分结果；MR、HD 和开发集指标分别保存，不能混作完整高光检测基线。

## QFVS 优化验证（2026-10-22）

[本轮执行报告](../../reze_qfvs_adaptation_2026-10-22.md)记录固定四查询的概念提示与时间选择消融。原分数增加时间抑制后 Oracle F1 为 40.41，仍低于同预算 Uniform 50.15；新提示任务已配置自动等待 GPU 6。该结果属于开发诊断，不能代表全量 180 查询。
