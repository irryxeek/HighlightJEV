# Valen 五维 score 小规模测试：执行记录

原固定 QV20 + Mr.HiSum20，2026-11-17 启动。新模型权重已下载并冻结；60项相关CPU回归通过，40条原始RGB及PTS均与旧清单一致。

正式范围：780次forward、11,545个score读出、10,109,935逻辑输入token。最多四个worker、零自动重试；每worker最多7,200秒，累计28,800 GPU秒为故障保护上限，并非预计运行时长。

先在GPU0完成首个正式批次检查，再启动GPU1–3；旧实验只读复用。后台监督器负责所属worker超时、退出收据和CPU自动评价。

运行目录：`/ssd/linyifei/highlightjev/runs/valen_score_qv20_mr20_20261117_v1`。实时进度以 `shard_*/status.json`、`requests.jsonl` 和退出收据为准，本文启动记录不等同于完成。

结果预定路径：`docs/highlightjev_valen_score_qv20_mr20_results_2026-11-17.md`。模型与原始数据不加入Git。

## 完成核验

40/40条完整，780/780次forward成功，11,545个score读出，零失败、零重试；四worker退出码均为0，CPU评价退出码0。

实际逻辑输入10,109,935 token，生成token为0；GPU累计生命周期1,411.9925秒（0.39222 GPUh）。607个旧实验受保护文件保持不变，冻结输入、源码及模型哈希一致。

[结果报告](highlightjev_valen_score_qv20_mr20_results_2026-11-17.md) · [完整核验收据](artifacts/highlightjev_valen_score_qv20_mr20_2026-11-17/verification_complete.json)。
