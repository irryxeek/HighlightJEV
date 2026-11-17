# QV20／Mr.HiSum20上下文加权：执行收据

- 范围：此前固定QV20和Mr.HiSum20，分别100次全片重要性QA。QV实际为6条源视频的20个query，Mr.HiSum为20条视频；本轮不是全量测试。
- 运行：`$HIGHLIGHTJEV_ROOT/runs/tg_context_qv20_mr20_20261116_v1`。
- 唯一新增条件：相同全片视觉上下文和原query产生五维重要性权重，融合已有M2/M4五维TG曲线。沿用SVHighlights的0–5＋U、条件期望、归一化和任一维未知时整条等权回退规则。
- 输入：40条全部恢复原像素、真实PTS和视频前缀并核验一致；未生成全文背景描述，未新增采样、音频、记忆、L2/L3。原TG时间格、QV2秒/Mr.HiSum1秒投影和原摘要选片器不变。
- CPU验证：46项测试通过、ruff通过；全部旧逐条指标在1e-8误差内复现。
- GPU执行：200/200次成功，零重试、零新TG调用、零旧对照重跑。逻辑输入token为3,427,910，低于独立上限4,915,200；生成token为0。Cached逻辑输入token包含重复前缀长度，不表示重复执行了相同编码量。
- 生命周期：GPU 0的QV worker 101.601619秒，GPU 1的Mr.HiSum worker 110.118143秒；累计211.719762 GPU秒（0.0588110451 GPUh），低于1800秒上限。两个worker均退出0，GPU已释放，没有所属worker残留。
- 每条缓存：5次正式QA、1次miss、4次hit、0次eviction；没有额外fresh、预热、重复推理。
- 回退：QV2/20、Mr.HiSum3/20因未知回退为旧等权曲线，这是协议定义的有效结果，非技术失败；40条全部进入指标分母。
- 旧产物：1,582个受保护文件哈希不变；旧账本不追加、不重置、不转移额度。
- 旧成本分别保存在`results.json`的`prior_costs_separate`及旧运行账本中；本次200次QA单独记账。

## 源码冻结与版本核对

GPU启动前，发现当前`tg_fusion_analysis.py`与较早M2/M4源码快照不同；差异涉及对照校验和报告功能，`mean_fusion`函数AST一致。当前文件与已执行的SVHighlights加权及均值分析快照完全一致，因此明确绑定该已执行版本；原模型后端、输入和TG源码仍绑定原M2/M4版本，没有添加跳过检查参数。

核对结论、各版本哈希、零模型调用时点保存在`source_alignment_review.json`；修订前后的CPU测试日志均保留。绑定修订后重新通过CPU审查，再冻结源码并启动worker。这项准备问题没有消耗模型尝试，也没有被从历史记录中删除。

- 准备清单SHA256：`25c1443124a9107d30e129e45ea7af39448d853f9236dc118ad696e4243c8cb6`。
- 结果SHA256：`2e54e9f0d63cec286ad184604771c35b40e867ba270c3a7f8b80dc2bf090fab8`。
- 原自动报告SHA256：`7a755260d33280def3b41d1040a85e3fc7034ed2bdc3708da73fbc49a792ef7e`。
- `final_verification.json`核验输入、缓存、全部200个唯一问题、权重与融合来源、成本、旧文件、源码和退出状态。审计新增模型调用为0。

## 产物与解释边界

- 项目报告：`docs/highlightjev_qv_mr_context200_results_2026-11-16.md`；原自动报告另存运行目录`REPORT.md`，未修改原预测、指标或账本。
- 协议：`docs/highlightjev_qv_mr_context200_protocol_2026-11-16.md`。
- 归档：`docs/artifacts/highlightjev_qv_mr_context200_2026-11-16/`，保留问题、原始概率、权重、融合曲线、源码、输入契约、账本和收据。
- 每条权重与指标：`weights.csv`、`per_case.csv`、`cases/*/weights.json`、`cases/*/weighted_prediction.json`。
- 本轮是已看过结果的固定开发诊断；没有无视觉权重对照，不能证明权重变化单独来自视觉token。相对等权的主指标区间跨0，尚无稳定增益证据。
- 本轮未推送，未追加其他实验。
