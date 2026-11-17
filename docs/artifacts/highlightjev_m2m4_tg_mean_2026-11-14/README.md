# M2/M4五维TG mean/max离线对比

只复用2026-11-14 M2/M4的完整QV20/Mr.HiSum20输出，不是上一版提示词的融合实验。

- [解释报告](../../highlightjev_m2m4_tg_mean_results_2026-11-14.md)
- `results.json`：全部均值、配对区间、逐例指标、摘要掩码。
- `per_case.csv`：全40条长表。
- `input_freeze.json`：1792份旧文件哈希；`derived_freeze.json`：GT读取前冻结的派生曲线。
- `complete_cpu_analysis.tar.gz`：全部40条mean/max曲线、机械诊断、源码快照和收据。
- `verification.json`：10项CPU测试通过；原max和旧账本保持不变。

新增模型/API调用、实验token、GPU时间和模型worker均为0；CPU耗时8.55秒。
