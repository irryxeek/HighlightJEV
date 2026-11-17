# VideoJev TG与五维QA：阶段实验汇总

## 测试了什么

- **原L1五维QA**：VideoJev-4B分别回答五个价值维度的0–5／未知问题，再聚合为片段分数。
- **TG概率评分**：同一4B模型直接输出全片各时段的相关性概率，再转换为HD时间网格。**当前TG没有使用五维价值判断。** QV输入原始query；Mr.HiSum使用统一请求`Highlight of this video.`。
- **REZE**：复用既有8B预测作为历史参照，模型及采样不同，不是严格单变量对照。

原L1与TG固定既有2fps/最多512帧视觉输入、官方Cached与模型权重。QA和TG的任务及输出机制不同，不能把差异单独归因于五维价值是否有效。

## 已完成结果（%）

| 数据集／指标 | REZE-8B | 五维QA-4B | TG-4B概率评分 |
|---|---:|---:|---:|
| QVHighlights：HD mAP | 42.99 | 43.39 | **45.90** |
| QVHighlights：Hit@1 | 71.68 | 69.10 | **75.94** |
| Mr.HiSum：mAP50 | 57.00 | 60.16 | **60.94** |
| Mr.HiSum：mAP15 | 23.90 | **28.86** | 28.73 |
| Mr.HiSum：摘要F1（次要） | 38.27 | **55.56** | 38.58 |

QV为完整val **1,550条查询**。Mr.HiSum为全部可用test **1,888条视频**，官方2,000条中112条原有缺失或输入问题单列；不是完整官方2,000条成绩。

## 当前判断

1. **TG在QV上的HD提升明确。** 相对QA，mAP +2.51、Hit@1 +6.84个百分点，配对区间均为正。
2. **TG在Mr.HiSum上优于历史REZE。** mAP50 +3.94、mAP15 +4.82个百分点，配对区间均为正。
3. **TG没有全面超过五维QA。** Mr.HiSum的mAP50只提高0.78个百分点；mAP15差异−0.13，区间跨0；摘要F1低16.98个百分点。
4. **HD评分和摘要选片需要分开解释。** mAP比较固定时间格的分数；F1还经过KTS分段与15%时长背包选择。Constant分数对照的F1为56.61，也提示不能把较高F1直接解释为更好的视觉价值判断。

当前未运行五维TG、L2/L3或新的Agent模块。全量CPU诊断已完成：纯比例缩放不改变摘要；保持TG排序、改用QA的片段分值分布，F1由38.58变为55.72。原大差距受到分布与选片器交互的强烈放大，不能全部报为五维理解收益；共同尺度下QA仍有较小的排序优势。这些派生选择不是新的模型预测或官方成绩。

## 原始报告

- [QV全量TG结果](highlightjev_tg_full_qv_results_2026-11-13.md)
- [Mr.HiSum全量可用集TG结果](highlightjev_tg_full_mrhisum_results_2026-11-13.md)
- [摘要F1诊断协议](highlightjev_mrhisum_summary_diagnosis_protocol_2026-11-13.md)
- [摘要F1诊断结果](highlightjev_mrhisum_summary_diagnosis_results_2026-11-13.md)
