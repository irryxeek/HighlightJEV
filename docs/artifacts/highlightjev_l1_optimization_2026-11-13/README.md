# 原 L1 推理优化审计包

本包保留完整视频边界交接、旧结果哈希、优化源码快照和 batch 4/8 失败验证。正式采用优化单题 Cached（batch=1），原 203 条完成结果不重跑，两条新验证视频正式结果继续复用。

- `handoff.json`、`preserved_results.json`：旧进程退出、无中断请求、完成结果与账本哈希。
- `scope.json`、`preparation.json`、`source_snapshot/`：原范围、输入/评分不变与本次源码冻结。
- `batch_validation.json`：固定两条输入完整 QA 的批量/单题概率对照及成本；批量结果未用于正式预测。
- `cpu_validation.json`、`tests/`：50 项 CPU 测试及新增状态隔离/续接记账测试。
- `launch.json`：新监督器启动信息；持续变化的实时状态在报告中指向的 SSD 运行目录。

不包含模型、原视频或临时像素。原始诊断概率账本留在运行目录，可按验证收据 SHA256 核验；完整数据集推理尚未结束。
