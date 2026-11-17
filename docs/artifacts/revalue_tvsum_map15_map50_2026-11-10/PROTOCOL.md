# TVSum mAP15 / mAP50 补充评价协议 v1

用户请求：也计算一下 mAP15 和 mAP50。仅使用既有完整预测和既有标注做 CPU 计算；不修改预测、选片、旧报告、失败记录或账本，不启动推理，不推送。SVHighlights 新实验继续暂停。

## 固定范围与分组

1. 记忆组：原固定 40 视频，B0、D-1fps、F、FV、FV-read、F-local、FV-local；native 为主，原 rank-faithful 导出为敏感性。
2. 核验组：同 40 视频，F-local、普通 C、旧 V15、修复 V15；沿用原 slot-rank 主导出与 native-score-swap 辅助导出。不得把两个导出下的 F-local 混为同一完整排序分数。
3. 补充评分组：已完成的全 50 视频 REZE-8B、context-8B、revised-8B、context-27B、revised-27B；单列全 50、原 dev10、新条件 new40。原 new40 恰为上述 40 视频，仍为已用开发视频。
4. 完整清单及来源在 source_manifest.json 中冻结。原 10/30 子集也按旧清单分别报告，不按新指标选子集。所有预存回退保留，不能剔除 invalid 对应的视频。

## 指标的确定定义

- 使用原 TVSum **2 秒网格**；预测与标注逐格精确匹配，不重新平滑、补帧、分段或插值。不是 Mr.HiSum 的 5 秒协议。
- **主 mAP15/mAP50**：先对每个 clip 的 20 人原始评分取算术平均作为共识 GT。对 N 个 clip，分别令 K=floor(0.15N)、floor(0.50N)，取 GT 最高 K 个为正样本。GT 并列时按 clip 时间索引升序确定，固定与预测无关。
- 对每个视频的**完整原分数序列**计算 sklearn average_precision_score，再按视频等权平均并乘 100。预测用与原评价一致的 float32 数值，保留所有并列；不根据预测顺序拆开并列。它是 sklearn 的非插值 AP，不是 UMT 的梯形积分 Top-5 AP。
- Top-5 mAP 仍按原 UMT 20 人分别高于各自中位数、预测前 5 格、梯形积分，再平均；重新计算仅用于对账，与旧逐视频值一致才交付。
- 必报敏感性 A：每个标注者分别构造 exact-K GT，分别计算 AP，再在 20 人和视频间平均。该口径保留个人偏好，不能与主共识 GT 数字混用。
- 必报敏感性 B：共识 GT 在 K 位边界的全部同分片段都作为正样本；报告实际正样本比例，不能把它说成严格 15%/50%。所有规则同时输出，不择优报告。
- 记录 GT 边界同分、预测并列、完整清单和逐视频 AP；以常数预测 AP=正样本占比作 CPU 校验。视频配对 bootstrap 10,000 次、seed=42，只描述开发集，未做多重比较校正。

## 解释范围

这是后补的 TVSum 百分比高光诊断协议，不冒称官方 TVSum、Mr.HiSum 原协议或 HiVid 同协议复现。HiVid 使用的划分、GT 聚合、分段与并列实现尚未逐项对齐，不能直接比较论文表中数字。主规则在读取本轮新指标前冻结；研究者已知旧 Top-5 结果，不能声称预注册盲测。

记忆组的 B0 依赖和核验组的保守回退不变。slot-rank 是排序编码，其消除预测并列的效果会影响完整 AP，故核验组只与同导出的 F-local 比较。补充评分组另列，不与不同模型/观察成本的记忆组归为一个消融。

## 验证与资源

- CPU 回归：正样本由 GT 而非预测产生；floor-K、边界并列、负序/完美/常数预测、预测并列 AP、20 人聚合、长度/非有限值拒绝；独立阈值 AP 与 sklearn 对照。
- 全部实际曲线与标签形状检查；原 UMT Top-5 逐视频复现；原 REZE 在不同来源逐视频精确相等；固定 40 范围一致。
- source_manifest.json 冻结预测、来源评价、标注、源码和旧账本哈希。完成时逐一核验不变，输出 completion_receipt.json。
- 新增实验请求、实验 token、模型 worker、重试、GPU 分配及 GPU 秒上限全部 **0**；CPU 开销单记。不加载权重。无 GPU 实验执行授权由本补算产生。

## 依据

- [UMT 官方 TVSum evaluate](https://github.com/TencentARC/UMT/blob/main/datasets/tvsum.py)：原 Top-5 评价。
- [Mr.HiSum 论文 §4.3](https://proceedings.neurips.cc/paper_files/paper/2023/file/7f880e3a325b06e3601af1384a653038-Paper-Datasets_and_Benchmarks.pdf)：按真实重要性最高 15%/50% 定义正样本的思想；本轮不照搬 5 秒网格。
- [HiVid §4](https://arxiv.org/html/2602.14214v1#S4)：TVSum 同时报 mAP15/mAP50 的先例，非本轮已复现的评价实现。
