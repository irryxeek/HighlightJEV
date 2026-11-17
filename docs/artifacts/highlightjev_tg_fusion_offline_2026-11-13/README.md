# 五维TG max诊断与mean离线对照

[完整分析报告](../../highlightjev_tg_fusion_offline_results_2026-11-13.md)及[协议](../../highlightjev_tg_fusion_offline_protocol_2026-11-13.md)。本轮使用全部固定QV20＋Mr.HiSum20的旧曲线，仅CPU计算，无新模型调用。

- `results.json`：完整均值指标、来源视频级配对区间及全部40条结果。
- `per_case.csv`：四种方法逐条对比及mean减max差值。
- `complete_cpu_analysis.tar.gz`：全部40条派生曲线、每个评价片段的五维概率、融合排名、GT诊断、max贡献来源、源码与验证。
- `visual_review/`：四个预先固定案例、42张原采样帧拼图、原RGB／PTS核验和助手审阅说明。未增加推理输入，非独立人工标注。
- `failed_cpu_v1/`：目录初始化失败及原源码／协议保留；零模型调用。v2只修正目录创建。
- `verification.json`：1,113个旧文件哈希不变，旧账本未改，17项CPU测试及Ruff通过。

这是探索性后处理对照，没有拟合融合权重、选择有利子集、修改选片器或推送。
