# Valen 直接高光评分：固定 QV20 / Mr.HiSum20 对照协议

日期：2026-11-17。用户要求“直接对是否 highlight 进行评分试试”。本轮执行一个新条件：每个窗口直接输出整体高光程度，不再分别输出五维评分并融合。旧 Valen 五维结果作为冻结对照，不重跑。

## 固定样本与输入

- 完整沿用 `valen_score_qv20_mr20_20261117_v1/scope.json` 的 QVHighlights val 20 条 query 与 Mr.HiSum test 可用清单前 20 条视频，原顺序、分片、query 与完整分母不变。QV 只有 6 个源视频；均为已查看过的开发子集，不是未见测试。
- 原样复制前一轮所有 CPU `base.pt` 和 `input.json`，逐文件核验 SHA256。因此实际处理后的像素、输入帧、PTS、视频上下文和视觉 token 完全一致；本轮不重新解码或采样。
- 保留 2 fps／最多 512 帧，视觉上限 8,192 token、上下文上限 16,384 token；使用相同 3 秒窗口及真实末窗。严格复用旧前向分组，每组最多 3 窗口，不能因提示变短而重新打包。
- 同一 Valen-Decision-1.5-4B 权重，修订 `9b0cacc976d7fb72f252ee1adb1564f5f15e462c`；原生 shared_state、BF16 backbone、FP32 score 头、temperature=1，保持原注意力实现。无训练、记忆、回看或候选筛选。

## 新条件：一个整体高光问题

每窗只问一次：`How strongly does this interval qualify as a highlight worth retaining? Judge its overall highlight value directly. Select one level.`

继承原全视频背景、只判断目标时间区间、不推断不可听音频、允许同分的共同指令。QV 继续绑定原 query，不相关内容为 0；Mr.HiSum 不添加虚构内容 query。模型不接收 GT、旧分数或排名。

| 等级 | 原始英文标准 |
|---|---|
| 0 | Not a highlight; no contribution to retaining this interval. |
| 1 | Very little highlight value; little is lost by omitting this interval. |
| 2 | Some highlight value; an optional supporting moment. |
| 3 | A clear highlight worth retaining. |
| 4 | A strong highlight, among the most worthwhile moments in the video. |
| 5 | An essential highlight; a core moment to retain in this video. |

用原生 `type=score` 输出六档概率及期望 `sum(i*p_i)`，保存原始响应。没有第七个 U 档；没有生成理由或思维链。分数是有序等级的期望，**不是经过校准的“高光概率”**，不另外拟合二分类阈值。

## 导出与评价

每窗的单个分数直接按重叠时长投影到 QV 2 秒／Mr.HiSum 1 秒网格，不取五维 max/mean。主比较为新直接评分与旧 Valen 五维 max，次比较为旧五维 mean；旧 VideoJev QA5/TG 仅列背景参照，不用于挑选样本、调提示或选最佳新条件。

QV 报告 VeryGood mAP、Hit@1；Mr.HiSum 报告 mAP50、mAP15、摘要 F1，保持原 KTS、15% 背包、端点与 tie 处理。所有 worker 退出、预测哈希冻结后，独立 CPU 进程按既有评价绑定读取 GT。失败/未完成条目保留在各 20 条分母，按零指标信用统计，同时单列技术失败；不能填成伪造的模型零分。

报告逐条差值、源视频聚类的 10,000 次配对 bootstrap（seed=42）、同分/常数诊断、时间与调用成本。小规模波动不解释为普遍收益。

## 调用、冻结与停止

运行目录：`$HIGHLIGHTJEV_LEGACY_ROOT/runs/valen_highlight_qv20_mr20_20261117_v1`。完整输入准备后冻结模型、源码、scope、逐组问题、输入 ID 和 segment 哈希。

严格沿用 **780 次 forward**，每窗口一个 readout，共 **2,309 个 readout**（旧五维为 11,545）。CPU 完整编译确认逻辑输入总数 **7,859,055 token**、最大单组 **11,419 token**，生成 token 为 0。上述精确上限记录在 `cpu_complete.json`、`scope.json` 与 `freeze.json`，在首次推理前冻结，不凭估算放宽。

本轮独立记账。最多四个 worker、同时四张确实空闲的 GPU；单 worker 生命周期上限 7,200 秒，累计上限 28,800 GPU 秒，900 秒无进展停止所属 worker，排队上限 7,200 秒，零重试。先启动一个 worker，第一组正式输出合法后启动其余三个。输入/权重/源码不一致、非严格加载、OOM、超上下文、概率不合法或导出覆盖不足则停止对应 worker，保留失败和未完成分母。模型同分、低分、科学指标下降均不是调参重跑理由。旧实验账本与预测不修改、不挪用，不推送。

## 可支持的结论

可以检验在相同模型、视觉输入及时间窗口下，**直接整体高光评分**是否优于现有**五维分解加融合**。题目标准、问题数量、文本长度、共享问题上下文和融合方式共同改变，因此不能把差异单独归因于“去掉 max”“五维价值无效”或二分类理解能力。这一轮是高光评分对照，不包含自主生成 grounding 边界。
