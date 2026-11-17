# 官方 Cached 与 L1–L2–L3 功能审计包

本目录对应 2026-11-12 官方 `eating_spaghetti.mp4`（10 秒）功能测试，不是数据集精度实验。

- `protocol.json`：运行前固定的源码、模型、输入哈希和独立上限。
- `input.json`、`l1_questions.json`、`l1_input_contract.json`：完整时间轴、实际 PTS、题目与 token 契约。
- `source_snapshot/`、`model_manifest.json`、`runtime_versions.json`：此次真实执行的源码和环境来源。
- `requests.jsonl`：每次 forward 前的 `started` 与完成记录；31 个问题全部完成。包括一次独立完整前向与一次缓存重问。
- `cache_validation.json`、`cache_stats.json`：官方前缀命中、问题隔离和数值差异。
- `l1*.json`、`l2.json`、`l3.json`、`selections.json`：分数、合并、双向比较、预算区间。
- `exit_receipt.json`、`audit_summary.json`：成功运行与本次开发合计成本。
- `initialization_failure/`：首次 QA 前日志序列化故障，0 QA、16.20 GPU 秒，原记录保留。
- `cpu_tests.txt`、`lint.txt`：25 项 CPU 测试与代码检查。

完整像素数组、权重和原运行目录保留在 `/ssd/linyifei/highlightjev/`。本次三层输出均为 `[6,9)` 与 `[9,10)`，合计 4 秒，不据此主张模块收益。
