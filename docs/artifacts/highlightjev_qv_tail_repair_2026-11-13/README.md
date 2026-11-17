# QV 26 条末尾时间域修复审计

本包是 2026-11-13 的诊断、CPU 准备和队列快照，不是已完成的新实验结果。

- `frozen_failed_cases.json`：全部 26 条原始零调用失败，不按标签或 AP 筛选。
- `original_failures/`：原失败记录副本；原文件未覆盖。
- `video_audits/`、`audit_summary.json`：全帧解码、PTS、媒体哈希、原生片段覆盖检查。
- `cpu_preparation.json`、`cpu_review.json`、`cpu_question_identity.json`：26 条真实输入与 15 项 CPU 测试。
- `scope.json`、`preparation.json`：失败补齐范围、上限、源码/输入/模型哈希；无 M2/M4、L2/L3。
- `queue_*`、`status_at_publication_preparation.json`：单次启动的 CPU 等待器；快照时未分配 GPU。

动态状态与后续结果以 `$HIGHLIGHTJEV_ROOT/runs/l1_qv_tail_repair26_20261113_v1/` 为准。原全量任务继续运行。已完成预测的完整逐文件保护清单保存在该目录的 `preserved_predictions.json`，其哈希写入 `preparation.json`。不发布临时像素、模型权重或持续增长的请求账本。
