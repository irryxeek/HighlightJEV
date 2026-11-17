# 原五维 QA 全量上下文加权：执行记录

2026-11-17。已按用户“用五维加权QA在全量测试集上试验一下”的要求启动独立自动流程。

## 完成更新（2026-11-17）

本轮现已全部完成：QV 1,550/1,550，Mr.HiSum 1,888/1,888。新增 16,990 次重要性 QA 全成功、零失败、零重试；旧40组权重和全部局部评分直接复用。四个 worker 均退出0，CPU评价退出0，GPU生命周期合计19,889.043360秒（5.5247 GPUh）。本次复核已确认四个 worker PID 均不存在，结果/原始报告/归档/账本哈希一致。

[全量结果与结论](highlightjev_qa_weighted_full_results_2026-11-17.md)：QV加权mAP41.2609，未优于等权41.2627且低于max43.3941、TG45.9020；Mr加权mAP50为60.9555，相对max60.1635和等权60.6958有小幅配对收益，相对TG60.9408差异未确认。以下“当前状态”为启动时快照，保留作历史记录。

## 执行范围

- QV 完整验证集 1,550 条查询，包含已经修复的 26 条。
- Mr.HiSum 全部可用测试视频 1,888 条；官方 2,000 条尚缺 112 条。
- 复用全部原 0–5/U、3 秒窗口五维 QA 评分和单 query TG 预测；旧 QV20/Mr20 的 40 组视频级权重复用。
- 仅为剩余 3,398 条补充五维全局重要性判断，共 16,990 次正式选择题；无新局部 QA、TG、重试、额外诊断或推送。

## 已完成与当前状态

- 新运行器和 CPU 评价实现已完成，29 项契约测试通过，静态检查通过。
- 重要性问题、选项、权重规则、官方 Cached 适配与已执行版本源码一致。
- 后台监督进程已启动，初始 PID 为 `5790`，开始构建全量 CPU 输入契约；这不是推理完成或指标报告。
- 流程自动执行：CPU 问题/预算检查 → 原帧恢复预检 → 源码冻结 → 最多四张空闲 GPU 的独立 worker → CPU 融合与评价 → 保存报告。
- 启动检查时 0–3 号 GPU 空闲，4–7 号已被其他进程占用；运行前仍会复查空闲情况，不干预已有任务。

当前进度以运行目录的 `status.json`、各分片 `progress.json`、请求账本和退出收据为准。CPU 准备期间查看归档目录的 `pipeline_status.json` 与 `prepare.log`。不能将这份启动快照当作最终结果。

## 入口与产物

- [冻结协议](highlightjev_qa_weighted_full_protocol_2026-11-17.md)
- [CPU 审查收据](artifacts/highlightjev_qa_weighted_full_2026-11-17/v1/cpu_review.json)
- [后台启动收据](artifacts/highlightjev_qa_weighted_full_2026-11-17/v1/launch_receipt.json)
- [自动流程脚本](artifacts/highlightjev_qa_weighted_full_2026-11-17/v1/run_pipeline.py)
- 运行目录：`$HIGHLIGHTJEV_ROOT/runs/qa_context_full_qv1550_mr1888_20261117_v1`。
- 自动结果报告：`docs/highlightjev_qa_weighted_full_results_2026-11-17.md`，只在模型退出且评价完成后生成。

资源上限与故障处理以协议为准；已有结果、失败、输入和账本均保留。只有本轮成功产物对应的可重建临时像素会在核验后释放。
