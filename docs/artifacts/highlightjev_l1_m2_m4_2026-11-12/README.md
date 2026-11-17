# M2/M4 提示词实验审计包

固定 QV20 与 Mr.HiSum10；30/30 完成。V1 停机及 V2 Cached 续跑均保留。累计 8,103 次尝试、8,100 次成功、3 条旧中断请求显式恢复。

- `results.json`：完整新版与历史 REZE 指标。
- `prompt_comparison.json`：新版与原 L1 的配对差值。
- `continuation_audit.json`：账本、未知、哈希与概率重放。
- `predecessor_v1/`：原始失败、分片退出、旧账本、源码。
- `cases/`：30 条 L1 概率、稠密输出、输入元数据、压缩问题与契约。
- `shard_*/requests.jsonl.gz`：V2 账本，无损 gzip；原文 SHA 见审计。
- `source_snapshot/` 与 `cpu_tests/`：冻结推理源码及 CPU 测试。

像素和权重留在原 SSD 路径，未纳入发布包。未缓存差异仍存在；不得将首题复问一致解读为所有题目跨路径等价。
