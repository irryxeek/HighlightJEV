# SVHighlights 五维 TG：运动类别约束修正

日期：2026-11-15。状态：提示词构造已修正、CPU 文本契约准备；本轮不执行模型推理。

## 需要纠正的实现遗漏

运动类别应当是五维共享的基础任务条件。旧 SVHighlights 移植直接沿用 Mr.HiSum 的通用五维查询，只有单 query 写入了运动类别；五维只写 `Within this video`。这是任务范围没有完整传递，不能将其作为合理的默认设置。

旧 35 场的结果应准确标记为 **v1：五维未显式绑定运动类别**。13.54 / 11.25 / 11.31 的 mAP 仍是真实旧结果，但只支持这一具体实现的比较，不能据此否定带运动任务约束的五维方法。修正后是否改善，尚未经过新推理验证。

## v2 唯一变化

版本：`L1_TG_SVH35_sport_conditioned_20261115_v2`。

旧前缀：

```text
Within this video, locate highlight moments where ...
```

新前缀以冰球为例：

```text
Within moments satisfying the user request "Highlight of this ice_hockey video.",
locate highlight moments where ...
```

五个维度全部显式携带该视频原有的运动高光任务；完整复用原单 query 的 `query_condition`。运动类别来自已冻结的视频元数据，不来自标注、旧得分或人工选出的成功案例。

结果、信息、情绪、动作、感官的 M2/M4 规则及公共后缀逐字不变；问题 ID、TG 任务类型、单 query 对照也不变。本轮不同时加入特定运动的进球/得分示例、不增加广告过滤规则、不改 max/mean、不改采样。这样后续可以解释“显式绑定原运动任务”本身的影响。

长视频稀疏采样仍是独立问题。绑定运动类别不等于证明模型能看见短动作，也不等于保证所有价值规则都会被正确执行。

## 实现与检查

- 新构造器：`src/highlightjev/tg_svhighlights.py::sport_conditioned_questions`。
- 原 `questions` 保留为已完成 v1 的精确构造器，原运行器、源码快照、预测和账本保持原含义。
- 新构造器生成同一固定 35 场的 175 个五维问题；保留 35 个未改变的单 query 作为对照引用。
- CPU 测试覆盖七类运动、所有五维、规则正文不变、类别与任务不一致时拒绝、标签/预测不影响提示构造。
- 准备产物见 [提示词及收据](artifacts/highlightjev_svh_sport_condition_2026-11-15/receipt.json)。

此次完成的是新版本提示词与静态契约，未将其冒充已经运行的新实验。未来运行应使用独立版本目录，复用固定视频、真实 PTS、模型及评价设置；先完成新增前缀的 tokenizer/上下文检查及运行器接入，再冻结源码。不能用 v1 入口重跑并覆盖旧结果。

本轮新增实验模型调用、实验 token、GPU 分配及 GPU 时间均为 0；没有推送。
