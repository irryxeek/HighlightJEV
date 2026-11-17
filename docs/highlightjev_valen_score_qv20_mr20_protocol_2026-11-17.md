# Valen-Decision-1.5-4B 五维 score 小规模测试协议

日期：2026-11-17。用户授权：使用 Valen-Decision-1.5-4B，按五维方法用 score 头，在 QV 与 Mr.HiSum 小规模测试。本轮只测试 L1 全时间轴评分。

## 样本与对照

沿用已完成五维 TG 实验的完整固定清单：QVHighlights val 20 条查询、Mr.HiSum 可用 test 的前 20 条视频；清单来源为 `/ssd/linyifei/highlightjev/runs/tg_value_qv20_mr20_20261113_v1/scope.json`。不按分数、GT 或成败重选。均为已查看过的开发子集；QV 多条 query 可能来自同一源视频，配对区间按源视频聚类。

旧 VideoJev 五维 QA、单 query TG、五维 TG max 的逐条结果直接复用，不重跑、不覆盖。结果不作为全量、未见测试或单独更换输出头的因果证据。

## 五维评分与输入

- 固定 outcome、information、affect、kinetic、sensory 五维，使用既有 `prompts.ANCHORS` 六级描述。QV 明确保留原 query 的相关性限制；Mr.HiSum 使用通用高光目标，不构造人工内容 query。
- 全时间轴划分为 3 秒窗口，末窗保留真实剩余时长。每窗口五个原生 `type=score` 问题；每维返回六档概率及零起始期望分 `sum(i*p_i)`，范围 0–5。保存原始响应，不生成理由或评分文本。
- 原生 score 为有序数值等级，**不把 U 填成第七档**；本轮没有显式未知判定。概率分散、低置信度及同分均允许，不能把它们事后等同于未知或零分。
- 完整复用旧 2fps／最多 512 帧的时间选择，逐条核对原始 RGB 与真实 PTS 哈希。为了保留 Valen 原生 16,384 上下文上限，视觉预算改为 8,192 token；由原生处理器降空间分辨率，保留所有旧帧。时间文字使用原生 Qwen3VL 成对名义采样时间格式，真实 PTS 单独保存核验。
- 使用官方 shared_state：按时间顺序每次最多放三个窗口，每个窗口五题完整保留；CPU 按输入长度确定是否缩小到两个或一个窗口。分组在模型调用前冻结。题目共享上下文可能相互影响，不宣称与单题执行数值等价。
- 保留官方注意力模式、训练过的 Mixer 决策头与权重，BF16 基座、FP32 决策头、temperature=1。仅缓存 CPU 预处理张量，没有自定义模型 KV 缓存。模型修订固定为 `9b0cacc976d7fb72f252ee1adb1564f5f15e462c`。

## 融合与评价

主结果：每窗口五维期望分取最大值；次结果：等权平均。两者先在 3 秒窗口融合，再按重叠时长投影到 QV 2 秒／Mr.HiSum 1 秒网格。报告单维诊断，但不从中挑出最好维度替代主结果，也不拟合新权重。

QV 使用原 VeryGood mAP、Hit@1；Mr.HiSum 使用原 mAP50、mAP15、摘要 F1，保持原 KTS、15% 背包和端点规则。失败或未完成视频在完整 20/20 分母中计零指标信用，单独列出技术失败，不能伪装成模型零分。所有 GPU worker 退出、预测哈希冻结后，独立 CPU 进程读取 GT。

## 执行与核验

运行目录：`/ssd/linyifei/highlightjev/runs/valen_score_qv20_mr20_20261117_v1`。

先完成 CPU 输入、评分导出及评价依赖检查；模型文件、输入、逐组问题/ID/segment 哈希和源码冻结后启动。先启动第一 worker，收到第一组合法正式输出后再启动其余 worker。最多四个独立 worker，占用实际空闲 GPU；每 worker 生命周期最多 7,200 秒、累计最多 28,800 GPU 秒；900 秒无进展停止所属 worker，排队最多 7,200 秒。零自动重试、不启动旧实验、不推送。

正式 readout 数固定为 2,309 个窗口 × 5 = **11,545**。CPU 完整分组已确定 **780 次 forward、10,109,935 逻辑输入 token**，并写入 `cpu_complete.json`、`scope.json` 与 `freeze.json` 作为本轮独立上限；最大单组 14,017 token。生成 token 为 0。旧 QV、TVSum、Direct、verifier 账本不转移、不清零。

停止与失败保留：输入或源码哈希改变、缺失权重、加载不严格、超上下文、OOM、非有限概率、输出与六档期望不符时停止该 worker并保留响应、账本和后续未完成样本。同分、低分和指标下降属于科学结果，不能触发调提示或重跑。

## 解释边界

相比 VideoJev，改变了 checkpoint、tokenizer/模板、输出接口、未知选项、问题共享上下文及空间分辨率。该实验回答“此 Valen 五维 score 适配是否有效”，不能回答“仅换 score 头是否改善”。摘要 F1 还受分数分布与选片器交互影响。

官方依据：[Transformers 接口](https://valen-team.github.io/docs/valen/quickstart/)、[共享问题执行](https://valen-team.github.io/docs/valen/qwen-shared-state/)、[原生 score 解释](https://valen-team.github.io/cookbook/local-inference/)。实际执行以已检查并冻结的本地发布源码为准。
