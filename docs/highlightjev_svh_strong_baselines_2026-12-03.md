# SVHighlights 的强基线与贡献边界

**截至 2026-12-03，最有证据的结论是：在相同的全场初分和音量信号上，每场只追加六次局部事件复评，318 场的官方 HL-mAP 从 18.009 升到 19.233。** 冻结方案后、与开发视频完全不同源的 116 场上，最清楚的增益是 Hit@1。该组的 mAP 增量仍有不确定性。此次只在 CPU 上重评封存预测，新增模型调用为零。[逐场数据](artifacts/highlightjev_svh_strong_baselines_2026-12-03/per_game.csv) · [完整统计](artifacts/highlightjev_svh_strong_baselines_2026-12-03/summary.json)

## 相同比赛上的主表

四行使用完全相同的 318 场、317 个源视频、八项运动、1,146,513 个官方两秒格。每个方法的预测都必须与标签等长，按比赛等权汇总。官方 320 场中，`soccer_30`、`soccer_37` 缺少可对齐原片，因此从所有本地行一并排除。数据集每场平均约两小时。表内均为百分数。[名单](artifacts/highlightjev_svh_completion320_2026-12-01/official_320_roster.csv) · [数据与代码哈希](artifacts/highlightjev_svh_strong_baselines_2026-12-03/provenance.json)

| 方法 | 使用的模型与证据 | HL-mAP | Hit@1 | Hit@K | IoU |
| --- | --- | ---: | ---: | ---: | ---: |
| TF-SELECTOR 本地 Qwen 替换版 | 官方分段、视觉描述、转写和音量；Qwen3.5-9B 文本逐段评分、本地解析 | 12.453 | 28.302（90 场） | 15.597 | 11.760 |
| Valen Direct | 冻结的 Valen-Decision-1.5-4B 逐原生格初评 | 15.709 | 31.132（99 场） | 18.309 | 10.339 |
| Direct＋音量 | 同一 Direct 曲线，加官方两秒响度及其相对近期的变化 | 18.009 | 44.969（143 场） | 19.991 | 11.382 |
| 完整方案 | 同一初分与音量提名六个事件，加局部画面和解说复评，再输出整场曲线 | **19.233** | **50.000（159 场）** | **21.709** | **12.640** |

以上各行均未用 SVHighlights 标签训练模型。完整方案的候选规则与写回方式曾在其中 201 场比较和选择，故单列了冻结后的新增比赛。原版 TF-SELECTOR 的同场精确值仍缺，现有 Qwen 输出覆盖全 320 场，本表只取固定 318 场。[Qwen 封存指标](artifacts/highlightjev_svh_audio_cap_2026-12-01/tf_reference/report.md) · [完整方案冻结记录](artifacts/highlightjev_svh_mean6_factorial_2026-12-01/detection_freeze.json)

**评价细节。** K 是每场标为高光的两秒格数。Hit@1 取最高分的第一个格；Hit@K 恰取前 K 格，同分按原时间顺序；IoU 按第 K 格分数设阈值，纳入该阈值处的所有并列格，再计算与标签的交并比。HL-mAP 使用作者实现的插值 PR 算法。逐场未舍入结果与原版四个聚合函数的两位小数输出已对齐。这些差异对产生长同分段的逐事件打分法尤为重要。[官方评测代码](https://github.com/leedongkyu2019/SVHighlights/blob/a463fafbca8136bc6839bddc91216e494d970833/eval.py)

## 音量与六次复评各贡献多少

差值以百分点计，方括号是按源视频成簇、10,000 次配对重采样的 95% 区间。主分母保留全部 318 场。原 201 场与后加 117 场有一个共同视频源；另从后加组去掉与开发组 `soccer_21` 共源的 `soccer_38`，给出严格不同源的 116 场结果。[四组完整结果与逐指标区间](artifacts/highlightjev_svh_strong_baselines_2026-12-03/summary.json)

| 比较 | Δ HL-mAP | Δ Hit@1 | Δ Hit@K | Δ IoU |
| --- | ---: | ---: | ---: | ---: |
| 全 318 场，Direct＋音量相对 Direct | +2.299 [2.072, 2.545] | +13.836 [8.517, 19.243] | +1.683 [1.438, 1.931] | +1.043 [0.897, 1.191] |
| 全 318 场，完整方案相对 Direct＋音量 | +1.224 [0.804, 1.656] | +5.031 [−0.943, 11.321] | +1.718 [1.093, 2.348] | +1.258 [0.826, 1.690] |
| 后加 117 场，同一复评增量 | +0.736 [−0.021, 1.478] | +11.966 [2.564, 22.222] | +0.954 [−0.102, 2.031] | +0.763 [0.013, 1.531] |
| 其中严格不同源 116 场，同一复评增量 | +0.673 [−0.085, 1.413] | +12.069 [2.586, 22.414] | +0.909 [−0.175, 1.997] | +0.727 [−0.029, 1.498] |

音量解释了从 99 到 159 场首位命中中的净增 44 场。六次复评再净增 16 场，实际有 58 场改对、42 场改错；全 318 场这一 Hit@1 增量的区间跨零。不同源的 116 场有 25 场改对、11 场改错。全组与不同源组在各自分母内解读，尤其不能据全组 mAP 的区间推断新源上也已得到确定提升。完整方案相对 Direct＋音量的差值包括候选观察、解说、证据门控和写回的共同作用。

## 作者原版与 TRACE

作者表 7 的完整 320 场采用相同名称的四项指标。TF-SELECTOR 用 InternVL2.5-8B 生成片段描述，再用 Llama-3-8B-Instruct 对语义分段打分，属于任务免训练方法。TRACE 属于经过视频时序指令微调的 7B 模型，在 SVHighlights 上按零样本迁移评测。[SVHighlights 论文表 7 与实验设置](https://arxiv.org/html/2606.06926v2#S4.T7)

| 论文方法 | 性质与分母 | mAP | Hit@1 | Hit@K | IoU |
| --- | --- | ---: | ---: | ---: | ---: |
| TF-SELECTOR 原版 | 作者报告，320 场 | 12.81 | 26.56 | 16.90 | 10.58 |
| TRACE | 作者报告，320 场 | **23.14** | 23.12 | 9.38 | 7.63 |

两场分母差异不足以解释 TRACE 的 mAP 领先。若上述 320 场使用同一官方逐场宏平均，每场指标都在 0–100，即使扣除两场最高可能得分，并允许论文均值有 0.005 个百分点的舍入误差，TRACE 在其余 318 场的 mAP 下界仍为 **22.651**，高于 19.233。同理，原版 TF-SELECTOR 的同批 mAP 可界定在 **[12.256, 12.896]**，Hit@1 为 **83–85/318**。这些是由全量均值推导的保守数学界，不能给出逐场胜负或配对区间。[计算公式与四项边界](artifacts/highlightjev_svh_strong_baselines_2026-12-03/paper_reference.json)

作者发布了步骤 1–6 的分段、描述、转写与音量。已查的官方发布包和本地存档均未找到原 Llama 逐场预测，本机也未配置对应的受限权重。补齐第四个指定方法的首选输入是作者的逐格预测，或带比赛标识的逐段输出；收到后可直接对齐 318 场。另一条路径是使用获准的原检查点，在相同已发布中间产物上重跑步骤 7–8，并将结果标为本地原模型复现。固定 318 场有 76,304 段，按现有空描述处理规则其中 74,088 段需模型评分。不能从原版 320 场表格反推出精确的 318 场成绩。[作者的复现说明](https://github.com/leedongkyu2019/SVHighlights/blob/a463fafbca8136bc6839bddc91216e494d970833/tf_selector/README.md) · [冻结数据发布页](https://huggingface.co/datasets/idong1004/SVHighlights/tree/fdedf750ddc2524093eda9bca1fbe24d1210724a/annotations) · 本地原模型状态与处理约定（研究存档 `$LEGACY_DATA_ROOT/videoarm-repro/reproduction/svhighlights/tf_selector_patch/README.md`）

## 原创性和成本如何表述

- **已有能力。** TF-SELECTOR 已组合视觉描述、解说和响度，Valen 原生支持概率选择和分档评分。Matsuo 等也已在一场完整篮球比赛上用 YAMNet 声学事件粗筛，再用 Gemini 精看和剪辑。单凭“粗筛后精看”或“引入音量和概率分”不足以支撑首创。另有使用 SVHighlights 标签监督训练的音视频融合 GRU，使用自建视频划分，其成绩应列为另一种训练条件。[TF-SELECTOR](https://arxiv.org/html/2606.06926v2#S4) · [Valen 接口](https://valen-team.github.io/docs/valen/) · [Matsuo 等，JSAI 2026](https://doi.org/10.11517/pjsai.JSAI2026.0_1YinA10) · [监督音频研究的训练协议](https://arxiv.org/html/2609.17923v1#S4.SS2)
- **本工作实际多做的一步。** 全场 256 个原生时间格先经 Valen Direct 评分，融合廉价的两秒响度线索，提名六个峰。每个峰取五个原生格，用全场概览、六张局部帧和时段内解说，联合判断事件贡献及证据是否充分。通过门槛的判断以有界偏移写回对应格，池外仍保留初分与音量，输出整场两秒曲线。在 318 场，六个候选的时间并集覆盖 11.53% 的格，触及 22.54% 的标注高光。这同时解释了有限复评可以改进排序、也仍会漏掉大量高光。[冻结方法](artifacts/highlightjev_svh_mean6_factorial_2026-12-01/detection_freeze.json) · [候选覆盖与误差归因](artifacts/highlightjev_svh318_error_attribution_2026-12-02/report.md)
- **成本边界。** 每场六次指新增的局部复评，318 场对应 1,908 个事件。全场初评另有 81,408 个原生格评分，还使用已发布的音量与转写。Qwen 替换版逐段处理共 76,304 段，其中 2,216 个空描述回退。不同模型的一次评分计算量不同，这些计数只支持“局部预算固定”。要写“端到端更便宜”，须同机计入解码、全场初评、转写或缓存生成、局部帧及推理时间，并分别列冷启动与复用成本。[候选与推理记录](artifacts/highlightjev_svh318_error_attribution_2026-12-02/report.md) · [已完成的同帧预算与成本对照](artifacts/highlightjev_svh_budget_baselines_2026-11-30/report.md)

**论文可用表述。** 在小时级体育转播中，融合全场初分与响度后，每场仅对六个候选补充局部视觉和解说判断。这组补充判断在固定 318 场改善了整场排序和高光格覆盖；在后加入的不同源比赛上，改善最明确的是首位命中。下一项最有区分力的对照是固定同一初分、每场同样六次判断、同样局部帧数和写回规则，只更换提名方式（全场峰值、单独音量或等时距），同时记录成本。已有 201 场固定六席的消融和 0–6 次纯视觉预算回放可作对照起点。[提名与解说的 2×2 消融](artifacts/highlightjev_svh_mean6_factorial_2026-12-01/evaluation/report.md) · [既有预算曲线](artifacts/highlightjev_svh_budget_baselines_2026-11-30/budget_curve/report.md)

## 本地复算

在项目根运行以下命令，将新复算与封存数据逐项核对。四种本地方法共 1,272 条逐场结果，原论文的引用值和数学界单独保存。

```bash
CUDA_VISIBLE_DEVICES='' PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src \
  $HIGHLIGHTJEV_LEGACY_ROOT/env/inference/bin/python diagnostics/svh_strong_baselines_318.py
```
