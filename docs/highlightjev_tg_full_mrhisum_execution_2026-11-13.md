# VideoJev-4B TG 概率评分：Mr.HiSum 全量启动记录

记录时间：2026-11-13T17:52:25+08:00。这是启动时快照，不是最终结果。

## 本轮范围与方法

用户要求将QV的TG概率评分方法用于Mr.HiSum。已冻结全部可用测试 **1,888/2,000** 条；103条源不可用、4条网络受限、2条需要认证、3条时间轴待审查保留原记录。

固定统一请求`Highlight of this video.`，官方Cached、原VideoJev-4B及L1的2fps/最多512帧像素。一次正式TG得到全片独立概率，按真实覆盖投影至1秒，再由原评价器按5秒聚合计算mAP50/mAP15。最终解码区间不参与HD分数，不计算query grounding指标；摘要F1为次要指标。

## 准备与实时核验

- 1,888条题目契约通过，最长21,133 token，低于24,576上限。
- 四分片首条与按元数据选定最长视频，共5条像素/PTS重建与原L1完全一致；后续逐视频调用前继续验证。
- 42项相关CPU测试与Ruff通过；原生指标合成数据检查通过，未在准备阶段读取新的真实标签评价。
- 原生模型/缓存/请求账本实现不变；共享运行器仅适配独立验证器、1秒目标网格和数据集调度入口。
- 源码、输入、协议和模型哈希已冻结，独占启动监督器PID为25607。
- GPU 0–3各运行一个worker，每片472条；此记录时已经完成 **52/1888** 条。4–7上的其他任务未受影响。

## 独立预算与自动收尾

正式1,888次、缓存诊断3,776次，共最多5,664次尝试，零重试。逻辑输入token上限139,198,464，CPU确定完整执行量为108,760,821；自回归生成token为0。最多四个worker、每个7,200秒，累计28,800 GPU秒。旧QV、L1、REZE及其他历史成本未重置、未转移。

监督器会等待所有GPU worker退出，冻结预测，自动CPU评价，再将完整结果保存为运行目录的`results.json`、`REPORT.md`、`complete.json`。完整1,888分母保留失败；112条不可用另列。评价复用L1、REZE及Constant曲线，重新计算并核对旧指标；视频级配对bootstrap 10,000次、seed42。

运行目录：`$HIGHLIGHTJEV_ROOT/runs/tg_full_mr1888_20261113_v1`。权威实时状态为其`status.json`及各`shard_*/progress.json`，本文件与artifact中的startup快照不会冒充最终结果。

## 文件

- [冻结协议](highlightjev_tg_full_mrhisum_protocol_2026-11-13.md)
- [CPU审查收据](artifacts/highlightjev_tg_full_mrhisum_2026-11-13/cpu_review.json)
- [输入契约汇总](artifacts/highlightjev_tg_full_mrhisum_2026-11-13/cpu_contracts.json)
- [源码与输入冻结清单](artifacts/highlightjev_tg_full_mrhisum_2026-11-13/preparation.json)
- [不可用清单](artifacts/highlightjev_tg_full_mrhisum_2026-11-13/excluded_media.json)

本轮未推送GitHub。当前尚无最终mAP，不据首批概率范围提前推断效果。

## 完成更新

推理与评价均已完成。首次CPU评价缺少h5py的失败及恢复过程已保留；模型预测未重跑。详见[最终结果报告](highlightjev_tg_full_mrhisum_results_2026-11-13.md)。
