# QVHighlights 原生 TG 全量：执行记录

2026-11-13 用户要求“用TG模式测一下qv全量”。已完成 CPU 审查与源码冻结，并启动后台推理。

- 范围：完整 val 1,550 查询，复用 TG20，新增 1,530 查询。首轮健康检查已见 94/1,550 条完整预测（新完成 74）。
- GPU：0、1、2、3，四个独立分片；监督器 PID 48636，worker PID 48726／48744／48757／48782。
- 23 项相关 CPU 测试通过，新增文件 Ruff 通过；4 条首样本和 1 条尾段修复样本的 RGB、像素、采样位置、真实 PTS 与旧输入一致。
- 1,550 条 token 契约已固定；完整新增 4,590 次尝试的逻辑 token 精确预计为 80,483,781，硬上限 112,803,840。旧20条成本单独保留。
- 当前首批调用无失败，四个 worker 正常前进；未修改旧预测、未重新执行已完成 TG20。
- 每视频仅原 query 的一次正式 TG，另含未缓存参考和 Cached 复问。未加入五维提示、L2/L3或回看。
- 后台监督器会在所有 worker 退出后自动进行 CPU 评价，保存完整分母结果、定位和高光指标、源视频配对区间与账本。

## 文件

- [冻结协议](highlightjev_tg_full_qv_protocol_2026-11-13.md)
- [启动与输入审查材料](artifacts/highlightjev_tg_full_qv_2026-11-13/startup_health.json)
- [运行器](../src/highlightjev/tg_full.py)
- 运行目录：`$HIGHLIGHTJEV_ROOT/runs/tg_full_qv1550_20261113_v1`
- 实时状态：`status.json`；逐分片：`shard_0` 至 `shard_3`；最终：`results.json`、`REPORT.md`、`complete.json`。

此处保留启动时快照。运行现已完成1,550/1,550，最终成绩与CPU评价修复见[全量结果报告](highlightjev_tg_full_qv_results_2026-11-13.md)。
