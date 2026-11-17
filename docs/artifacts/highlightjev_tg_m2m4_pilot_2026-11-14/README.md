# M2/M4五维TG固定40条实验产物

本轮40/40完成，零失败、零重试；输入、官方Cached、max融合及原选片器保持不变。

- 完整结果解释：[实验报告](../../highlightjev_tg_m2m4_pilot_results_2026-11-14.md)。
- 预先冻结方案：`PROTOCOL.md`、`scope.json`、`preparation.json`。
- 四组指标及逐维诊断：`results.json`；全40例长表：`per_case.csv`。
- 完整运行包：`complete_run_records.tar.gz`，含40条输入元数据、200条逐题契约、五维logit与概率、600次账本、全部源码快照和退出收据；不含权重、视频、临时像素或GT数据库。
- CPU验收：`cpu_review.json`、`cpu_contracts.json`、`preflight.json`。55项测试通过。
- 后验只读审计：`postrun_cpu_audit.json`、`audit_snapshot.py`；1121份旧文件未变，40例缓存复问误差为0，全部worker已退出。
- `prior_visual_observations.json`复用旧四例42帧助手抽查，不是新增人工标注。
- 本轮独立成本：正式200次、诊断400次；11,162,745逻辑输入token；612.2122 GPU秒。

原始运行目录：`$HIGHLIGHTJEV_ROOT/runs/tg_m2m4_qv20_mr20_20261114_v1`。
原三个对照预测未重跑。正式预测使用Cached；跨路径差异仅诊断。
