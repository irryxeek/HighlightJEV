# L1 五维提示词对照：M2/M4 规则适配协议

本轮根据用户提供的 `M2-M6_精简版_20261112.zip` 测试价值提示词。使用上一轮完整 QV20 与 Mr.HiSum10，**只在原 L1 问题末尾增加由 M2/M4 价值定义改写的说明**。旧模型预测作为冻结对照，不重跑、不选有利子集，不进行第二轮提示优化。

## 来源与适配边界

[原包使用说明](references/m2_m6_simplified_20261112/00_使用说明.md)明确：五类 Value 是观看价值类型，不是分数。主要规则来自 [M2](references/m2_m6_simplified_20261112/M2_高光发现.md) 和 [M4](references/m2_m6_simplified_20261112/M4_联合纠错.md)。附件原字节、六份文档、ZIP 及哈希均归档；这些材料作为参考，不代表用户要求执行整个 M2–M6 标注流程。

| 包内轴 | L1 字段 | 本轮新增的判断定义与排除项 |
|---|---|---|
| outcome | outcome | 有后果的结果、揭示、状态变化；预告、准备与许诺不等于完成；失败也可能有价值。 |
| informational | information | 可复用知识、具体解释／演示／结论、决策相关事实或实质性证言；地点、日程、品牌和例行状态本身不足。 |
| affective | affect | 有明确触发原因、可观察且归属清楚的反应；例行表情和人物在场不自动构成价值。 |
| kinetic | kinetic | 有技术、难度、风险、速度、冲击或有意义完成的动作；普通走动、准备与无挑战运动不自动成立；稀疏帧看不清短动作时保留未知。 |
| sensory | sensory | 持续、自包含、独特的感官体验；静态、安静、无旁白不自动判低；短暂清晰画面和普通转场本身不足。 |

共同增加“删除测试”：移除目标片段会失去什么非平凡观看收益。嵌入视频中的表演、演示也可有自身价值，不因视频类型或低运动而直接排除。

必要适配：固定 3 秒窗口评的是对完整事件的贡献，不强求窗口自身容纳整个事件；全片背景不能替目标窗口虚构动作与结果。沿用纯视觉输入，包内声音、ASR、独立 OCR 的支持不能假装已经提供；若缺少所需模态或观察不足，选 U。原 0–5 等级锚点完全不变，来自现有本地 L1 设计，而非附件。

M3 条件生成、M4 额外核验调用、M5 边界、M6 编译、证据文本、最多两类价值截断和可变区间均不加入本轮。

## 固定因素与唯一变化

对照为已完成的 `l1_qv20_mrhisum10_20261112_v2`；新运行目录为 `$HIGHLIGHTJEV_ROOT/runs/l1_m2_m4_qv20_mrhisum10_20261112_v1`。

相同 VideoJev-4B 权重、官方 Cached、完整清单及顺序、3 秒窗口、原 query、处理后像素、真实 PTS、视觉前缀、独立五题、选项、未知规则、max 聚合、时间投影与原生评价全部固定。直接复用旧像素，不重新解码或采样。旧 20 条是 QV train 开发样本；Mr.HiSum10 也已参与开发，均非独立盲测。

唯一改变为附加的价值说明文本。更长的输入与注意力负担是不可避免的共同变化，不能将结果解释为某一句规则或某一个维度的独立因果作用。QV 相关性要求保持原文；不采用附件生成的新 query。

CPU 检查：原源码和预测哈希、每条视频像素与元数据逐字节一致、全部候选时间和七个选项一致、逐题原问题前缀不变、视觉 token 前缀一致、上下文不截断。新提示、规则来源、输入契约和源码在 GPU 启动前冻结。

## 本轮独立资源边界

| 项目 | 上限 |
|---|---:|
| 正式评分 | 8,040 次（QV 4,965，Mr.HiSum 3,075） |
| 缓存校验 | 60 次 |
| 全部尝试，含失败 | 8,100 次 |
| 自动重试／额外故障额度 | 0／0 |
| 逻辑输入 token | 199,065,600 |
| 自回归生成 token | 0（选项概率头） |
| worker 启动／同时 GPU | 4／4，单 worker 单卡 |
| 单 worker／累计 GPU 生命周期 | 2,700／10,800 秒 |

使用当时空闲的 GPU，不影响其他任务。每视频一条未缓存参考和一次延后复问已计入总额；复问差 ≤1e−5、未缓存差 ≤0.01、每视频 cache miss=1。输入变化、技术失败、缓存门槛失败或资源上限触发时停止自身 worker；不因指标不好而重试或改提示。旧 QV、TVSum、Direct 与上轮 L1 余额均不转入。

## 评价与结论范围

四个 worker 全部退出、完整预测冻结后，CPU 使用原评价器：QV VeryGood mAP / Hit@1，Mr.HiSum mAP50 / mAP15，摘要 F1 为次要指标。失败、缺失保留完整 20/10 分母，以明确的零计分处理，不伪造预测。未知与已知零分分开保存。

主要比较：M2/M4 适配提示 − 原 L1，同模型同输入逐视频配对。历史 REZE 仅提供参考；固定 seed=42、10,000 次完整视频 bootstrap，报告区间与升降计数。记录各维 U 比例、最大值来源、分数变化和代表性退化案例；不把事后模型解释伪装为旧评分的真实推理过程。

本轮不报告新 grounding 指标，不评估 L2/L3，不声称复现原包的 FineVideo/Gemini 多阶段标注流程。

## 运行入口

在仓库根目录使用 `PYTHONPATH=src`；GPU 环境与上一轮相同。

```bash
CUDA_VISIBLE_DEVICES='' python -m highlightjev.prompt_transfer prepare \
  --root /path/to/new/run --baseline /path/to/finished/baseline
python -m highlightjev.campaign launch --root /path/to/new/run \
  --gpu-uuids GPU-first GPU-second GPU-third GPU-fourth
CUDA_VISIBLE_DEVICES='' python -m highlightjev.evaluate_l1 --root /path/to/new/run
CUDA_VISIBLE_DEVICES='' python -m highlightjev.prompt_transfer compare --root /path/to/new/run
```

本机 CPU 评价复用 `$SHARED_DATA_ROOT/longvt-repro/env/inference/bin/python`，并把 `$SHARED_DATA_ROOT/longvt-repro/pdr_mem/tools/qfvs_inspection` 加入 PYTHONPATH，以使用既有 h5py。所有旧记录继续保留。
