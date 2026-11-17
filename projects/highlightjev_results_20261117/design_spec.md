<!-- ppt-master-schema: design-spec/v1 -->
# HighlightJEV Results 2026-11-17 - Design Spec

## I. Project Information

| Item | Value |
| --- | --- |
| Project Name | highlightjev_results_20261117 |
| Canvas Format | PPT 16:9, 1280 × 720 |
| Page Count | 16 |
| Primary Language | zh-CN |
| Target Audience | 导师与熟悉视频理解研究的组会成员 |
| Communication Intent | 汇报已完成范围与主要对照，解释负结果和具体失败机制，支持下一轮研究优先级讨论 |
| Desired Audience Outcome | 能分清全量与小测、局部收益与未确认收益，并理解下一轮应隔离哪些机制 |
| Core Message / Ask / Action | 官方Cached与多层事件流程已打通；价值融合和事件排序尚未稳定超过单query TG，应优先检验局部请求满足、未知融合和事件正确性 |
| Delivery Context | 中文现场组会，约12–15分钟；逐页备注支持口头说明 |
| Artifact Afterlife | 可编辑、可复查来源的研究档案 |
| Reading Mode | balanced |
| Content Strategy | 根据已核验汇总重组叙事；数字与解释边界保留，详细区间进入备注 |
| Design Style | 证据驱动的白底研究汇报 |
| AI Image Acquisition Path | not applicable |
| Generation Mode | continuous |
| Spec Refinement | disabled |
| Speaker Notes | enabled — workflow default |
| Custom Animations | disabled — final Stage-2 proactive policy |
| Narration Audio | disabled — final Stage-2 proactive policy |
| Created Date | 2026-11-17 |

## II. Canvas Specification

| Property | Value |
| --- | --- |
| Format | PPT 16:9 |
| Dimensions | 1280 × 720 |
| viewBox | `0 0 1280 720` |
| Margins | 56px |
| Content Area | 56–1224 horizontally; 150–644 vertically |

## III. Visual Theme

### Theme Style

- **Mode**: custom
- **Mode Behavior**: 先给同范围主结果，再按评分、融合、事件分区顺序定位问题；用具体反例解释负结果，以待讨论的单机制验证收束。
- **Visual style**: custom
- **Visual Style Behavior**: 白底和细规则组织可比数据；深蓝建立信息层级，青绿表示当前改进条件，橙色标记新条件或风险。以宽图表、开放文字区、原帧证据和事件路径交替，减少逐页同构；字重区分判断、数据和限定。
- **Theme**: 时间单元的细分刻度与事件组合线作为局部连续性线索；只用于与评分时间轴相关的页面。
- **Tone**: 审慎、直接，负结果和未确认收益均明确。

### Color Scheme

| Role | HEX | Purpose |
| --- | --- | --- |
| Background | #FFFFFF | 常规页面 |
| Secondary background | #F2F5F7 | 比较区域 |
| Primary | #18344B | 标题与强基线 |
| Accent | #217F87 | 当前方法和局部改善 |
| Secondary accent | #CC6A2D | 新实验与风险 |
| Body text | #243846 | 正文 |
| Secondary text | #647787 | 注释与来源 |
| Divider | #D4DFE5 | 分隔 |
| Negative | #B74442 | 实际负向差异 |
| Grid | #E8EEF2 | 图表刻度 |

## IV. Typography System

### Font Plan

| Role | Character (Reference) | Primary | English if non-English | Fallback tail |
| --- | --- | --- | --- | --- |
| Title | 稳定清晰的粗无衬线 | Microsoft YaHei | Arial | sans-serif |
| Body | 投影友好的中性无衬线 | Microsoft YaHei | Arial | sans-serif |

- **Title stack**: Microsoft YaHei, Arial, sans-serif
- **Body stack**: Microsoft YaHei, Arial, sans-serif

### Font Size Hierarchy

| Purpose | Anchor Size (px) |
| --- | ---: |
| Body | 24 |
| Title | 40 |
| Subtitle | 28 |
| Annotation | 18 |
| Footnote | 14 |
| Data | 24 |
| Display | 64 |

## V. Layout Principles

### Deck-wide Direction

- **Hierarchy direction**: 结论标题→主证据→解释边界。
- **Composition tendency**: 大宽图表与非对称图文；确实需要逐格复查时使用表。
- **Cross-page continuity**: 方法名称、基线颜色和数据精度保持一致；全量与小测页眉明确。
- **Spacing posture**: 随页面任务交替紧凑和开放。
- **Spacing anchors**: page margin 56px; block gap 24px; column gutter 40px; corner radius 8px; body leading 34px。

## VI. Icon Usage Specification

- **Primary bundled library**: none

| Icon Path | Suitable Scenarios |
| --- | --- |

## VIII. Image Resource List

| Filename | Dimensions | Ratio | Purpose | Type | Image pattern | Crop Policy | Acquire Via | Status | Reference | text_policy | page_role |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| qv_5730.jpg | 1200 × 968 | 1.2397 | 展示指路牌和对镜讲话的原输入帧与旧名次 | Evidence | 完整保留原图，旁边给出两个时间格子的原评分与融合结果 | no-crop | user | Existing | docs/artifacts/highlightjev_qa_weighted_diagnosis_2026-11-17/v1/visual_review/qv_5730.jpg，已有助手审阅，非新增人工标注 | embedded | local |

## IX. Content Outline

#### Slide 01 - 流程已打通，增益仍待验证
- **Audience move**: 从不了解阶段结果到掌握当前研究判断。
- **Relationships**: 对比已完成执行与尚未确认的科学收益。
- **Composition**: 大标题和开放背景，下方用三个数据集规模建立可信范围。
- **Cover impact**: 流程已打通，增益仍待验证。
- **Title**: HighlightJEV 阶段实验汇报
- **Core message**: 已完成三数据集主线，新增模块尚无跨数据集稳定净增益。
- **Content**: 截至2026-11-17；VideoJev-4B官方Cached；QV1550 / Mr1888 / SVH35。

#### Slide 02 - 先明确实验范围与评价口径
- **Audience move**: 能辨别全量、固定子集和grounding评价的区别。
- **Relationships**: 三数据集属于不同评价任务；20条事件小测属于开发子集。
- **Title**: 三个数据集，三种评价口径
- **Core message**: 全片覆盖、全量数据和定位评价是三件不同的事。
- **Content**: QV val1550 / 474源视频，HD mAP/Hit@1；Mr可用test1888/2000，mAP50/mAP15/F1；SVH35/320、7种运动、72.9h，HL-mAP；QV20仅6源视频，Mr20为20视频；本轮无新增grounding边界指标。

#### Slide 03 - 当前方法与对照
- **Audience move**: 能区分TG、QA融合、事件相对排序及全片事件首次评分。
- **Relationships**: 视频Cached输入分别连接TG概率输出和五维QA；QA连接融合再选片；旧候选排序与全片分事件是不同后续流程。
- **Title**: 本轮主要比较评分方式与事件上下文
- **Core message**: 官方Cached共享输入，输出任务和调用粒度不同。
- **Content**: TG单query或五维query输出时间概率；原QA为3秒窗0–5/U，五维融合；旧候选相对排序保留旧窗内分差；全片分事件后首次QA；Cached不等于记忆增益验证。

#### Slide 04 - 全量主表
- **Audience move**: 用同范围数据判断当前较强对照及局部改进。
- **Relationships**: none
- **Title**: 全量结果：加权与排序尚未形成一致优势
- **Core message**: QV单query TG仍强；Mr加权QA与TG mAP50持平。
- **Content**: 五方法完整主表；QV1550、Mr1888；TG45.90/75.94/60.94/28.73/38.58，QAmax43.39/69.10/60.16/28.86/55.56，mean41.26/59.61/60.70/28.75/55.43，weighted41.26/59.87/60.96/28.95/55.53，event41.71/64.32/60.53/28.05/55.31。
- **Visualization**: full-results，方法×指标表。
- **Native-ready**: full-results=yes

#### Slide 05 - QV TG融合
- **Audience move**: 理解融合修补有作用但未带来超过单query的净收益。
- **Relationships**: none
- **Title**: QV：query约束修补了五维融合，仍未超越基线
- **Core message**: 原query×mean为45.70，单query45.90。
- **Content**: single45.90，五维max44.58，mean45.25，query×max45.55，query×mean45.70；最后差−0.2020pp，CI[−0.5674,+0.1548]；CPU复用旧预测。
- **Visualization**: qv-fusion，零基线横向条形图，mAP0–50。
- **Native-ready**: qv-fusion=yes

#### Slide 06 - Mr摘要F1诊断
- **Audience move**: 不再将摘要F1差距全算成价值判断收益。
- **Relationships**: 对比原TG、QA与保留TG排序方向的分布交换诊断。
- **Title**: Mr.HiSum：F1优势明显受分值分布影响
- **Core message**: 保留TG排序方向的分布交换诊断也能把F1从38.58推到55.72；分布变换允许引入并列。
- **Content**: TG38.58，QAmax55.56，CPU分布诊断55.72；诊断使用QA分值分布，不是新模型成绩或部署方案；加权QA较等权mAP50+0.26pp，较TG仅+0.0147pp且CI跨0。
- **Visualization**: mr-f1，三条件F1横向条形图0–60。
- **Native-ready**: mr-f1=yes

#### Slide 07 - SVH35
- **Audience move**: 识别任务约束、融合和输入观测的不同限制。
- **Relationships**: none
- **Title**: SVH：运动约束与加权改善五维，仍低于单query
- **Core message**: 加权13.02，单query13.54；长视频短事件观测仍不足。
- **Content**: 原mean11.31，运动mean12.47，上下文weighted13.02，single13.54；+0.55pp CI[+.33,+.78]；512帧下40.01%标注区间无采样帧，短于等于10秒65.35%；不是五维额外损失的唯一解释。
- **Visualization**: svh-results，HL-mAP横向条形图0–16。
- **Native-ready**: svh-results=yes

#### Slide 08 - QA逐维全量
- **Audience move**: 知道问题已出现于单维曲线本身。
- **Relationships**: none
- **Title**: 动作维度较强，但原始曲线仍未超过单query
- **Core message**: 改全局权重无法自动修复某一维内部的错序。
- **Content**: 结果40.51/60.10，信息41.79/60.27，情绪40.45/58.91，动作43.34/60.62，感官38.67/59.61；TG45.90/60.94；Mr20结果维最优未延续到全量；单维HD性能非分类准确率。
- **Visualization**: dimensions，五维×两数据集指标表。
- **Native-ready**: dimensions=yes

#### Slide 09 - 未知融合的反例
- **Audience move**: 理解已有权重如何被未知重归一化改变。
- **Relationships**: 对比指路牌请求满足片段与讲话片段，未知融合连接最终名次。
- **Title**: 具体反例：只有动作可评分，反而排到第1
- **Core message**: 单维局部误判经过U重归一化后被放大。
- **Content**: qv5730请求男子指向步道路牌；96–98s动作4.590、五维融合2.775排17；82–84s其余U、动作4.035融合4.035排1；全量80条加权Top1仅一维已知，其中76未命中；不是直接将U置0的依据。
- **Images**: qv_5730.jpg完整呈现，原图旁为原输出释义。

#### Slide 10 - 条件式QA的未知
- **Audience move**: 区分明确不匹配与证据不足，理解条件门控负结果。
- **Relationships**: 匹配与证据充分性两个门控连接最终未知状态。
- **Title**: 条件式QA：未知过多，且No被混入缺证
- **Core message**: 需要修正状态含义，不能只下调门槛。
- **Content**: QV1075/1488窗未知；1071未过充分性，其中仅501只被充分性阻断；363匹配No全变未知；QV mAP37.32，原QAmax44.82；2秒0–4/U独立方案；门槛0.60的收益由单例主导，CI跨0。

#### Slide 11 - 事件实验演进
- **Audience move**: 理解旧事件相关实验各自改变了什么。
- **Relationships**: 三种事件处理按研究演进排列；不是累计叠加实验。
- **Title**: 事件层已经尝试三种接入方式
- **Core message**: 事件内统一赋分损失细节，偏好上下文也未确认收益。
- **Content**: L2合并统一复评：QV44.82→41.13，Mr67.29→67.66；旧候选相对排序：全量QV41.26→41.71，Mr60.96→60.53；A/B重评分：固定20条B−A QV−0.31，Mr+.05pp，CI跨0；候选仍依赖旧L1。

#### Slide 12 - 全片事件首次评分流程
- **Audience move**: 看到最新路线确已取消L1候选筛选。
- **Relationships**: 全时间轴3秒格→事件合并→AB/BA事件排序→继承偏好首次五维评分→既有融合与选片器。
- **Title**: 最新流程：先分事件，再排序，再首次评分
- **Core message**: 全2309窗评分，旧L1分数不参与筛选或补洞。
- **Content**: QV992窗→296事件，Mr1317窗→436事件；相邻分界2269次，双向排序4008次，首次评分11545次；12秒事件上限；合计17822次成功、零重试，约26分钟、1.35GPUh；四worker结束。

#### Slide 13 - 最新小测结果
- **Audience move**: 用正确固定子集对照判断最新流程收益。
- **Relationships**: none
- **Title**: 最新40条：流程完成，主要指标未确认改善
- **Core message**: QV−0.46pp、Mr mAP50−1.11pp、F1+1.30pp，区间均跨0。
- **Content**: 加权QA43.08/67.80/57.78；旧事件排序43.21/68.02/56.64；A42.69/67.85/57.78；B42.38/67.90/56.64；全片首次42.62/66.69/59.07；TG51.98/64.67/36.91；QV20仅6源视频，Mr20已见开发集，不是全量。
- **Visualization**: event-pilot，方法×三个指标表。
- **Native-ready**: event-pilot=yes

#### Slide 14 - 事件诊断
- **Audience move**: 区分执行覆盖、比较稳定性和语义正确性。
- **Relationships**: none
- **Title**: 边界与比较正确性仍待验证
- **Core message**: 12秒限制主导不少边界；有胜负不等于比较正确。
- **Content**: QV一致468/冲突185/tie21，共674；Mr967/309/54，共1330；长度上限边界QV197/276，Mr237/416；披萨38.89→15.90，灰衣入室23.97→41.41；无新增grounding边界评价，无环不证明全局传递性。
- **Visualization**: event-diagnostics，数据集×比较与边界计数表。
- **Native-ready**: event-diagnostics=yes

#### Slide 15 - 其余探索与解释边界
- **Audience move**: 避免重复失败探索及错误归因。
- **Relationships**: none
- **Title**: 其余小测尚未提供稳定的新收益
- **Core message**: 具体提示、更多门控与额外上下文都需要独立对照。
- **Content**: TG160次短/具体提示未形成一致优势；QV信息句基线51.98，任务重述50.75，重述+信息51.40，原query+信息49.13；TG上下文加权QV50.93→50.56、Mr62.74→63.14；SVH同3场QA14.90对TG18.70；均为小测。
- **Visualization**: pilot-summary，探索×现象×结论表。
- **Native-ready**: pilot-summary=yes

#### Slide 16 - 下一步讨论
- **Audience move**: 能决定下一轮最先隔离哪个失败机制。
- **Relationships**: 局部请求、未知融合、事件正确性是待分开检验的三个问题；固定对照连接所有后续建议。
- **Title**: 下一步：先把有效判断定位到具体环节
- **Core message**: 保留强基线，拆开局部请求、未知融合和事件分区/比较；暂不直接扩大最新流程。
- **Content**: 优先局部请求与U机制；审查事件边界与双向冲突，区分关系错与关系未被评分利用；Mr并报mAP/F1并冻结选片器；SVH采样单变量；本页为讨论建议，无新实验启动。
- **Closing impact**: 要证明价值信息在什么条件下，能提供单query之外的有效区分。

## X. Speaker Notes Requirements

- **Generation**: enabled
- **Filename**: match each SVG filename under notes/
- **Content**: 每页解释方法、样本范围、具体数值、限定与过渡；给原报告绝对路径和置信区间；不新增研究断言。
- **Total duration**: 12–15分钟
- **Notes style**: 中文口头组会，直接、审慎。
- **Presentation purpose**: 汇报既有证据，支持下一轮研究优先级讨论。
