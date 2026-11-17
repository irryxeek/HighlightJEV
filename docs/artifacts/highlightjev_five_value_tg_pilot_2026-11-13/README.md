# 五维 TG 小规模测试归档

QV 固定20查询（6个来源视频）＋Mr.HiSum固定20视频，40/40成功。三组指标、逐维诊断与完整配对区间见 `results.json`；人类可读报告见 [结果报告](../../highlightjev_five_value_tg_pilot_results_2026-11-13.md)。

- `scope.json` / `PROTOCOL.md`：样本、五维查询、原输入与选片器、独立预算。
- `frozen_run_without_pixels.tar.gz`：本轮源码快照、全部输入契约、五条原始概率曲线及max导出、600次调用账本、缓存验证和退出收据。未包含视频、像素数组、模型权重或环境依赖。
- `post_run_verification.json`：40条完成、两个worker正常退出、447个旧文件未变，旧对照未重跑。
- `manifest.json`：归档前原文件及导出件SHA256。旧对照仍保留在原运行目录，完整旧路径和哈希见 `prior_predictions.json`。

本归档不改变实验条件、预测和失败分母；没有新增模型调用或推送。
