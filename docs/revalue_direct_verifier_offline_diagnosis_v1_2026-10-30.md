# ReVALUE Direct Verifier 离线诊断 v1

日期：2026-10-30。续接标记：`MERIT_VERIFIER_OFFLINE_20261030_V1`，仅处理一次。

本轮完成现有结果的 CPU 引用审计、固定清单案例审阅和本地报告收尾。新增实验模型请求、实验 token、GPU 分配与时间、模型 worker、重试全部为 **0**。未更改原提示词、预测、契约、评价规则、协议或历史 handoff；未准备新模型分支，未推送。

## 1. 主要结论与证据等级

**已经核验的事实**：原 verifier 已完成 139 次尝试、14 个 worker；81 个输出通过契约，58 个 invalid。旧评价 precision/recall/正确区间误报率为 53.70%/34.12%/46.30%，未通过门槛。139 条旧响应的 CPU 契约重放与原成功解析或首次失败逐条一致。

**新增可审计发现**：

1. 39 个“query 直接证据必须全在片内”的失败中，32 个是空引用，只有 7 个涉及片外或混合区域。不是 39 个片外证据问题。11 个“缺失或重复事实引用”细分为 9 个缺失、2 个重复。
2. verifier 与固定时长规则共同报警仅 8 条。verifier 独有 46 条中有 24 个 IoU 代理错误和 22 个代理误报；时长规则独有 32 条中有 26 个代理错误和 6 个代理误报。当前没有“verifier 已优于简单规则”的证据。
3. 固定案例中发现片内帧被说成片外、边界方向与理由相反、关键 query 条件被弱化等问题。部分输出虽然引用合法，判断理由仍不成立。
4. 价值字段不是缺 key，而是大量被标成“不适用”：合法输出中 361/405 为 `not_applicable`，`unknown=0`。现有案例支持“适用性解释过窄、NA 与证据不足混淆”的疑点；没有受控提示词对照，不能确认提示不足是根因。

**不能据此宣称**：所有 invalid 都是视觉识别错误；所有低 IoU 都是真正错事件；GT 存在多少错误；改提示词一定提升；五类价值已经产生独立收益。图像审阅由助手完成，独立人工语义核验仍为 0。

## 2. 范围、运行终态与保留规则

完整读取并沿用：[冻结协议](archive/2026-12-22/revalue/revalue_direct_verifier_plan_v1_1_2026-10-30.md)、[原结果](archive/2026-12-22/revalue/revalue_direct_verifier_results_2026-10-30.md)、[执行记录](archive/reports/2026-10/revalue-verifier/revalue_direct_verifier_execution_2026-10-30.md)、[历史 handoff](archive/2026-12-22/revalue/handoff_revalue_verifier_2026-10-30.md)。这些文档本轮不覆盖。

开始前未发现新的暂停、取消、同等已完成诊断或同时进行的相同任务。其后真人询问价值字段与提示引导，本轮把该问题纳入现有输出的离线解释；该询问不构成新推理授权。

正式运行目录为 `$ZEROSHOT_ARTIFACT_ROOT/revalue_direct_verifier_v1_1_2026-10-30/`。`campaign_exit.json`、14 份 worker 退出收据、`inference_complete.json` 与评价收据相互对应：12:40:56 UTC 全部模型进程退出，12:40:59 UTC CPU 评价完成。14 个退出码均为 0，所属进程为空；零重试。本轮进入/退出时再次核对历史进程组。

准备阶段 `status.json` 中的 `prepared_not_authorized`、历史 handoff 的 80/139 都是时间快照。它们不能覆盖当前授权和完成收据，也不是重启理由。日志中的 nanobind/reference-count 提示不能单独解释为实验未结束。**运行结束、输出契约合法、科学门槛通过是三件不同的事。**

本轮未调用 prepare、supervise、worker、evaluate 或 CPU finalizer。沿用旧指标、旧 IoU、旧时长报警，仅分析它们的集合关系和输出来源。未修改 invalid，也未生成修订窗口或新的模型预测。

## 3. 完整分母和失败来源

原固定 100 个 query 中，98 个有 base 区间，共 139 候选；两条 base 空输出仍单列，不算 verifier 找出的反例。旧评价保留全部 139 候选：85 个最大 IoU<0.5，54 个非错误代理。

| 旧状态 | 候选数 | IoU<0.5 | IoU≥0.5 |
|---|---:|---:|---:|
| flagged | 54 | 29 | 25 |
| supported | 10 | 6 | 4 |
| insufficient | 17 | 11 | 6 |
| invalid | 58 | 39 | 19 |

表中是既有评价，非本轮重新评价。invalid 和 insufficient 继续保留在召回分母中，不能当成支持或正确输出。

### 3.1 58 个首次契约失败

| 冻结校验的首个失败 | 数量 | 离线细分与解释 |
|---|---:|---|
| query 明确判断没有纯片内证据 | 39 | 32 空引用；5 after+inside；1 before+inside；1 after-only |
| 缺失/重复事实 ID | 11 | 9 引用不存在的事实；2 重复引用同一事实 |
| query 引文不是原文子串 | 2 | qid 9491 合并了双空格；qid 5361 把原文 `ta yellow cloth` 改成 `a yellow cloth` |
| 单条事实混合片内和上下文帧 | 1 | qid 3939，e6 同时包含 before 与 inside |
| end=supported 无片内证据 | 1 | 状态与必需引用不匹配 |
| end=too_early 无 after 证据 | 2 | 缺少该方向的片外继续证据 |
| start=too_late 无 before 证据 | 2 | 缺少该方向的片外继续证据 |

这里是**首次失败**，不保证一条输出只有一个问题。失效链可在原响应 → facts → frames → PTS/region → frozen validator 中复查。32 空引用与 7 片外引用的细分沿用已有解释并作全量契约核验；新增缺失/重复 ID 的细分和逐例时间来源核查。

39 个 invalid 的 facts=[]，另 19 个 invalid 有事实；3 个合法输出也允许 facts=[]（在 unknown/NA 等情况下）。因此“空 facts”本身不是错误定义；无证据却作 supported/contradicted 或明确边界判断才会违反相应契约。

qid 9491 的空白归一化仅用于说明失败触发点，不回写 query/预测、不放宽旧契约、不重算合法率。词法问题可以与语义问题同时存在，修空格不等于修好整条响应。

### 3.2 合法引用仍遗漏的检查

冻结代码检查 ID 是否存在、引用是否重复、来源区域是否满足规则；它没有验证事实文字是否真实，也没有理解理由中的时间关系。例如 too_early/too_late 引用了 inside，不能自动证明所引用的画面是“片内冗余”。

`missing_evidence` 只保存问题，不会自动让 query=supported 降为 unknown；值字段也不直接进入最终拒绝公式。qid 9572 就同时给出 query=supported 和“手机内容是否为文章尚未确认”。这说明当前可执行契约与语义要求之间仍有空隙，不是本轮可以通过改失败输出解决的事。

额外文字审计发现：87 条理由提到了结构化 evidence 未绑定的帧，1 条提到未选为本次输入的帧 ID，90 条至少一个 reason 达到 schema 的 180 字符上限。这些是语法线索，**不是 87/1/90 个已确认视觉错误**。例如模型可能描述已看到但未写入事实链的帧。全部响应 finish_reason=stop，也不等于每句理由完整；180 字符约束可以限制句子长度，但尚无证据证明它导致当前误报。

## 4. 与冻结 CPU 时长规则的交集和差集

时长规则保持原样：候选长度 ≤2 秒，或覆盖视频时长 ≥80%，则报警。不改阈值、不联合导出新预测、不再运行评价器。

| 集合 | 候选数 | IoU 代理正确报警/错误候选 | IoU 非错误候选 |
|---|---:|---:|---:|
| 二者均报警 | 8 | 5 | 3 |
| 仅 verifier 报警 | 46 | 24 | 22 |
| 仅时长规则报警 | 32 | 26 | 6 |
| 二者均未报警 | 53 | 30 | 23 |

仅时长规则报警的 32 条中，verifier 分别为 18 invalid、13 insufficient、1 supported。它们并非全部被模型明确判为正确。二者均未报警的 53 条中，有 40 invalid、9 supported、4 insufficient。

旧指标供定位差异：verifier 的 precision/recall/正确区间误报率为 53.70%/34.12%/46.30%；时长规则为 77.50%/36.47%/16.67%。verifier 确实指出一些规则没报的代理错误，但伴随较多独有误报；集合不重合不能自动推出融合有益。

固定差异案例：qid 9208 为 verifier 独有 TP，但其边界理由有方向问题；qid 9572 为 verifier 独有 FP，帧时间误读可复核；qid 9491 为时长规则独有 TP，verifier 先被字面契约拦住；qid 3939 为时长规则独有 FP，说明长事件本身不一定错。详见下一节。

## 5. 预先冻结的 12 条案例审阅

清单先冻结，再查看原响应和图片；每个类别按原 inputs 顺序取首个尚未选过的 query。使用既有指标标签仅为覆盖 TP、FP、supported 漏报、insufficient、invalid 和两方法差异，不据观察结果替换案例。

| request_id | 旧结果/比较类别 | 关键发现及限制 |
|---|---|---|
| qv_2781_w06 | 二者报警；IoU=0 | 片内从动作切到多人站立；“终点后继续”却判结束太晚。指标命中未证明理由正确 |
| qv_5466_w02 | verifier 误报；IoU=.542 | 片内均为软件界面，片外说话不能证明片内冗余；48 秒前已有界面，标注范围需核验 |
| qv_2760_w04 | supported 漏报；IoU=.054 | 5 秒局部画面有匹配人物/动作，GT 覆盖更长叙事；不是可直接定案的错事件 |
| qv_4008_w01 | insufficient；IoU=.115 | 局部餐盘不能确认谁在介绍；但“39 秒前没有女孩”与旧帧不符 |
| qv_448_w01 | invalid；时长规则报警 | facts/引用为空；117.233 秒为瀑布，不能支持“最后鸡画面” |
| qv_6548_w01 | invalid；IoU=0 | 沙发人物而非可见咖啡机动作，支持错事件疑点；缺合格引用，不能事后升级为 TP |
| qv_9394_w01 | invalid；IoU=.654 | query 引入 19.720 秒 before 事实；边界方向解释相反 |
| qv_7435_w01 | invalid；IoU=.632 | end 重复 e1；34.743 秒被称为 36 秒后的证据 |
| qv_9208_w01 | verifier 独有 TP | before 有烧毁汽车旁男子，inside 为消防员；可能漏前段，模型却判开始太早 |
| qv_9572_w01 | verifier 独有 FP；IoU=.900 | 28.228 秒说成 28 秒前，35.235–36.737 秒说成 37 秒后；文章条件未充分核查 |
| qv_9491_w01 | 时长规则独有 TP | 双空格改为单空格触发 invalid；广区间合并多事件，最大单 GT IoU 有范围效应 |
| qv_3939_w01 | 时长规则独有 FP；IoU=.919 | GT 本身是长事件；e6 混合 before/inside 导致 invalid |

详细的 query、窗口、GT、事实 ID、帧 ID/PTS、观察及证据边界保存在 12 条案例笔记（本地资料：`$MERIT_ROOT/comparisons/qwen_direct/revalue_verifier_offline_v1_2026-10-30/case_review.md`）；冻结清单（本地资料：`$MERIT_ROOT/comparisons/qwen_direct/revalue_verifier_offline_v1_2026-10-30/review_selection.json`）与图片来源清单（本地资料：`$MERIT_ROOT/comparisons/qwen_direct/revalue_verifier_offline_v1_2026-10-30/review_image_manifest.json`）可逐条追溯。

12 张总览覆盖 238 个旧输入帧；原像素导出经过逐帧哈希和 PNG 像素一致性检查，没有新增源帧。助手判断只提供支持性证据，不替换 GT、不构造人工准确率。

## 6. 价值字段为何大量 NA：回应最新讨论

### 6.1 看到的是“不适用”，不是字段丢失或已测得的低检出率

五个 key 都受 schema 要求。81 条合法输出共 405 个值字段：361 NA（89.14%）、42 supported、2 contradicted、0 unknown；61/81 条五项全 NA。没有独立价值标签，因此这些比例不是价值检测的召回率。58 条 invalid 未混入合法价值分布；其原始字段仅可用于案例诊断。

| 维度 | supported | contradicted | unknown | not_applicable |
|---|---:|---:|---:|---:|
| outcome 结果 | 1 | 1 | 0 | 79 |
| information 信息 | 10 | 0 | 0 | 71 |
| emotion 情感 | 2 | 0 | 0 | 79 |
| action 动作 | 15 | 1 | 0 | 65 |
| sensory 感官 | 14 | 0 | 0 | 67 |

### 6.2 实际给模型的解释确实较短

冻结 contract.py（本地资料：`$ZEROSHOT_ARTIFACT_ROOT/revalue_direct_verifier_v1_1_2026-10-30/source_snapshot/contract.py:68`） 对五类分别只给括号短释：完成/状态变化、理解事件的可见细节、反应及归属、动作阶段/质量、外观/构图。运行提示未包含方案文档中“进球要区分射门尝试”等具体核查示例；JSON 示例五项都填 `not_applicable`。

提示同时强调目的相关、不要强制适用、普通事件不因不精彩而错误。这些限制符合 grounding 主线，但缺少对各状态的逐项操作定义。schema 对 supported/contradicted 要求事实引用，NA/unknown 可以空引用；它没有机械验证“NA 的理由是否真的说明无关”。

这些都是实现事实。**“默认示例诱导 NA”“多字段任务负担过大”“解释过短造成漏检”仍是机制假设**，当前单臂输出不能确认因果。

### 6.3 固定案例表明适用性解释存在问题

- **qid 9572，横屏手机上的文章**：information=NA，理由是“不需要看手机之外的细节”；但 missing_evidence 又问内容是否为文章。文章/视频之分对 query 明确相关，尚未核实应保留不确定性，不能用“不适用”绕开。
- **qid 5466，剪辑软件展示制作过程**：information=NA，模型只核查“软件存在”，同时承认是否展示制作过程仍缺证据。需要区分识别界面与验证请求中的过程。
- **qid 7435，拿橙色蛇**：action=NA 的理由是“动作可见且匹配”，sensory 则引用橙蛇与绿衣判 supported。这是适用性解释不一致的支持案例；整条响应仍 invalid，不能当合法效果样本。
- **qid 4008，分享早餐**：把“看不到相关动作/信息”作为 action/information=NA 的理由，提示没有把“任务不要求”和“任务要求但证据不足”分清。

### 6.4 讨论层面的判断，不是新实验协议

补充提示引导有依据，重点应是把维度落到 query 的具体可核查条件，而不是增加抽象介绍或强制五项非空。例如结果核查“是否完成请求中的结果”，信息核查“关键内容能否辨认”，动作核查“是否发生所要求动作”。与任务无关才 NA；任务相关但画面无法确认应 unknown；有可引用支持或反证才进入对应状态。

普通“男子说话”不必有强情绪，emotion=NA 可以正确。不能为提高非 NA 比例制造情绪或精彩程度要求；当前主线仍是 grounding。现有 CPU 最终状态也不直接使用 values，所以“填出更多价值字段”不等于更准确筛出反例，更不等于定位提升。

本轮只明确这些问题和解释边界，没有改提示、改状态定义、设计新模型条件或运行对照。若未来要判断提示引导的实际收益，需要新的独立授权与可比较证据。

## 7. 事实、支持案例、尚待检验的原因

| 层次 | 本轮能支持的内容 | 不能越过的边界 |
|---|---|---|
| 可复现契约/控制逻辑 | 58 次首个失败；空/重复/不存在引用；字面差异；最终规则不核验事实真伪及 reason 语义 | 通过契约不等于视觉正确；不能用离线修输出提高分数 |
| 可复核时间关系 | 固定案例中的 PTS/region 误述；continuation 与 too_late/too_early 理由方向矛盾 | 不把这些案例外推为所有 53 个 end_too_late 的共同根因 |
| 助手视觉观察 | 女孩 before 可见、鸡/瀑布错配、软件界面及片段场景变化等 | 稀疏帧无法证明连续事件、隐藏动作或音频语义 |
| 标注/任务口径疑点 | 局部匹配对比长叙事 GT；宽区间合并多个独立 GT | 未独立确认标注错误，不能用该解释免除全部低 IoU |
| 待检验机制 | NA 默认/适用性过窄、长输出负担、同模型共享错误、上下文关联混淆 | 无干预对照，未识别根因，未证明任何修复有效 |

## 8. 预算与零新增消耗核验

本轮开始前冻结 零预算协议（本地资料：`$MERIT_ROOT/comparisons/qwen_direct/revalue_verifier_offline_v1_2026-10-30/protocol.json`）。本轮新增实验请求/token/GPU 分配/GPU 秒/worker/重试上限与实际均为 0；普通 CPU 脚本和助手查看旧图片不计作新增实验模型预测。

| 独立账目 | 尝试 | 既有 token | 既有 GPU 生命周期 |
|---|---:|---:|---:|
| QV 旧诊断 | 797/1000 | 398,929 | 0.5395204532 GPUh |
| TVSum transfer | 670/670 | 1,106,932 | 2,102.263978 秒 |
| 原 Direct pilot | 26/30 | 140,457，含失败预留 | 280.481364 秒 |
| 时间键 QV20 | 20/20 | 115,759 | 395.601399 秒 |
| 单目标评分 QV20 | 40/40 | 204,992 | 150.434879614 秒 |
| Direct grounding QV20 | 20/20 | 102,212 | 70.206870820 秒 |
| 旧 grounding QV100 | 96/100 | 494,459 | 361.064442033 秒 |
| REZE Direct QV100 | 100/100 | 2,306,138 | 4,312.483284708 秒，含启动失败 |
| 当前 verifier | 139/139；14/14 worker | 656,389 | 3,283.347138562982 秒 |
| 本轮离线诊断 | **0** | **0** | **0** |

前八行沿用历史报告/handoff，不重复实验或重算。当前 verifier 请求和 worker 额度已用尽；token/GPU 剩余不兑换请求。QV 余 203、pilot 余 4 及各旧余额不转移，TVSum 不补跑。

进入/退出核验保护原运行文件、116 个 base 文件、16 份历史账本和四份原始文档，共 433 个受保护路径。哈希、原 run 文件集合与所属进程证据见 前置收据（本地资料：`$MERIT_ROOT/comparisons/qwen_direct/revalue_verifier_offline_v1_2026-10-30/preflight.json`）和完成收据（本地资料：`$MERIT_ROOT/comparisons/qwen_direct/revalue_verifier_offline_v1_2026-10-30/completion_receipt.json`）。这验证本任务拥有的产物和进程，没有声称监测全服务器其他用户的全部活动。

| 保护对象 | SHA256 |
|---|---|
| 原 ledger | `dd00c703ba9b2b06ce17686484bd2b7a9f42134744a7a24644a43bec8d372cb8` |
| 原 evaluation | `ce370b4b65e65bcfc2acc9018358ace1fc7fb822b81a1006a228fdb5ef19bde6` |
| 原 inputs | `35f3c3297eed02b36ef32b98bdca1ac93b8e6ffdaa2113f6d379ee1f85b52f8a` |
| 原 manifest | `1e2972b27c68956e9636d3e7cd4dcb4f5ac0eaf8113b68e55bb8227dad2151f4` |
| 本诊断零预算协议 | `300f354587b48d41530afa9fd944a0de448daa2c8ba326beb2814f02c36dc759` |
| 固定案例清单 | `29a849fc5436b60d1d169f5f5d285c00c925e11699dba3660f68e5669c1f3397` |

## 9. 新产物与后续边界

新诊断目录：README 与复核入口（本地资料：`$MERIT_ROOT/comparisons/qwen_direct/revalue_verifier_offline_v1_2026-10-30/README.md`）。其中保存 CPU 脚本、逐条引用审计、报警集合、固定案例、旧图像显示来源、前后进程与哈希证据，原文件不覆盖。

本轮可完成的离线分析已收尾，不把未解决问题编造成已验证修复。后续如果只继续审阅已有证据，不需要新增模型预算；任何新提示词验证、重新推理或修复后重跑，都需要**单独明确授权请求、token、GPU 生命周期、worker 与故障/重试额度**。本报告不是开跑许可，本轮没有提出或预备新的模型运行分支。
