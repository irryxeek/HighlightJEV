# 原 L1 全量测试：启动与首批验证记录

## 当前状态

> 2026-11-13 推理优化续接：旧运行已在完整视频边界交接，最新状态见[优化与续跑报告](highlightjev_l1_inference_optimization_2026-11-13.md)。下文保留原启动快照。

2026-11-13 已按用户确认的“**只跑原 L1**”启动后台全量可用集测试。使用 VideoJev-4B 官方 Cached、原五维提示与评分方式；M2/M4、L2/L3 未运行。此文件是启动快照，**不是最终指标报告**。

| 范围 | 计划 |
|---|---:|
| QVHighlights val | 完整 1,550 查询，1,519 视频片段 |
| Mr.HiSum test | 全部可用 1,888 视频；官方共 2,000 |
| 旧 Mr.HiSum 原 L1 复用 | 10 视频／3,095 次成功调用 |
| 新推理视频／查询 | 3,428 |
| 新尝试上限 | 1,031,971，零自动重试 |
| GPU | 0、1、2、3，每张卡独立一个 4B worker |

Mr.HiSum 的109条未取得视频和3条时间对齐待核查视频继续单列，不伪造预测，也不称为官方2,000条完整成绩。QV20小样本来自train，与本轮val没有查询重叠，不复用到验证集。完整方法、边界和预算见[冻结协议](highlightjev_l1_full_protocol_2026-11-13.md)。

## 已完成的启动检查

- 44项CPU测试与Ruff通过；完整清单、原媒体、旧输入和预测哈希均已检查。原L1评分源码未修改。
- 四路首条视频预处理通过：各300帧，最大输入17,472 token，低于24,576上限。
- 16份Python源码已冻结，实际后台进程从独立快照运行。没有修改依赖、加载其他模型或占用旧实验额度。
- 3,438条历史REZE预测的原生时间网格长度均匹配，可用于同样本CPU参考评价；不是同模型消融。
- 启动快照中，**17条新视频已完成：QV14、Mr.HiSum3**；加上10条旧结果，共有27条完整预测。17条缓存首题复问最大概率差为0，无新增推理失败。
- 17份新临时像素已在结果和哈希核验完成后释放；原视频、历史像素、PTS、问题、概率和账本均保留。

跨未缓存路径差异继续独立记录，超过此前0.01门槛也不会据此停止本轮；缓存内复问、输入与源码检查仍是硬条件。此处没有声称Cached与未缓存输出等价。

## 后台运行与预计耗时

监督器PID为 `58831`；启动时0–3号卡均空闲，未干预4–7号卡的其他用户任务。按试跑速度估计，四卡约 **17–22小时**；每worker36小时、累计144 GPUh为硬上限，不是预计耗时。

后台运行不依赖当前SSH终端。逐视频保存完整结果和清理收据，逐请求记账；监督器检查停滞、GPU生命周期、磁盘边界和所属进程状态。出现硬错误只停止自身进程组，保留失败和已完成记录，不重复启动已完成运行。此版不承诺服务器重启后的自动重跑。

全部worker退出后，自动冻结预测并执行CPU评价，生成：

- QV：VeryGood mAP／Hit@1；按源视频聚类bootstrap。
- Mr.HiSum：mAP50／mAP15、次要摘要F1；单列完整可用1,888和本轮新增1,878。
- 同样本历史REZE参考、完整逐视频结果、输入失败、未知与跨路径诊断、调用和GPU成本。

尚未产生本轮完整指标，不把首批成功等同于精度验证通过。

## 实时入口与保留记录

正式运行目录：`$HIGHLIGHTJEV_ROOT/runs/l1_full_qv1550_mr1888_20261113_v2`。

```bash
cat $HIGHLIGHTJEV_ROOT/runs/l1_full_qv1550_mr1888_20261113_v2/status.json
```

`shard_*/requests.jsonl` 为持续增长的原始调用账本；`cases/` 保存逐视频结果；`inputs/` 保存输入契约及临时像素清理收据。最终结果为 `results.json`、`REPORT.md` 和 `complete.json`，当前是否完成以这些实时产物为准。

- [启动审计包](artifacts/highlightjev_l1_full_2026-11-13/README.md)
- [首批完整性快照](artifacts/highlightjev_l1_full_2026-11-13/startup_verification.json)、[全量清单](artifacts/highlightjev_l1_full_2026-11-13/scope.json)、[未覆盖媒体](artifacts/highlightjev_l1_full_2026-11-13/excluded_media.json)
- [源码冻结](artifacts/highlightjev_l1_full_2026-11-13/preparation.json)、[旧缓存校验重算](artifacts/highlightjev_l1_full_2026-11-13/reused_cache_diagnostics.json)

初始CPU准备v1中的JSON列表／Python元组误比较已修复，失败和旧源码继续保留；该阶段模型调用、GPU分配和worker启动均为0。正式推理仅在v2启动一次。本轮文档和代码已同步到研究与Git工作区，未提交或推送。
