# QV20单信息维优化：关键事实提示与措辞对照协议

版本：`QV_INFORMATION40_20261116_V1`。目标是在固定开发集上检验一个单价值维度能否独立超过原单query，先隔离单维评分能力，不叠加融合或上下文权重。用户本轮要求先优化到至少某个价值维度mAP超过单query；本次采用有界的40次TG试验，不复用或重置旧预算。

## 已有结果和本轮范围

原Mr.HiSum20结果维mAP50为66.7594，已经高于单query64.6667；mAP15为26.4492对25.8622，F1为37.8031对36.9142。这是已观察开发集结果，直接复用，不新增Mr.HiSum推理。

QV原五维单独mAP均未超过原单query51.9767；已有短动作50.2734也未超过，旧条件不重跑。本轮完整沿用原QV20的20个query、6条源视频，顺序不变，不依据AP筛选或为个例定制提示词。来源为`tg_m2m4_qv20_mr20_20261114_v1`中的全部QV条目。

## 唯一研究改动与两个新条件

每条原请求保留同一英文原文和同一视觉证据限制。

1. `query_control`：`Locate moments satisfying the user request <原query>.` 加原视觉限制句，只重述任务。用于检查措辞变化本身的影响。
2. `information_keyfacts`：在上述任务句与视觉限制之间加入统一的信息价值标准：

> The moment reveals a key fact, explanation, demonstration step, or result relevant to the requested event, helping the viewer understand that event. The requested subject and defining details must be visibly established. A person talking, text appearing, or a scene being named alone is not sufficient.

两组相同的视觉限制：`Use only visible sampled evidence; do not infer unheard audio or unobserved actions.`

这是“围绕原请求揭示关键事实”的信息维适配，区别于原M2/M4的通用独立观看收益定义。它不是五维综合评分，不生成理由，也不是将原query重新命名为价值：必须同时与原query和删除信息价值句的措辞对照比较。增加的语义条件与文本长度无法完全拆开，应报告这一限制。

## 固定项

VideoJev-4B与官方Cached、原模型/代码版本、原RGB和真实PTS、2fps/最多512帧、16,384视觉token预算、24,576上下文上限、原TG时间网格、原生概率到QV2秒分数的投影及原三标注者VeryGood mAP/Hit@1全部保持不变。

每条两次正式TG，共享原全片前缀；第一题构建缓存，第二题命中。约束`queries=2, misses=1, hits=1, evictions=0`；不追加fresh、预热、复核或重试。继续不声称Cached与fresh严格等价。没有QA权重判断、视频字幕生成、音频、L2/L3、融合、阈值搜索或选片器修改。

CPU审查通过并冻结源码、40个问题、token合同、输入和旧结果哈希后启动。旧GPU缓存已释放，恢复同一像素并重新编码的成本计入本轮。

## 评价、成功门槛与停止规则

- 旧单query、原信息维、等权/max指标必须精确重建；旧短动作仅作已完成研究记录，不新增调用。
- 两worker退出后，先冻结新预测，再读标签；既有标签和结果已经被观察过，明确属于开发pilot。
- 主比较为信息维减原单query，以及信息维减措辞对照；原信息维为提示修订参考。按6条源视频聚类bootstrap，seed42、10,000次，保留完整20条分母及升/降/平数量。
- 信息维mAP点估计必须同时超过原单query和措辞对照，才满足本轮“单维候选有改善”的初步目标；仅超过原query而不超过措辞对照，不归因为价值增益。
- 即使两个点估计都提高，区间跨0或没有独立未见源视频验证时，不声称稳定泛化。输出所有条件和负结果，不在本轮继续改词直到获得正向数值。
- 发生输入/模型版本/缓存/概率契约错误、OOM、300秒无进展或资源上限即停止，零重试。未完成样本保留旧对照，新条件按0贡献进入20条分母，原失败和部分响应保留。

## 独立成本边界

正式TG上限40次（20×2），故障追加0次；旧对照模型调用0次，新Mr.HiSum调用0次。逻辑输入token绝对上限983,040，CPU准备后冻结精确额度；生成token0。

最多两个worker启动、同时最多两张确认空闲GPU；每个worker最多20次请求、600秒生命周期，累计最多1,200 GPU秒。最多4个CPU像素恢复进程、3,600秒准备和排队上限，空闲盘底线30GiB。不干预其他任务。

原上下文权重200次、原表达160次以及其他历史账本分别保留，不转移剩余额度，不重跑已完成模型结果。本轮不推送。

## 产物

- 运行：`$HIGHLIGHTJEV_ROOT/runs/tg_qv_information40_20261116_v1`。
- 实现：`src/highlightjev/tg_qv_information.py`、`src/highlightjev/qv_information_analysis.py`。
- 报告：`docs/highlightjev_qv_information40_results_2026-11-16.md`。
- 归档：`docs/artifacts/highlightjev_qv_information40_2026-11-16/`；包含源码、原始概率、所有输入/对照哈希、精确问题、账本和退出收据。
