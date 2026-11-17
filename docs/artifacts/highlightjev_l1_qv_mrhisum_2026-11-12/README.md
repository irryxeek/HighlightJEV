# L1 QV20 / Mr.HiSum10 审计包

[结果报告](../../highlightjev_l1_qv_mrhisum_results_2026-11-12.md)与[协议](../../highlightjev_l1_qv_mrhisum_protocol_2026-11-12.md)说明范围与解释边界。

- `results.json`：完整 30 条指标、历史 REZE 同样本对照与配对区间。
- `audit_summary.json`：调用、资源、未知分布、源码及账本哈希。
- `scope.json` / `input_audit.json`：固定样本、模型、提示规模、PTS、尾部缺口与 CPU 检查。
- `cases/<case>/`：每条完整 L1 五维概率、稠密分数、输入元数据、缓存校验与完成收据。
- `shard_*/requests.jsonl.gz`：完整原始账本的无损 gzip 副本；解压后哈希与审计字段一致。模型只输出分类概率，没有生成理由。
- `source_snapshot/`：本轮推理与评价的冻结源码。
- `cpu_preparation_v1/`：零新增模型调用的原 CPU 准备失败、旧协议和源码；v2 按哈希复用 27 条准备输入。
- `evaluation.log.txt` / `evaluation_v2.log.txt`：首次 CPU 评价缺 h5py 路径及修复后的成功评价，未重跑推理。

权重与像素数组留在 SSD。`preparation.json` 保留这些大文件的哈希；该文件中的路径相对于原运行目录，不表示文件已全部复制到此小型审计包。
